"""Shared helpers for the vasool_app test-suite."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.utils import timezone

from ..models import Appointment

# A fixed Monday in the future used as "now" for deterministic slot tests.
FIXED_MONDAY = date(2027, 1, 4)
FIXED_TUESDAY = date(2027, 1, 5)
FIXED_WEDNESDAY = date(2027, 1, 6)
FIXED_SUNDAY = date(2027, 1, 3)


def aware_on(day: date, hour: int, minute: int = 0) -> datetime:
    """Timezone-aware datetime on ``day`` at ``hour:minute`` (project timezone)."""
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def next_weekday(weekday: int, *, after: date | None = None, strictly_future: bool = True) -> date:
    """Next date with the given weekday (0=Mon); by default strictly after ``after``."""
    after = after or timezone.localdate()
    delta = (weekday - after.weekday()) % 7
    if strictly_future and delta == 0:
        delta = 7
    return after + timedelta(days=delta)


def previous_weekday(weekday: int, *, before: date | None = None) -> date:
    """Most recent date with the given weekday strictly before ``before``."""
    before = before or timezone.localdate()
    delta = (before.weekday() - weekday) % 7
    if delta == 0:
        delta = 7
    return before - timedelta(days=delta)


def make_appointment(doctor, day, slot, **overrides) -> Appointment:
    """Create an appointment directly (bypasses form/model validation, keeps DB constraints)."""
    data = {
        'doctor': doctor,
        'date': day,
        'slot_time': slot,
        'patient_name': 'Test Patient',
        'patient_age': 30,
        'patient_gender': Appointment.Gender.MALE,
        'patient_phone': '9876543210',
        'reason': 'Routine check-up',
    }
    data.update(overrides)
    return Appointment.objects.create(**data)


def valid_booking_payload(doctor_obj, day, slot='10:00', **overrides) -> dict:
    """Valid POST payload for the public booking form.

    The doctor is positional so tests can override ``doctor`` (or any other
    field) through ``overrides`` without colliding with the parameter name.
    """
    data = {
        'doctor': str(doctor_obj.pk),
        'date': day.isoformat(),
        'slot_time': slot,
        'patient_name': 'Karthik Raman',
        'patient_age': '32',
        'patient_gender': 'MALE',
        'patient_phone': '98765 43210',
        'reason': 'Chest discomfort while walking',
    }
    data.update(overrides)
    return data
