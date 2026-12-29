"""Booking rules: slot generation, validation, race-safe booking and next-free-slot lookups."""

from __future__ import annotations

import time as time_module
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from .models import (
    MAX_ADVANCE_BOOKING_DAYS,
    SLOT_MINUTES,
    Appointment,
    Doctor,
    DoctorSchedule,
)
from .utils import WEEKDAY_NAMES, format_time, format_time_24

SLOT_GROUPS = (('Morning', time(0, 0)), ('Afternoon', time(12, 0)), ('Evening', time(17, 0)))


class SlotUnavailable(Exception):
    """Raised when a requested appointment slot cannot be booked."""


def local_now() -> datetime:
    return timezone.localtime()


def schedule_for(doctor: Doctor, day: date) -> DoctorSchedule | None:
    """Return the doctor's consulting schedule for the weekday of ``day`` (if any)."""
    for schedule in doctor.schedules.all():
        if schedule.weekday == day.weekday():
            return schedule
    return None


def _group_name(slot: time) -> str:
    if slot < time(12, 0):
        return 'Morning'
    if slot < time(17, 0):
        return 'Afternoon'
    return 'Evening'


def free_slot_times(doctor: Doctor, day: date, now: datetime | None = None) -> list[time]:
    """Every free slot start time for ``doctor`` on ``day`` (booked, cancelled and past handled)."""
    now = now or local_now()
    today = now.date()
    if day < today or day > today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS):
        return []
    schedule = schedule_for(doctor, day)
    if schedule is None:
        return []
    booked = set(
        Appointment.objects.filter(doctor=doctor, date=day)
        .exclude(status=Appointment.Status.CANCELLED)
        .values_list('slot_time', flat=True)
    )
    free: list[time] = []
    for slot in schedule.slot_times():
        if day == today and slot <= now.time():
            continue
        if slot in booked:
            continue
        free.append(slot)
    return free


def slot_groups_for(doctor: Doctor, day: date, now: datetime | None = None) -> dict:
    """Availability payload for a doctor/date pair.

    Returns ``{'working': bool, 'groups': [{'name', 'slots': [{'value', 'label'}]}], 'message': str}``.
    The shape is shared by the server-rendered booking page and the JSON slots API.
    """
    now = now or local_now()
    today = now.date()

    schedule = schedule_for(doctor, day)
    if schedule is None:
        if not doctor.schedules.all():
            message = f'{doctor.name} has no consulting days configured yet. Please call the hospital for help.'
        else:
            message = (
                f'{doctor.name} does not consult on {WEEKDAY_NAMES[day.weekday()]}. '
                f'Consulting days: {doctor.days_label}.'
            )
        return {'working': False, 'groups': [], 'message': message}

    if day < today:
        return {
            'working': True,
            'groups': [],
            'message': 'This date is in the past. Please choose today or a later date.',
        }
    if day > today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS):
        return {
            'working': True,
            'groups': [],
            'message': f'Appointments can be booked up to {MAX_ADVANCE_BOOKING_DAYS} days in advance.',
        }

    free = free_slot_times(doctor, day, now=now)
    grouped: dict[str, list[dict]] = {}
    # Only emit the groups that actually have free slots, in time-of-day order.
    for name, _start in SLOT_GROUPS:
        slots = [
            {'value': format_time_24(slot), 'label': format_time(slot)}
            for slot in free
            if _group_name(slot) == name
        ]
        if slots:
            grouped[name] = slots
    groups = [{'name': name, 'slots': grouped[name]} for name, _start in SLOT_GROUPS if name in grouped]

    if groups:
        return {'working': True, 'groups': groups, 'message': ''}
    if day == today:
        message = f'No more slots are left today for {doctor.name}. Please choose another date.'
    else:
        message = f'All slots for {doctor.name} on {day:%a, %d %b} are booked. Please try another date.'
    return {'working': True, 'groups': [], 'message': message}


def validate_booking_slot(doctor: Doctor, day: date, slot: time, now: datetime | None = None) -> None:
    """Raise SlotUnavailable with a user-friendly message when the slot cannot be booked."""
    now = now or local_now()
    today = now.date()

    if day < today:
        raise SlotUnavailable('Please choose today or a future date.')
    if day > today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS):
        raise SlotUnavailable(f'Appointments can be booked up to {MAX_ADVANCE_BOOKING_DAYS} days in advance.')

    schedule = schedule_for(doctor, day)
    if schedule is None:
        raise SlotUnavailable(
            f'{doctor.name} does not consult on {WEEKDAY_NAMES[day.weekday()]}. '
            f'Consulting days: {doctor.days_label}.'
        )
    if slot not in schedule.slot_times():
        raise SlotUnavailable(
            f'Please choose a valid time slot between {format_time(schedule.start_time)} '
            f'and {format_time(schedule.end_time)}.'
        )
    if day == today and slot <= now.time():
        raise SlotUnavailable('That time slot has already passed. Please choose a later slot.')

    already_booked = (
        Appointment.objects.filter(doctor=doctor, date=day, slot_time=slot)
        .exclude(status=Appointment.Status.CANCELLED)
        .exists()
    )
    if already_booked:
        raise SlotUnavailable('Sorry, this slot was just booked. Please choose another available slot.')


