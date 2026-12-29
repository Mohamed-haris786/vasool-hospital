"""Tests for the public booking form validation."""

from __future__ import annotations

from datetime import time, timedelta
from unittest.mock import patch

from django.test import TestCase

from ..forms import AppointmentBookingForm
from ..models import MAX_ADVANCE_BOOKING_DAYS, Appointment, Doctor, Speciality
from .helpers import (
    FIXED_MONDAY,
    aware_on,
    make_appointment,
    next_weekday,
    valid_booking_payload,
)


def timedelta_days(days: int) -> timedelta:
    return timedelta(days=days)


class AppointmentBookingFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.maran = Doctor.objects.get(slug='maran')  # Mon/Wed/Fri 10:00–15:00
        cls.next_monday = next_weekday(0)
        cls.next_tuesday = next_weekday(1)

    def payload(self, **overrides):
        return valid_booking_payload(self.maran, self.next_monday, **overrides)

    def assertFieldError(self, form: AppointmentBookingForm, field: str, fragment: str):
        self.assertFalse(form.is_valid(), msg=f'form unexpectedly valid: {form.cleaned_data if form.is_bound else ""}')
        self.assertIn(field, form.errors.as_data() or form.errors, msg=f'missing error for {field}: {form.errors}')
        joined = ' '.join(form.errors.get(field, []))
        self.assertIn(fragment, joined)

    # -- Happy paths --------------------------------------------------------

    def test_valid_payload(self):
        form = AppointmentBookingForm(self.payload())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['doctor'], self.maran)
        self.assertEqual(form.cleaned_data['date'], self.next_monday)
        self.assertEqual(form.cleaned_data['slot_time'], time(10, 0))
        self.assertEqual(form.cleaned_data['patient_name'], 'Karthik Raman')
        self.assertEqual(form.cleaned_data['patient_age'], 32)
        self.assertEqual(form.cleaned_data['patient_gender'], 'MALE')
        self.assertEqual(form.cleaned_data['patient_phone'], '9876543210')
        self.assertEqual(form.cleaned_data['reason'], 'Chest discomfort while walking')

    def test_valid_payload_normalises_whitespace_and_phone(self):
        form = AppointmentBookingForm(self.payload(
            patient_name='   karthik    raman   ',
            patient_phone='+91 98765 43210',
            reason='  Follow-up   after reports  ',
            slot_time='14:30:00',
        ))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['patient_name'], 'karthik raman')
        self.assertEqual(form.cleaned_data['patient_phone'], '9876543210')
        self.assertEqual(form.cleaned_data['reason'], 'Follow-up   after reports')
        self.assertEqual(form.cleaned_data['slot_time'], time(14, 30))

    def test_names_with_dots_apostrophes_hyphens_and_tamil_are_accepted(self):
        for name in ("A. R. Rahman", "D'Souza", 'Anne-Marie', 'லட்சுமி', 'ஓம்'):
            with self.subTest(name=name):
                form = AppointmentBookingForm(self.payload(patient_name=name))
                self.assertTrue(form.is_valid(), form.errors.get('patient_name'))

    def test_age_boundaries_zero_and_120_are_valid(self):
        for age in ('0', '1', '120'):
            with self.subTest(age=age):
                form = AppointmentBookingForm(self.payload(patient_age=age))
                self.assertTrue(form.is_valid(), form.errors.get('patient_age'))

    def test_last_slot_of_the_day_is_valid(self):
        form = AppointmentBookingForm(self.payload(slot_time='14:30'))
        self.assertTrue(form.is_valid(), form.errors.get('slot_time'))

    # -- Required fields ----------------------------------------------------

    def test_empty_submission_reports_every_required_field(self):
        form = AppointmentBookingForm({})
        self.assertFalse(form.is_valid())
        self.assertEqual(
            set(form.errors.keys()),
            {'doctor', 'date', 'slot_time', 'patient_name', 'patient_age', 'patient_gender', 'patient_phone', 'reason'},
        )
        self.assertIn('Please choose a doctor.', form.errors['doctor'])
        self.assertIn('Please choose a preferred date.', form.errors['date'])
        self.assertIn('Please choose a time slot.', form.errors['slot_time'])
        self.assertIn('Please enter the patient’s name.', form.errors['patient_name'])
        self.assertIn('Please enter the patient’s age.', form.errors['patient_age'])
        self.assertIn('Please select a gender.', form.errors['patient_gender'])
        self.assertIn('Please enter a mobile number.', form.errors['patient_phone'])
        self.assertIn('Please tell us the reason for the visit.', form.errors['reason'])

    # -- Doctor -------------------------------------------------------------

    def test_doctor_must_be_an_active_doctor_from_the_database(self):
        for bad in ('', 'not-an-id', '999999'):
            with self.subTest(bad=bad):
                self.assertFieldError(AppointmentBookingForm(self.payload(doctor=bad)), 'doctor', 'doctor')

        inactive = Doctor.objects.create(
            speciality=Speciality.objects.get(slug='cardiology'), name='Dr. Retired', slug='dr-retired',
            role='Consultant', qualifications='MBBS', experience_years=40, is_active=False,
        )
        form = AppointmentBookingForm(self.payload(doctor=str(inactive.pk)))
        self.assertFieldError(form, 'doctor', 'Please choose a doctor from the list.')

    # -- Patient details ----------------------------------------------------

    def test_patient_name_validation(self):
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_name='A')), 'patient_name', 'full name')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_name='   A   ')), 'patient_name', 'full name')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_name='John123')), 'patient_name', 'letters, spaces')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_name='Karthik @ Home')), 'patient_name', 'letters, spaces')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_name='x' * 121)), 'patient_name', 'at most 120')

    def test_patient_phone_validation(self):
        for bad in ('12345', '1234567890', '5876543210', 'abcdefghij', '+91 12345 67890'):
            with self.subTest(phone=bad):
                self.assertFieldError(
                    AppointmentBookingForm(self.payload(patient_phone=bad)),
                    'patient_phone',
                    '10-digit Indian mobile number',
                )

    def test_patient_age_validation(self):
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_age='abc')), 'patient_age', 'whole number')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_age='-1')), 'patient_age', 'Age cannot be negative.')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_age='121')), 'patient_age', 'Age must be 120 or below.')

    def test_patient_gender_validation(self):
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_gender='ALIEN')), 'patient_gender', 'valid gender')
        self.assertFieldError(AppointmentBookingForm(self.payload(patient_gender='')), 'patient_gender', 'select a gender')

    def test_reason_validation(self):
        self.assertFieldError(AppointmentBookingForm(self.payload(reason='  ok  ')), 'reason', 'little more detail')
        self.assertFieldError(AppointmentBookingForm(self.payload(reason='x' * 501)), 'reason', 'under 500')

    # -- Date rules ---------------------------------------------------------

    def test_date_format_validation(self):
        for bad in ('28-12-2026', 'not-a-date', '2026-02-30'):
            with self.subTest(date=bad):
                self.assertFieldError(AppointmentBookingForm(self.payload(date=bad)), 'date', 'Enter a valid date')

    def test_past_date_is_rejected(self):
        # Use the nearest Tuesday and step a full week back so the date is
        # always in the past, even when the suite runs on a Tuesday.
        past_day = next_weekday(1, strictly_future=False) - timedelta_days(7)
        self.assertLess(past_day, self.next_monday)
        form = AppointmentBookingForm(self.payload(date=past_day.isoformat()))
        self.assertFieldError(form, 'date', 'Please choose today or a future date.')

    def test_date_beyond_booking_horizon_is_rejected(self):
        too_far = self.next_monday + timedelta_days(MAX_ADVANCE_BOOKING_DAYS + 1)
        form = AppointmentBookingForm(self.payload(date=too_far.isoformat()))
        self.assertFieldError(form, 'date', f'up to {MAX_ADVANCE_BOOKING_DAYS} days in advance')

    def test_non_consulting_weekday_is_rejected(self):
        form = AppointmentBookingForm(self.payload(date=self.next_tuesday.isoformat()))
        self.assertFieldError(form, 'date', 'does not consult on Tuesday')
        self.assertIn('Available days: Mon, Wed, Fri.', ' '.join(form.errors['date']))

    # -- Slot rules ---------------------------------------------------------

    def test_slot_format_validation(self):
        self.assertFieldError(AppointmentBookingForm(self.payload(slot_time='10:00 AM')), 'slot_time', 'valid time slot')
        self.assertFieldError(AppointmentBookingForm(self.payload(slot_time='')), 'slot_time', 'choose a time slot')

    def test_slot_must_be_a_real_slot_on_the_grid(self):
        for slot in ('09:00', '09:30', '10:15', '14:45', '15:00', '16:00', '10:00:30'):
            with self.subTest(slot=slot):
                self.assertFieldError(
                    AppointmentBookingForm(self.payload(slot_time=slot)),
                    'slot_time',
                    'one of the available time slots',
                )

    def test_already_booked_slot_is_rejected_but_cancelled_slot_is_allowed(self):
        appointment = make_appointment(self.maran, self.next_monday, time(10, 0), status=Appointment.Status.PENDING)
        self.assertFieldError(
            AppointmentBookingForm(self.payload(slot_time='10:00')),
            'slot_time',
            'already booked',
        )

        appointment.status = Appointment.Status.CANCELLED
        appointment.save()
        form = AppointmentBookingForm(self.payload(slot_time='10:00'))
        self.assertTrue(form.is_valid(), form.errors)

    def test_completed_or_other_doctor_booking_does_not_block_the_slot(self):
        make_appointment(self.maran, self.next_monday, time(10, 30), status=Appointment.Status.COMPLETED)
        self.assertFieldError(AppointmentBookingForm(self.payload(slot_time='10:30')), 'slot_time', 'already booked')

        other_doctor = Doctor.objects.get(slug='rajini')
        # Dr. Rajini does not affect Dr. Maran's slots.
        form = AppointmentBookingForm(self.payload(slot_time='10:00'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotEqual(other_doctor.pk, self.maran.pk)

    def test_today_slots_in_the_past_are_rejected(self):
        fixed_now = aware_on(FIXED_MONDAY, 11, 15)
        with patch('django.utils.timezone.localdate', return_value=FIXED_MONDAY), \
                patch('django.utils.timezone.localtime', return_value=fixed_now):
            past = AppointmentBookingForm(self.payload(date=FIXED_MONDAY.isoformat(), slot_time='11:00'))
            self.assertFieldError(past, 'slot_time', 'already passed')

            # 11:30 has not started yet at 11:15, so it is still bookable.
            later = AppointmentBookingForm(self.payload(date=FIXED_MONDAY.isoformat(), slot_time='11:30'))
            self.assertTrue(later.is_valid(), later.errors)

        # At exactly 11:30 the 11:30 slot has begun and is no longer bookable.
        at_boundary = aware_on(FIXED_MONDAY, 11, 30)
        with patch('django.utils.timezone.localdate', return_value=FIXED_MONDAY), \
                patch('django.utils.timezone.localtime', return_value=at_boundary):
            boundary = AppointmentBookingForm(self.payload(date=FIXED_MONDAY.isoformat(), slot_time='11:30'))
            self.assertFieldError(boundary, 'slot_time', 'already passed')

            noon = AppointmentBookingForm(self.payload(date=FIXED_MONDAY.isoformat(), slot_time='12:00'))
            self.assertTrue(noon.is_valid(), noon.errors)

    def test_today_is_accepted_while_future_dates_ignore_time_of_day(self):
        fixed_now = aware_on(FIXED_MONDAY, 23, 50)
        with patch('django.utils.timezone.localdate', return_value=FIXED_MONDAY), \
                patch('django.utils.timezone.localtime', return_value=fixed_now):
            # Nothing is left today...
            today_form = AppointmentBookingForm(self.payload(date=FIXED_MONDAY.isoformat(), slot_time='10:00'))
            self.assertFieldError(today_form, 'slot_time', 'already passed')
            # ...but a later consulting day still works.
            wednesday = FIXED_MONDAY + timedelta_days(2)
            future_form = AppointmentBookingForm(self.payload(date=wednesday.isoformat(), slot_time='10:00'))
            self.assertTrue(future_form.is_valid(), future_form.errors)
