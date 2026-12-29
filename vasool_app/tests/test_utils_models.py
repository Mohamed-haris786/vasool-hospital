"""Tests for utility helpers and database models."""

from __future__ import annotations

from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from ..models import (
    SLOT_MINUTES,
    Appointment,
    Doctor,
    DoctorSchedule,
    Speciality,
    format_slot_range,
)
from ..utils import (
    format_inr,
    format_phone,
    format_time,
    format_time_24,
    normalize_indian_mobile,
    normalize_slot_value,
    parse_iso_date,
    parse_slot_time,
)
from .helpers import FIXED_MONDAY, FIXED_SUNDAY, FIXED_TUESDAY, make_appointment, next_weekday

User = get_user_model()


class UtilsTests(SimpleTestCase):
    def test_format_inr_uses_indian_grouping(self):
        self.assertEqual(format_inr(500), '₹500')
        self.assertEqual(format_inr(Decimal('800.00')), '₹800')
        self.assertEqual(format_inr(1000), '₹1,000')
        self.assertEqual(format_inr(125000), '₹1,25,000')
        self.assertEqual(format_inr(10000000), '₹1,00,00,000')
        self.assertEqual(format_inr(0), '₹0')
        self.assertEqual(format_inr('not-a-number'), '₹0')

    def test_format_time_helpers(self):
        self.assertEqual(format_time(time(9, 0)), '9:00 AM')
        self.assertEqual(format_time(time(0, 30)), '12:30 AM')
        self.assertEqual(format_time(time(12, 0)), '12:00 PM')
        self.assertEqual(format_time(time(16, 30)), '4:30 PM')
        self.assertEqual(format_time_24(time(9, 0)), '09:00')
        self.assertEqual(format_time_24(time(16, 30)), '16:30')

    def test_format_slot_range_is_30_minutes(self):
        self.assertEqual(SLOT_MINUTES, 30)
        self.assertEqual(format_slot_range(time(10, 0)), '10:00 AM – 10:30 AM')
        self.assertEqual(format_slot_range(time(14, 30)), '2:30 PM – 3:00 PM')
        self.assertEqual(format_slot_range(time(23, 45), 30), '11:45 PM – 12:15 AM')
        self.assertEqual(format_slot_range(time(23, 30), 30), '11:30 PM – 12:00 AM')

    def test_parse_iso_date(self):
        self.assertEqual(parse_iso_date('2026-12-28'), date(2026, 12, 28))
        self.assertEqual(parse_iso_date(' 2026-12-28 '), date(2026, 12, 28))
        for bad in (None, '', '  ', '28-12-2026', '2026-02-30', 'not-a-date', 20261228):
            self.assertIsNone(parse_iso_date(bad), msg=repr(bad))

    def test_normalize_slot_value(self):
        self.assertEqual(normalize_slot_value('9:00'), '09:00')
        self.assertEqual(normalize_slot_value('09:00'), '09:00')
        self.assertEqual(normalize_slot_value('09:00:00'), '09:00')
        self.assertEqual(normalize_slot_value(' 14:30 '), '14:30')
        for bad in (None, '', '24:00', '10:60', '10', '10:0', 'abc', '10:00 PM'):
            self.assertEqual(normalize_slot_value(bad), '', msg=repr(bad))

    def test_parse_slot_time(self):
        self.assertEqual(parse_slot_time('9:30'), time(9, 30))
        self.assertEqual(parse_slot_time('16:00:00'), time(16, 0))
        self.assertIsNone(parse_slot_time('25:00'))
        self.assertIsNone(parse_slot_time(''))

    def test_normalize_indian_mobile(self):
        self.assertEqual(normalize_indian_mobile('9876543210'), '9876543210')
        self.assertEqual(normalize_indian_mobile('98765 43210'), '9876543210')
        self.assertEqual(normalize_indian_mobile('+91 98765 43210'), '9876543210')
        self.assertEqual(normalize_indian_mobile('919876543210'), '9876543210')
        self.assertEqual(normalize_indian_mobile('09876543210'), '9876543210')
        self.assertEqual(normalize_indian_mobile('+91-98765-43210'), '9876543210')
        self.assertEqual(normalize_indian_mobile('6876543210'), '6876543210')
        for bad in ('', None, '1234567890', '5876543210', '98765', '98765432101', 'abcdefghij'):
            self.assertIsNone(normalize_indian_mobile(bad), msg=repr(bad))

    def test_format_phone(self):
        self.assertEqual(format_phone('9876543210'), '+91 98765 43210')
        self.assertEqual(format_phone('12345'), '12345')
        self.assertEqual(format_phone(None), '')


