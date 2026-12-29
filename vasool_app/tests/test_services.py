"""Tests for booking rules in vasool_app.services (slots, validation, race-safe booking)."""

from __future__ import annotations

import threading
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from ..models import MAX_ADVANCE_BOOKING_DAYS, Appointment, Doctor, DoctorSchedule, Speciality
from ..services import (
    SlotUnavailable,
    book_appointment,
    format_next_slot,
    free_slot_times,
    next_available_label,
    next_available_slots,
    schedule_for,
    slot_groups_for,
    validate_booking_slot,
)
from .helpers import (
    FIXED_MONDAY,
    FIXED_SUNDAY,
    FIXED_TUESDAY,
    FIXED_WEDNESDAY,
    aware_on,
    make_appointment,
    next_weekday,
)

MONDAY_NOW = aware_on(FIXED_MONDAY, 8, 0)


def slot_sequence(start_hour: int, start_minute: int, count: int) -> list[time]:
    start = datetime.combine(date(2000, 1, 1), time(start_hour, start_minute))
    return [(start + timedelta(minutes=30 * i)).time() for i in range(count)]


class SlotServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cardiology = Speciality.objects.get(slug='cardiology')
        cls.maran = Doctor.objects.get(slug='maran')   # Mon/Wed/Fri 10:00–15:00, 10 slots
        cls.raja = Doctor.objects.get(slug='vasool-raja')  # Mon–Sat 09:00–14:00, 10 slots
        cls.allday = Doctor.objects.create(
            speciality=cls.cardiology, name='Dr. Everyday', slug='everyday',
            role='Consultant', qualifications='MBBS', experience_years=5,
            rating=Decimal('4.5'), reviews_count=10, consultation_fee=Decimal('400'),
        )
        for weekday in range(7):
            DoctorSchedule.objects.create(
                doctor=cls.allday, weekday=weekday, start_time=time(9, 0), end_time=time(10, 0),
            )

    def setUp(self):
        self.assertEqual(FIXED_MONDAY.weekday(), 0, 'FIXED_MONDAY must be a Monday')

    # -- schedule_for -------------------------------------------------------

    def test_schedule_for_matches_weekday(self):
        schedule = schedule_for(self.maran, FIXED_MONDAY)
        self.assertIsNotNone(schedule)
        self.assertEqual((schedule.start_time, schedule.end_time), (time(10, 0), time(15, 0)))
        self.assertIsNone(schedule_for(self.maran, FIXED_TUESDAY))
        self.assertIsNone(schedule_for(self.maran, FIXED_SUNDAY))

    # -- free_slot_times ----------------------------------------------------

    def test_free_slot_times_lists_all_30_minute_slots(self):
        expected = slot_sequence(10, 0, 10)
        self.assertEqual(free_slot_times(self.maran, FIXED_MONDAY, now=MONDAY_NOW), expected)
        self.assertEqual(expected[0], time(10, 0))
        self.assertEqual(expected[-1], time(14, 30))

    def test_free_slot_times_excludes_active_bookings_only(self):
        make_appointment(self.maran, FIXED_MONDAY, time(10, 0), status=Appointment.Status.PENDING)
        make_appointment(self.maran, FIXED_MONDAY, time(10, 30), status=Appointment.Status.COMPLETED)
        cancelled = make_appointment(self.maran, FIXED_MONDAY, time(11, 0), status=Appointment.Status.CANCELLED)
        free = free_slot_times(self.maran, FIXED_MONDAY, now=MONDAY_NOW)
        self.assertNotIn(time(10, 0), free)
        self.assertNotIn(time(10, 30), free)
        self.assertIn(time(11, 0), free)
        self.assertEqual(len(free), 8)

        # A cancelled appointment never hides a slot.
        cancelled.status = Appointment.Status.CANCELLED
        cancelled.save()
        self.assertIn(time(11, 0), free_slot_times(self.maran, FIXED_MONDAY, now=MONDAY_NOW))

    def test_free_slot_times_excludes_past_slots_today(self):
        now = aware_on(FIXED_MONDAY, 11, 15)
        free = free_slot_times(self.maran, FIXED_MONDAY, now=now)
        self.assertEqual(free, slot_sequence(11, 30, 7))

        # Exactly at a slot start, that slot has already begun and is not bookable.
        free_at_start = free_slot_times(self.maran, FIXED_MONDAY, now=aware_on(FIXED_MONDAY, 11, 30))
        self.assertEqual(free_at_start, slot_sequence(12, 0, 6))

        # After the last slot has started there is nothing left today.
        self.assertEqual(
            free_slot_times(self.maran, FIXED_MONDAY, now=aware_on(FIXED_MONDAY, 14, 30)), [],
        )
        self.assertEqual(
            free_slot_times(self.maran, FIXED_MONDAY, now=aware_on(FIXED_MONDAY, 18, 0)), [],
        )

    def test_free_slot_times_respects_past_non_consulting_and_horizon(self):
        self.assertEqual(free_slot_times(self.maran, FIXED_SUNDAY, now=MONDAY_NOW), [])
        self.assertEqual(
            free_slot_times(self.maran, FIXED_MONDAY - timedelta(days=1), now=MONDAY_NOW), [],
        )
        last_day = FIXED_MONDAY + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)
        after_last_day = FIXED_MONDAY + timedelta(days=MAX_ADVANCE_BOOKING_DAYS + 1)
        self.assertEqual(free_slot_times(self.allday, last_day, now=MONDAY_NOW), [time(9, 0), time(9, 30)])
        self.assertEqual(free_slot_times(self.allday, after_last_day, now=MONDAY_NOW), [])

        # A past day inside the horizon is still excluded.
        self.assertEqual(free_slot_times(self.allday, FIXED_SUNDAY, now=MONDAY_NOW), [])

    # -- slot_groups_for ----------------------------------------------------

    def test_slot_groups_payload_shape_and_grouping(self):
        payload = slot_groups_for(self.raja, FIXED_MONDAY, now=MONDAY_NOW)
        self.assertTrue(payload['working'])
        self.assertEqual(payload['message'], '')
        self.assertEqual([group['name'] for group in payload['groups']], ['Morning', 'Afternoon'])

        morning, afternoon = payload['groups']
        self.assertEqual([slot['value'] for slot in morning['slots']], ['09:00', '09:30', '10:00', '10:30', '11:00', '11:30'])
        self.assertEqual(morning['slots'][0], {'value': '09:00', 'label': '9:00 AM'})
        self.assertEqual(morning['slots'][-1], {'value': '11:30', 'label': '11:30 AM'})
        self.assertEqual([slot['value'] for slot in afternoon['slots']], ['12:00', '12:30', '13:00', '13:30'])
        self.assertEqual(afternoon['slots'][0]['label'], '12:00 PM')
        self.assertEqual(afternoon['slots'][-1]['label'], '1:30 PM')
        self.assertNotIn('consultation_fee', str(payload).lower())

    def test_slot_groups_puts_16_00_in_afternoon_and_17_00_in_evening(self):
        doctor = Doctor.objects.create(
            speciality=self.cardiology, name='Dr. Evening', slug='dr-evening',
            role='Consultant', qualifications='MBBS', experience_years=9,
        )
        DoctorSchedule.objects.create(doctor=doctor, weekday=0, start_time=time(16, 0), end_time=time(19, 0))
        payload = slot_groups_for(doctor, FIXED_MONDAY, now=MONDAY_NOW)
        self.assertEqual([group['name'] for group in payload['groups']], ['Afternoon', 'Evening'])
        self.assertEqual([s['value'] for s in payload['groups'][0]['slots']], ['16:00', '16:30'])
        self.assertEqual([s['value'] for s in payload['groups'][1]['slots']], ['17:00', '17:30', '18:00', '18:30'])

    def test_slot_groups_omits_empty_groups_and_reports_fully_booked_day(self):
        # Book every morning slot for Dr. Maran (10:00–11:30).
        for slot in slot_sequence(10, 0, 4):
            make_appointment(self.maran, FIXED_MONDAY, slot)
        payload = slot_groups_for(self.maran, FIXED_MONDAY, now=MONDAY_NOW)
        self.assertEqual([group['name'] for group in payload['groups']], ['Afternoon'])
        self.assertEqual(len(payload['groups'][0]['slots']), 6)

        # Book the remaining afternoon slots.
        for slot in slot_sequence(12, 0, 6):
            make_appointment(self.maran, FIXED_MONDAY, slot)
        payload = slot_groups_for(self.maran, FIXED_MONDAY, now=MONDAY_NOW)
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertEqual(
            payload['message'],
            'No more slots are left today for Dr. Maran. Please choose another date.',
        )

        # A future consulting day that is fully booked gets the day-specific message.
        future_monday = FIXED_MONDAY + timedelta(days=7)
        for slot in slot_sequence(10, 0, 10):
            make_appointment(self.maran, future_monday, slot)
        payload = slot_groups_for(self.maran, future_monday, now=MONDAY_NOW)
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('All slots for Dr. Maran', payload['message'])
        self.assertIn('are booked. Please try another date.', payload['message'])

    def test_slot_groups_today_messages(self):
        late_now = aware_on(FIXED_MONDAY, 15, 0)
        payload = slot_groups_for(self.maran, FIXED_MONDAY, now=late_now)
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertEqual(payload['message'], 'No more slots are left today for Dr. Maran. Please choose another date.')

        # Earlier in the day only the remaining slots are returned.
        mid_now = aware_on(FIXED_MONDAY, 12, 15)
        payload = slot_groups_for(self.maran, FIXED_MONDAY, now=mid_now)
        self.assertEqual([group['name'] for group in payload['groups']], ['Afternoon'])
        self.assertEqual(payload['groups'][0]['slots'][0], {'value': '12:30', 'label': '12:30 PM'})

    def test_slot_groups_non_consulting_day_and_doctor_without_schedule(self):
        payload = slot_groups_for(self.maran, FIXED_SUNDAY, now=MONDAY_NOW)
        self.assertFalse(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('does not consult on Sunday', payload['message'])
        self.assertIn('Consulting days: Mon, Wed, Fri.', payload['message'])

        doctor = Doctor.objects.create(
            speciality=self.cardiology, name='Dr. NoDays', slug='dr-nodays',
            role='Consultant', qualifications='MBBS', experience_years=2,
        )
        payload = slot_groups_for(doctor, FIXED_MONDAY, now=MONDAY_NOW)
        self.assertFalse(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('has no consulting days configured yet', payload['message'])

    def test_slot_groups_past_and_beyond_horizon_messages(self):
        # Friday 2027-01-01 is a consulting day for Dr. Maran but lies in the past.
        past_friday = FIXED_MONDAY - timedelta(days=3)
        payload = slot_groups_for(self.maran, past_friday, now=MONDAY_NOW)
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertEqual(payload['message'], 'This date is in the past. Please choose today or a later date.')

        far_monday = FIXED_MONDAY + timedelta(days=63)  # still a Monday, beyond 60 days
        payload = slot_groups_for(self.maran, far_monday, now=MONDAY_NOW)
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertEqual(payload['message'], 'Appointments can be booked up to 60 days in advance.')

    # -- validate_booking_slot ----------------------------------------------

    def test_validate_booking_slot_accepts_a_valid_slot(self):
        validate_booking_slot(self.maran, FIXED_MONDAY, time(10, 0), now=MONDAY_NOW)
        validate_booking_slot(self.maran, FIXED_MONDAY, time(14, 30), now=MONDAY_NOW)

    def test_validate_booking_slot_rejections(self):
        make_appointment(self.maran, FIXED_MONDAY, time(11, 0))
        cases = [
            ('past date', FIXED_MONDAY - timedelta(days=3), time(10, 0), MONDAY_NOW, 'today or a future date'),
            ('past date yesterday', FIXED_MONDAY - timedelta(days=1), time(10, 0), MONDAY_NOW, 'today or a future date'),
            ('beyond horizon', FIXED_MONDAY + timedelta(days=MAX_ADVANCE_BOOKING_DAYS + 1), time(10, 0), MONDAY_NOW, 'up to 60 days in advance'),
            ('non-consulting day', FIXED_TUESDAY, time(10, 0), MONDAY_NOW, 'does not consult on Tuesday'),
            ('too early', FIXED_MONDAY, time(9, 0), MONDAY_NOW, 'Please choose a valid time slot between 10:00 AM and 3:00 PM'),
            ('off-grid', FIXED_MONDAY, time(10, 15), MONDAY_NOW, 'Please choose a valid time slot'),
            ('at end time', FIXED_MONDAY, time(15, 0), MONDAY_NOW, 'Please choose a valid time slot'),
            ('past time today', FIXED_MONDAY, time(11, 30), aware_on(FIXED_MONDAY, 11, 30), 'already passed'),
            ('already booked', FIXED_MONDAY, time(11, 0), MONDAY_NOW, 'just booked'),
        ]
        for label, day, slot, now, expected in cases:
            with self.subTest(label=label):
                with self.assertRaises(SlotUnavailable) as ctx:
                    validate_booking_slot(self.maran, day, slot, now=now)
                self.assertIn(expected, str(ctx.exception))

    def test_validate_booking_slot_horizon_boundary_is_inclusive(self):
        last_day = FIXED_MONDAY + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)
        validate_booking_slot(self.allday, last_day, time(9, 0), now=MONDAY_NOW)
        with self.assertRaises(SlotUnavailable):
            validate_booking_slot(self.allday, last_day + timedelta(days=1), time(9, 0), now=MONDAY_NOW)

    def test_validate_booking_slot_ignores_cancelled_appointments(self):
        make_appointment(self.maran, FIXED_MONDAY, time(10, 0), status=Appointment.Status.CANCELLED)
        validate_booking_slot(self.maran, FIXED_MONDAY, time(10, 0), now=MONDAY_NOW)

    # -- book_appointment ---------------------------------------------------

    def _book(self, doctor=None, day=FIXED_MONDAY, slot=time(10, 0), **overrides):
        data = {
            'doctor': doctor or self.maran,
            'day': day,
            'slot': slot,
            'patient_name': 'Meena Krishnan',
            'patient_age': 45,
            'patient_gender': Appointment.Gender.FEMALE,
            'patient_phone': '9876543210',
            'reason': 'Palpitations for two days',
            'now': MONDAY_NOW,
        }
        data.update(overrides)
        return book_appointment(**data)

    def test_book_appointment_creates_pending_appointment(self):
        appointment = self._book()
        self.assertIsNotNone(appointment.pk)
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertEqual(appointment.confirmation_id, f'VH-{FIXED_MONDAY:%y%m%d}-{appointment.pk:05d}')
        self.assertEqual(appointment.doctor, self.maran)
        self.assertEqual(appointment.date, FIXED_MONDAY)
        self.assertEqual(appointment.slot_time, time(10, 0))
        self.assertEqual(appointment.patient_name, 'Meena Krishnan')
        self.assertEqual(appointment.patient_age, 45)
        self.assertEqual(appointment.patient_gender, Appointment.Gender.FEMALE)
        self.assertEqual(appointment.patient_phone, '9876543210')
        self.assertEqual(appointment.reason, 'Palpitations for two days')
        self.assertEqual(Appointment.objects.count(), 1)

    def test_book_appointment_rejects_inactive_doctor(self):
        self.maran.is_active = False
        self.maran.save(update_fields=['is_active'])
        with self.assertRaises(SlotUnavailable) as ctx:
            self._book()
        self.assertIn('not accepting online appointments', str(ctx.exception))
        self.assertEqual(Appointment.objects.count(), 0)

    def test_book_appointment_prevents_double_booking(self):
        first = self._book()
        with self.assertRaises(SlotUnavailable) as ctx:
            self._book(patient_name='Second Patient', patient_phone='9123456780')
        self.assertIn('just booked', str(ctx.exception))
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(Appointment.objects.get().pk, first.pk)

    def test_book_appointment_allows_other_slots_and_doctors(self):
        self._book(slot=time(10, 0))
        self._book(slot=time(10, 30))
        self._book(doctor=self.raja, slot=time(10, 0))
        self.assertEqual(Appointment.objects.count(), 3)

    def test_cancelling_frees_the_slot_for_rebooking(self):
        first = self._book(patient_name='First Patient')
        Appointment.objects.filter(pk=first.pk).update(status=Appointment.Status.CANCELLED)
        second = self._book(patient_name='Second Patient', patient_phone='9123456780')
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(second.status, Appointment.Status.PENDING)
        self.assertEqual(Appointment.objects.filter(doctor=self.maran, date=FIXED_MONDAY, slot_time=time(10, 0)).count(), 2)
        self.assertEqual(
            Appointment.objects.filter(status=Appointment.Status.PENDING).count(), 1,
        )

    def test_cancelled_slot_can_even_be_booked_via_service_when_today(self):
        # Equivalent rule for a booking made earlier today and cancelled.
        now = aware_on(FIXED_MONDAY, 9, 0)
        first = self._book(slot=time(10, 0), now=now)
        Appointment.objects.filter(pk=first.pk).update(status=Appointment.Status.CANCELLED)
        second = self._book(slot=time(10, 0), now=now)
        self.assertEqual(second.status, Appointment.Status.PENDING)

    # -- next available slot lookups ---------------------------------------

    def test_next_available_slots_picks_first_free_slot(self):
        result = next_available_slots([self.maran, self.raja], now=MONDAY_NOW)
        self.assertEqual(result[self.maran.id], (FIXED_MONDAY, time(10, 0)))
        self.assertEqual(result[self.raja.id], (FIXED_MONDAY, time(9, 0)))

    def test_next_available_slots_skips_booked_and_past_slots(self):
        make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        make_appointment(self.maran, FIXED_MONDAY, time(10, 30))
        result = next_available_slots([self.maran], now=aware_on(FIXED_MONDAY, 9, 15))
        self.assertEqual(result[self.maran.id], (FIXED_MONDAY, time(11, 0)))

        # If today's remaining slots are gone, the next consulting day is used.
        result = next_available_slots([self.maran], now=aware_on(FIXED_MONDAY, 14, 30))
        self.assertEqual(result[self.maran.id], (FIXED_WEDNESDAY, time(10, 0)))

    def test_next_available_slots_rolls_over_to_later_consulting_day(self):
        for slot in slot_sequence(10, 0, 10):
            make_appointment(self.maran, FIXED_MONDAY, slot)
        result = next_available_slots([self.maran], now=MONDAY_NOW)
        self.assertEqual(result[self.maran.id], (FIXED_WEDNESDAY, time(10, 0)))

    def test_next_available_slots_handles_empty_and_unscheduled_doctors(self):
        doctor = Doctor.objects.create(
            speciality=self.cardiology, name='Dr. Unscheduled', slug='dr-unscheduled',
            role='Consultant', qualifications='MBBS', experience_years=2,
        )
        self.assertEqual(next_available_slots([], now=MONDAY_NOW), {})
        result = next_available_slots([doctor], now=MONDAY_NOW)
        self.assertEqual(result, {doctor.id: None})
        self.assertEqual(next_available_label(doctor, now=MONDAY_NOW), 'Call for slots')

    def test_next_available_slots_uses_two_queries(self):
        doctors = [self.maran, self.raja, self.allday]
        with self.assertNumQueries(2):
            next_available_slots(doctors, now=MONDAY_NOW)

    def test_next_available_label_and_format_next_slot(self):
        self.assertEqual(format_next_slot(FIXED_MONDAY, time(9, 0), today=FIXED_MONDAY), 'Today, 9:00 AM')
        self.assertEqual(format_next_slot(FIXED_TUESDAY, time(10, 30), today=FIXED_MONDAY), 'Tomorrow, 10:30 AM')
        self.assertEqual(format_next_slot(FIXED_WEDNESDAY, time(10, 0), today=FIXED_MONDAY), 'Wed, 06 Jan, 10:00 AM')
        self.assertEqual(next_available_label(self.maran, now=MONDAY_NOW), 'Today, 10:00 AM')
        self.assertEqual(next_available_label(self.raja, now=aware_on(FIXED_MONDAY, 11, 45)), 'Today, 12:00 PM')

        # After today's last slot the label moves to the next consulting day.
        self.assertEqual(next_available_label(self.maran, now=aware_on(FIXED_MONDAY, 14, 30)), 'Wed, 06 Jan, 10:00 AM')

    def test_doctor_next_available_property_uses_cached_value_when_present(self):
        self.maran._next_available = 'Today, 10:00 AM'
        self.assertEqual(self.maran.next_available, 'Today, 10:00 AM')
        del self.maran._next_available
        # Falls back to a live lookup when the view has not pre-computed it.
        self.assertEqual(self.maran.next_available, next_available_label(self.maran))


class BookingConcurrencyTests(TransactionTestCase):
    """Two patients racing for the same slot: exactly one must win."""

    def setUp(self):
        # TransactionTestCase flushes tables between tests, so build our own
        # doctor (the data-migration seed rows are not guaranteed to exist here).
        self.speciality, _ = Speciality.objects.get_or_create(
            slug='cardiology',
            defaults={
                'name': 'Cardiology', 'filter_label': 'Cardiology',
                'icon': 'heart', 'blurb': 'Heart care.', 'order': 2,
            },
        )
        self.maran, _ = Doctor.objects.get_or_create(
            slug='maran',
            defaults={
                'speciality': self.speciality,
                'name': 'Dr. Maran',
                'role': 'Senior Consultant — Interventional Cardiology',
                'qualifications': 'MBBS, MD, DM (Cardiology)',
                'experience_years': 16,
                'rating': Decimal('4.9'),
                'reviews_count': 860,
                'consultation_fee': Decimal('800'),
                'image': 'images/doctors/dr-maran.webp',
            },
        )
        if not self.maran.schedules.exists():
            for weekday in (0, 2, 4):
                DoctorSchedule.objects.create(
                    doctor=self.maran, weekday=weekday,
                    start_time=time(10, 0), end_time=time(15, 0),
                )
        self.day = next_weekday(0)  # strictly-future Monday relative to the real clock
        self.now = timezone.localtime()

    def _race(self, slot: time, attempts: int = 2):
        barrier = threading.Barrier(attempts)
        results: list[tuple[str, str]] = []
        results_lock = threading.Lock()

        def worker(index: int):
            barrier.wait()
            try:
                appointment = book_appointment(
                    doctor=self.maran,
                    day=self.day,
                    slot=slot,
                    patient_name=f'Racer {index}',
                    patient_age=30 + index,
                    patient_gender='MALE' if index % 2 == 0 else 'FEMALE',
                    patient_phone=f'98765432{index:02d}',
                    reason='Chest pain during the race test',
                    now=self.now,
                )
                outcome = ('ok', str(appointment.pk))
            except SlotUnavailable as exc:
                outcome = ('unavailable', str(exc))
            except Exception as exc:  # pragma: no cover - would fail the assertion below
                outcome = ('error', f'{type(exc).__name__}: {exc}')
            finally:
                connection.close()
            with results_lock:
                results.append(outcome)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(attempts)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(thread.is_alive() for thread in threads), 'booking worker timed out')
        return results

    def test_only_one_of_two_simultaneous_bookings_succeeds(self):
        for slot in (time(10, 0), time(10, 30)):
            with self.subTest(slot=slot):
                results = self._race(slot, attempts=2)
                oks = [r for r in results if r[0] == 'ok']
                unavailable = [r for r in results if r[0] == 'unavailable']
                errors = [r for r in results if r[0] == 'error']
                self.assertEqual(errors, [])
                self.assertEqual(len(oks), 1, results)
                self.assertEqual(len(unavailable), 1, results)
                self.assertIn('just booked', unavailable[0][1])

        self.assertEqual(
            Appointment.objects.filter(doctor=self.maran, date=self.day, status=Appointment.Status.PENDING).count(), 2,
        )

    def test_more_than_two_racers_still_get_a_single_winner(self):
        results = self._race(time(11, 0), attempts=4)
        oks = [r for r in results if r[0] == 'ok']
        errors = [r for r in results if r[0] == 'error']
        self.assertEqual(errors, [], results)
        self.assertEqual(len(oks), 1, results)
        self.assertEqual(
            Appointment.objects.filter(doctor=self.maran, date=self.day, slot_time=time(11, 0)).count(), 1,
        )