def book_appointment(
    *,
    doctor: Doctor,
    day: date,
    slot: time,
    patient_name: str,
    patient_age: int,
    patient_gender: str,
    patient_phone: str,
    reason: str,
    now: datetime | None = None,
) -> Appointment:
    """Create a PENDING appointment for the slot, or raise SlotUnavailable.

    Double-booking is prevented twice:
      1. A friendly pre-check with ``validate_booking_slot``.
      2. The database-level partial unique index ``unique_active_doctor_slot`` on
         (doctor, date, slot_time) for every non-cancelled appointment. If two
         requests race for the same slot, only one INSERT succeeds; the other gets
         an IntegrityError which is converted into SlotUnavailable.
    """
    if not doctor.is_active:
        raise SlotUnavailable('This doctor is not accepting online appointments right now.')

    max_attempts = 5
    for attempt in range(max_attempts):
        try:
            # The friendly pre-check runs inside the retry loop as well: on SQLite's
            # shared-cache test database even a SELECT can briefly report the table
            # as locked while another booking thread holds the write lock.
            validate_booking_slot(doctor, day, slot, now=now)
            # Keep the write in its own short transaction. On SQLite this means the
            # INSERT acquires the write lock directly and waits (busy timeout) instead
            # of upgrading a stale read snapshot.
            with transaction.atomic():
                return Appointment.objects.create(
                    doctor=doctor,
                    date=day,
                    slot_time=slot,
                    patient_name=patient_name,
                    patient_age=patient_age,
                    patient_gender=patient_gender,
                    patient_phone=patient_phone,
                    reason=reason,
                    status=Appointment.Status.PENDING,
                )
        except IntegrityError as exc:
            if 'unique' in str(exc).lower():
                raise SlotUnavailable(
                    'Sorry, this slot was just booked by someone else. Please choose another available slot.'
                ) from exc
            raise
        except OperationalError as exc:
            # SQLite may briefly report a locked database under heavy concurrency;
            # retry a few times before surfacing the error.
            if 'locked' in str(exc).lower() and attempt < max_attempts - 1:
                time_module.sleep(0.05 * (attempt + 1))
                continue
            raise
    raise SlotUnavailable('The booking system is busy right now. Please try again in a moment.')


def _slot_time_label(slot: time) -> str:
    return format_time(slot)


def next_available_slots(doctors, now: datetime | None = None) -> dict[int, tuple[date, time] | None]:
    """Map each doctor id to its first free (date, slot) within the booking horizon.

    Uses two queries in total regardless of the number of doctors.
    """
    now = now or local_now()
    today = now.date()
    horizon = today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)
    doctors = list(doctors)
    result: dict[int, tuple[date, time] | None] = {doctor.id: None for doctor in doctors}
    if not doctors:
        return result

    doctor_ids = [doctor.id for doctor in doctors]
    schedules_by_doctor: dict[int, dict[int, DoctorSchedule]] = defaultdict(dict)
    for schedule in DoctorSchedule.objects.filter(doctor_id__in=doctor_ids):
        schedules_by_doctor[schedule.doctor_id][schedule.weekday] = schedule

    booked: dict[tuple[int, date], set[time]] = defaultdict(set)
    rows = (
        Appointment.objects.filter(doctor_id__in=doctor_ids, date__gte=today, date__lte=horizon)
        .exclude(status=Appointment.Status.CANCELLED)
        .values_list('doctor_id', 'date', 'slot_time')
    )
    for doctor_id, day, slot in rows:
        booked[(doctor_id, day)].add(slot)

    now_time = now.time()
    for doctor in doctors:
        days = schedules_by_doctor.get(doctor.id)
        if not days:
            continue
        for offset in range(MAX_ADVANCE_BOOKING_DAYS + 1):
            day = today + timedelta(days=offset)
            schedule = days.get(day.weekday())
            if schedule is None:
                continue
            taken = booked.get((doctor.id, day), set())
            for slot in schedule.slot_times():
                if offset == 0 and slot <= now_time:
                    continue
                if slot in taken:
                    continue
                result[doctor.id] = (day, slot)
                break
            if result[doctor.id] is not None:
                break
    return result


def format_next_slot(day: date, slot: time, today: date | None = None) -> str:
    """Return 'Today, 11:00 AM', 'Tomorrow, 10:30 AM' or 'Mon, 28 Dec, 10:00 AM'."""
    today = today or local_now().date()
    if day == today:
        prefix = 'Today'
    elif day == today + timedelta(days=1):
        prefix = 'Tomorrow'
    else:
        prefix = day.strftime('%a, %d %b')
    return f'{prefix}, {_slot_time_label(slot)}'


def next_available_label(doctor: Doctor, now: datetime | None = None) -> str:
    """First free slot for one doctor, formatted for the website."""
    now = now or local_now()
    found = next_available_slots([doctor], now=now).get(doctor.id)
    if not found:
        return 'Call for slots'
    return format_next_slot(found[0], found[1], today=now.date())