class SeedDataTests(TestCase):
    def test_specialities_are_seeded_in_display_order(self):
        self.assertEqual(
            list(Speciality.objects.values_list('slug', flat=True)),
            ['general-medicine', 'cardiology', 'neurology', 'gastroenterology', 'orthopaedics', 'mental-health'],
        )
        self.assertEqual(Speciality.objects.count(), 6)
        neurology = Speciality.objects.get(slug='neurology')
        self.assertEqual(neurology.name, 'Neurology & Spine')
        self.assertEqual(neurology.filter_label, 'Neurology')

    def test_doctors_and_schedules_are_seeded(self):
        self.assertEqual(Doctor.objects.count(), 6)
        maran = Doctor.objects.get(slug='maran')
        self.assertEqual(maran.name, 'Dr. Maran')
        self.assertEqual(maran.speciality.slug, 'cardiology')
        self.assertEqual(
            sorted(maran.schedules.values_list('weekday', flat=True)),
            [0, 2, 4],
        )
        self.assertTrue(Doctor.objects.filter(slug='vasool-raja', speciality__slug='general-medicine').exists())
        self.assertEqual(DoctorSchedule.objects.count(), 6 + 3 + 3 + 3 + 3 + 3)

    def test_demo_admin_account_is_seeded(self):
        admin_user = User.objects.get(username='vasool')
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_active)
        self.assertEqual(admin_user.email, 'admin@vasoolhospital.in')
        self.assertTrue(admin_user.check_password('vasool'))


class ModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cardiology = Speciality.objects.get(slug='cardiology')
        cls.maran = Doctor.objects.get(slug='maran')
        cls.raja = Doctor.objects.get(slug='vasool-raja')
        cls.rajini = Doctor.objects.get(slug='rajini')

    # -- Doctor / schedule display helpers ----------------------------------

    def test_doctor_display_helpers(self):
        maran = self.maran
        self.assertEqual(str(maran), 'Dr. Maran')
        self.assertEqual(maran.experience, '16+ yrs')
        self.assertEqual(maran.reviews, '860')
        self.assertEqual(maran.fee_display, '₹800')
        self.assertEqual(maran.days_label, 'Mon, Wed, Fri')
        self.assertEqual(maran.hours_label, '10:00 AM – 3:00 PM')
        self.assertTrue(maran.image_url.startswith('/static/'))
        self.assertTrue(maran.image_url.endswith('images/doctors/dr-maran.webp'))

        self.assertEqual(self.raja.days_label, 'Mon – Sat')
        self.assertEqual(self.raja.hours_label, '9:00 AM – 2:00 PM')
        self.assertEqual(self.raja.reviews, '1.2k')
        self.assertEqual(self.raja.fee_display, '₹500')
        self.assertEqual(self.rajini.reviews, '1.5k')
        self.assertEqual(self.rajini.fee_display, '₹1,000')

    def test_doctor_without_schedules_has_fallback_labels(self):
        doctor = Doctor.objects.create(
            speciality=self.cardiology,
            name='Dr. New',
            slug='dr-new',
            role='Consultant',
            qualifications='MBBS',
            experience_years=4,
        )
        self.assertEqual(doctor.days_label, 'No consulting days')
        self.assertEqual(doctor.hours_label, 'Hours unavailable')
        self.assertEqual(doctor.reviews, '0')
        self.assertEqual(doctor.fee_display, '₹500')

    def test_days_label_all_week_and_varied_hours(self):
        doctor = Doctor.objects.create(
            speciality=self.cardiology, name='Dr. Week', slug='dr-week',
            role='Consultant', qualifications='MBBS', experience_years=8,
        )
        for weekday in range(7):
            DoctorSchedule.objects.create(
                doctor=doctor, weekday=weekday, start_time=time(9, 0), end_time=time(11, 0),
            )
        self.assertEqual(doctor.days_label, 'All week')
        self.assertEqual(doctor.hours_label, '9:00 AM – 11:00 AM')

        # A second schedule with different timings changes the summary.
        schedule = doctor.schedules.get(weekday=0)
        schedule.end_time = time(12, 0)
        schedule.save()
        doctor = Doctor.objects.get(pk=doctor.pk)
        self.assertEqual(doctor.hours_label, 'Varies by day')

    def test_slot_times_are_30_minute_steps_within_window(self):
        doctor = Doctor.objects.create(
            speciality=self.cardiology, name='Dr. Slots', slug='dr-slots',
            role='Consultant', qualifications='MBBS', experience_years=8,
        )
        cases = [
            (time(9, 0), time(10, 0), [time(9, 0), time(9, 30)]),
            (time(10, 0), time(15, 0), [time(10 + (30 * i) // 60, (30 * i) % 60) for i in range(10)]),
            (time(9, 0), time(10, 15), [time(9, 0), time(9, 30)]),
            (time(9, 0), time(9, 30), [time(9, 0)]),
            (time(9, 0), time(9, 15), []),
        ]
        for weekday, (start, end, expected) in enumerate(cases):
            schedule = DoctorSchedule(doctor=doctor, weekday=weekday, start_time=start, end_time=end)
            self.assertEqual(schedule.slot_times(), expected, msg=f'{start}–{end}')
            self.assertEqual(schedule.slots_count, len(expected))
        # Last slot must finish by end_time (never starts inside the final partial block).
        schedule = DoctorSchedule(doctor=doctor, weekday=0, start_time=time(10, 0), end_time=time(15, 0))
        self.assertEqual(schedule.slot_times()[-1], time(14, 30))
        self.assertEqual(schedule.weekday_short, 'Mon')
        self.assertIn('Dr. Slots', str(schedule))

    def test_schedule_clean_rejects_end_before_start(self):
        schedule = DoctorSchedule(doctor=self.maran, weekday=1, start_time=time(12, 0), end_time=time(11, 0))
        with self.assertRaises(ValidationError) as ctx:
            schedule.full_clean()
        self.assertIn('end_time', ctx.exception.message_dict)

    # -- Appointment confirmation IDs & display helpers ---------------------

    def test_confirmation_id_generated_on_save(self):
        first = make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        second = make_appointment(self.maran, FIXED_MONDAY, time(10, 30))
        self.assertEqual(first.confirmation_id, f'VH-{FIXED_MONDAY:%y%m%d}-{first.pk:05d}')
        self.assertEqual(second.confirmation_id, f'VH-{FIXED_MONDAY:%y%m%d}-{second.pk:05d}')
        self.assertRegex(first.confirmation_id, r'^VH-\d{6}-\d{5}$')
        self.assertNotEqual(first.confirmation_id, second.confirmation_id)
        self.assertIn(first.confirmation_id, str(first))

    def test_confirmation_id_is_stable_on_update(self):
        appointment = make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        original = appointment.confirmation_id
        appointment.status = Appointment.Status.COMPLETED
        appointment.save()
        appointment.refresh_from_db()
        self.assertEqual(appointment.confirmation_id, original)
        self.assertEqual(appointment.status, Appointment.Status.COMPLETED)

    def test_display_properties(self):
        appointment = make_appointment(
            self.maran, FIXED_MONDAY, time(10, 0),
            patient_phone='9876543210', patient_gender=Appointment.Gender.FEMALE,
        )
        self.assertTrue(appointment.is_pending)
        self.assertFalse(appointment.is_completed)
        self.assertFalse(appointment.is_cancelled)
        self.assertEqual(appointment.slot_label, '10:00 AM')
        self.assertEqual(appointment.slot_range, '10:00 AM – 10:30 AM')
        self.assertEqual(appointment.slot_value, '10:00')
        self.assertEqual(appointment.patient_phone_display, '+91 98765 43210')
        self.assertEqual(appointment.fee_display, '₹800')
        self.assertEqual(appointment.get_patient_gender_display(), 'Female')
        self.assertEqual(appointment.get_status_display(), 'Pending')

    # -- Database constraints ----------------------------------------------

    def test_partial_unique_constraint_blocks_active_duplicate(self):
        make_appointment(self.maran, FIXED_MONDAY, time(10, 0), status=Appointment.Status.PENDING)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_appointment(self.maran, FIXED_MONDAY, time(10, 0), status=Appointment.Status.PENDING)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_appointment(self.maran, FIXED_MONDAY, time(10, 0), status=Appointment.Status.COMPLETED)
        self.assertEqual(Appointment.objects.filter(doctor=self.maran, date=FIXED_MONDAY).count(), 1)

    def test_cancelled_appointments_do_not_block_the_slot(self):
        first = make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        first.status = Appointment.Status.CANCELLED
        first.save()
        second = make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        self.assertEqual(second.status, Appointment.Status.PENDING)
        self.assertNotEqual(first.pk, second.pk)

        # Even several cancelled rows for the same slot are allowed.
        third = make_appointment(self.maran, FIXED_MONDAY, time(10, 0), status=Appointment.Status.CANCELLED)
        self.assertEqual(
            Appointment.objects.filter(doctor=self.maran, date=FIXED_MONDAY, slot_time=time(10, 0)).count(), 3,
        )
        self.assertEqual(third.status, Appointment.Status.CANCELLED)

    def test_different_doctors_or_slots_are_not_blocked(self):
        make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        make_appointment(self.maran, FIXED_MONDAY, time(10, 30))
        make_appointment(self.raja, FIXED_MONDAY, time(10, 0))
        tuesday = next_weekday(1, after=timezone.localdate())
        make_appointment(self.raja, tuesday, time(10, 0))
        self.assertEqual(Appointment.objects.count(), 4)

    def test_database_check_constraints(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_appointment(self.maran, FIXED_MONDAY, time(10, 0), patient_age=121)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Doctor.objects.filter(pk=self.maran.pk).update(rating=Decimal('5.5'))
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Doctor.objects.filter(pk=self.maran.pk).update(consultation_fee=Decimal('-1'))

    # -- Model.clean() business validation ---------------------------------

    def _clean_appointment(self, **overrides):
        data = {
            'doctor': self.maran,
            'date': FIXED_MONDAY,
            'slot_time': time(10, 0),
            'patient_name': 'Meena Krishnan',
            'patient_age': 45,
            'patient_gender': Appointment.Gender.FEMALE,
            'patient_phone': '9876543210',
            'reason': 'Follow-up visit',
        }
        data.update(overrides)
        return Appointment(**data)

    def test_clean_accepts_a_valid_appointment(self):
        self._clean_appointment().full_clean()

    def test_clean_rejects_non_consulting_weekday(self):
        with self.assertRaises(ValidationError) as ctx:
            self._clean_appointment(date=FIXED_SUNDAY).full_clean()
        self.assertIn('date', ctx.exception.message_dict)
        self.assertIn('does not consult on Sunday', ctx.exception.message_dict['date'][0])
        self.assertIn('Mon, Wed, Fri', ctx.exception.message_dict['date'][0])

    def test_clean_rejects_invalid_slot_times(self):
        for slot in (time(9, 0), time(10, 15), time(15, 0), time(15, 30), time(22, 0)):
            with self.subTest(slot=slot):
                with self.assertRaises(ValidationError) as ctx:
                    self._clean_appointment(slot_time=slot).full_clean()
                self.assertIn('slot_time', ctx.exception.message_dict)

    def test_clean_accepts_first_and_last_slots(self):
        self._clean_appointment(slot_time=time(10, 0)).full_clean()
        self._clean_appointment(slot_time=time(14, 30)).full_clean()

    def test_clean_rejects_clash_with_active_appointment_only(self):
        existing = make_appointment(self.maran, FIXED_MONDAY, time(10, 0))
        with self.assertRaises(ValidationError) as ctx:
            self._clean_appointment().full_clean()
        self.assertIn('slot_time', ctx.exception.message_dict)

        # The appointment being edited does not clash with itself.
        existing.refresh_from_db()
        existing.reason = 'Updated reason'
        existing.full_clean()

        # Once the existing appointment is cancelled the slot is free again.
        existing.status = Appointment.Status.CANCELLED
        existing.save()
        self._clean_appointment().full_clean()

    def test_clean_ignores_slot_rules_for_cancelled_appointments_when_no_slot(self):
        # Defensive: clean() returns early when the required values are missing.
        appointment = Appointment(doctor=self.maran, date=None, slot_time=None)
        self.assertIsNone(appointment.clean())
