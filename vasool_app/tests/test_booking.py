"""Tests for the home page, public booking flow, slots API and confirmation page."""

from __future__ import annotations

import re
from datetime import time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import MAX_ADVANCE_BOOKING_DAYS, Appointment, Doctor, Speciality
from ..services import SlotUnavailable
from .helpers import (
    make_appointment,
    next_weekday,
    previous_weekday,
    valid_booking_payload,
)

FEE_STRINGS = ('₹500', '₹650', '₹700', '₹750', '₹800', '₹1,000')


class HomePageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.maran = Doctor.objects.get(slug='maran')
        cls.raja = Doctor.objects.get(slug='vasool-raja')

    def test_home_renders_doctors_and_specialities_from_database(self):
        today = timezone.localdate()
        response = self.client.get(reverse('vasool_app:home'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'home.html')

        doctors = list(response.context['doctors'])
        self.assertEqual(len(doctors), 6)
        self.assertEqual(
            {doctor.slug for doctor in doctors},
            {'vasool-raja', 'maran', 'rajini', 'prakash-raj', 'surya', 'vikram'},
        )
        self.assertEqual(len(response.context['specialties']), 6)
        self.assertEqual(response.context['featured_doctor'].slug, 'maran')
        self.assertEqual(response.context['today_iso'], today.isoformat())
        self.assertEqual(
            response.context['max_date_iso'],
            (today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)).isoformat(),
        )

        for doctor in doctors:
            self.assertContains(response, doctor.name)
            self.assertNotEqual(doctor._next_available, 'Call for slots')
        self.assertContains(response, 'Cardiology')
        self.assertContains(response, 'Neurology &amp; Spine')
        self.assertContains(response, 'href="/book/?doctor=maran"')
        self.assertContains(response, 'data-doctor="maran"')
        self.assertContains(response, 'data-filter="cardiology"')
        self.assertContains(response, 'data-filter="all"')

    def test_home_never_shows_consultation_fees_publicly(self):
        response = self.client.get(reverse('vasool_app:home'))
        body = response.content.decode()
        self.assertNotIn('₹', body)
        for fee in FEE_STRINGS:
            self.assertNotIn(fee, body)
        self.assertNotIn('consultation fee', body.lower())
        self.assertEqual(body.count('Fee shared after booking'), 6)
        self.assertNotIn('consultation_fee', body)

    def test_home_header_shows_emergency_and_lighter_ghost_booking_button(self):
        response = self.client.get(reverse('vasool_app:home'))
        html = response.content.decode()
        self.assertContains(response, '<small>Emergency</small>')
        self.assertNotContains(response, 'Call us anytime')
        # Home header uses the light ghost CTA; subpages keep the primary button.
        self.assertRegex(html, r'class="btn btn--ghost btn--sm header__book"')
        self.assertNotRegex(html, r'class="btn btn--primary btn--sm header__book"')
        self.assertIn('aria-label="Emergency — call +91 98765 43210"', html)

    def test_home_hides_inactive_doctors_and_recomputes_counts(self):
        Doctor.objects.filter(pk=self.maran.pk).update(is_active=False)
        response = self.client.get(reverse('vasool_app:home'))
        self.assertEqual(len(response.context['doctors']), 5)
        # No doctor card, quick-finder option or booking link for the inactive doctor...
        self.assertNotContains(response, 'data-doctor="maran"')
        self.assertNotContains(response, 'value="maran"')
        self.assertNotContains(response, 'href="/book/?doctor=maran"')
        self.assertEqual(response.content.decode().count('class="doctor-card reveal"'), 5)
        self.assertContains(response, 'Showing 5 of 5 doctors')
        # ...and the featured doctor falls back to the first active doctor.
        self.assertNotEqual(response.context['featured_doctor'].pk, self.maran.pk)
        self.assertContains(response, f'<strong>{response.context["featured_doctor"].name}</strong>')

    def test_home_handles_no_doctors_gracefully(self):
        Appointment.objects.all().delete()
        Doctor.objects.all().delete()
        response = self.client.get(reverse('vasool_app:home'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['doctors']), [])
        self.assertIsNone(response.context['featured_doctor'])
        self.assertNotIn('₹', response.content.decode())


class BookingPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.maran = Doctor.objects.get(slug='maran')      # Mon/Wed/Fri 10:00–15:00
        cls.raja = Doctor.objects.get(slug='vasool-raja')  # Mon–Sat 09:00–14:00
        cls.cardiology = Speciality.objects.get(slug='cardiology')

    def setUp(self):
        self.url = reverse('vasool_app:book')
        self.today = timezone.localdate()
        self.max_day = self.today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)
        self.next_monday = next_weekday(0)
        self.next_tuesday = next_weekday(1)

    def payload(self, **overrides):
        return valid_booking_payload(self.maran, self.next_monday, **overrides)

    # -- GET ----------------------------------------------------------------

    def test_get_renders_booking_form_without_fees(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'booking.html')
        html = response.content.decode()

        self.assertNotIn('₹', html)
        self.assertNotIn('consultation_fee', html)
        self.assertNotIn('fee_display', html)
        self.assertNotIn('800', re.sub(r'value="\d+"|width="\d+"|height="\d+"|data-doctor="\d*"', '', html))

        self.assertContains(response, 'Choose a doctor')
        self.assertContains(response, 'Your consultation fee will be shown on the confirmation page after you book.')
        self.assertContains(response, 'Fee shown after confirmation')
        self.assertContains(response, 'data-slots-url="/api/slots/"')
        self.assertContains(response, f'min="{self.today.isoformat()}"')
        self.assertContains(response, f'max="{self.max_day.isoformat()}"')
        self.assertContains(response, 'data-speciality-filter="cardiology"')
        self.assertContains(response, 'data-speciality-filter="all"')
        self.assertEqual(html.count('name="doctor"'), 6)
        self.assertEqual(html.count('name="patient_gender"'), 3)
        for name in ('patient_name', 'patient_age', 'patient_phone', 'reason', 'date'):
            self.assertContains(response, f'name="{name}"')
        for doctor in Doctor.objects.filter(is_active=True):
            self.assertContains(response, doctor.name)
        self.assertContains(response, 'Choose a doctor to see available time slots.')
        self.assertNotContains(response, 'name="slot_time" value="10:00"')

    def test_get_prefills_from_query_and_renders_server_side_slots(self):
        response = self.client.get(self.url, {
            'speciality': 'cardiology', 'doctor': 'maran', 'date': self.next_monday.isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_doctor'], self.maran)
        self.assertEqual(response.context['selected_day'], self.next_monday)
        self.assertEqual(response.context['selected_date_value'], self.next_monday.isoformat())
        self.assertEqual(response.context['selected_speciality'], 'cardiology')
        self.assertEqual([g['name'] for g in response.context['slot_groups']], ['Morning', 'Afternoon'])

        html = response.content.decode()
        self.assertRegex(html, rf'name="doctor" value="{self.maran.pk}"\s+checked')
        self.assertIn(f'value="{self.next_monday.isoformat()}"', html)
        self.assertEqual(html.count('name="slot_time"'), 10)
        self.assertIn('value="10:00"', html)
        self.assertIn('10:00 AM', html)
        self.assertIn('2:30 PM', html)
        self.assertNotIn('₹', html)

    def test_get_prefill_by_pk_and_doctor_speciality_wins(self):
        response = self.client.get(self.url, {
            'speciality': 'neurology', 'doctor': str(self.maran.pk), 'date': self.next_monday.isoformat(),
        })
        self.assertEqual(response.context['selected_doctor'], self.maran)
        self.assertEqual(response.context['selected_speciality'], 'cardiology')

    def test_get_speciality_filter_without_doctor_and_all_alias(self):
        response = self.client.get(self.url, {'speciality': 'neurology'})
        self.assertIsNone(response.context['selected_doctor'])
        self.assertEqual(response.context['selected_speciality'], 'neurology')
        self.assertRegex(
            response.content.decode(),
            r'class="bchip is-active"\s+data-speciality-filter="neurology"',
        )
        self.assertContains(response, 'Choose a doctor to see available time slots.')

        response = self.client.get(self.url, {'doctor': 'all'})
        self.assertIsNone(response.context['selected_doctor'])
        self.assertEqual(response.context['selected_speciality'], '')
        self.assertRegex(response.content.decode(), r'class="bchip is-active"\s+data-speciality-filter="all"')

    def test_get_with_doctor_but_no_date_asks_for_a_date(self):
        response = self.client.get(self.url, {'doctor': 'maran'})
        self.assertEqual(response.context['selected_doctor'], self.maran)
        self.assertIsNone(response.context['selected_day'])
        self.assertContains(response, 'Pick a preferred date to see available time slots.')
        self.assertEqual(response.context['slot_groups'], [])
        self.assertContains(response, f'value="{self.maran.pk}"')

    def test_get_ignores_unknown_doctor_and_speciality(self):
        for params in ({'doctor': 'does-not-exist'}, {'doctor': '999999'}, {'speciality': 'astrology'}):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.context['selected_doctor'])
                self.assertEqual(response.context['selected_speciality'], '')

    def test_get_ignores_invalid_past_and_far_future_dates(self):
        bad_dates = [
            'not-a-date',
            (self.today - timedelta(days=1)).isoformat(),
            (self.today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS + 1)).isoformat(),
            '2026-02-30',
        ]
        for bad in bad_dates:
            with self.subTest(date=bad):
                response = self.client.get(self.url, {'doctor': 'maran', 'date': bad})
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.context['selected_day'])
                self.assertEqual(response.context['selected_date_value'], '')
                self.assertContains(response, 'Pick a preferred date to see available time slots.')
                self.assertNotContains(response, 'name="slot_time"', html=False)

    def test_get_non_consulting_day_explains_schedule(self):
        response = self.client.get(self.url, {'doctor': 'maran', 'date': self.next_tuesday.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_day'], self.next_tuesday)
        self.assertEqual(response.context['slot_groups'], [])
        self.assertContains(response, 'Dr. Maran does not consult on Tuesday.')
        self.assertContains(response, 'Consulting days: Mon, Wed, Fri.')
        self.assertRegex(response.content.decode(), rf'name="doctor" value="{self.maran.pk}"\s+checked')

    def test_get_hides_inactive_doctors_and_ignores_them_in_query(self):
        Doctor.objects.filter(pk=self.maran.pk).update(is_active=False)
        response = self.client.get(self.url, {'doctor': 'maran', 'date': self.next_monday.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Dr. Maran')
        self.assertIsNone(response.context['selected_doctor'])
        self.assertContains(response, 'Choose a doctor to see available time slots.')
        # A removed doctor cannot be booked either.
        post = self.client.post(self.url, self.payload())
        self.assertEqual(post.status_code, 200)
        self.assertContains(post, 'Please choose a doctor from the list.')
        self.assertEqual(Appointment.objects.count(), 0)

    # -- POST success -------------------------------------------------------

    def test_post_valid_creates_pending_appointment_and_redirects_to_confirmation(self):
        response = self.client.post(self.url, self.payload())
        self.assertEqual(Appointment.objects.count(), 1)
        appointment = Appointment.objects.get()
        confirmation_url = reverse('vasool_app:confirmation', args=[appointment.confirmation_id])

        self.assertRedirects(response, confirmation_url, fetch_redirect_response=False)
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertEqual(appointment.doctor, self.maran)
        self.assertEqual(appointment.date, self.next_monday)
        self.assertEqual(appointment.slot_time, time(10, 0))
        self.assertEqual(appointment.patient_name, 'Karthik Raman')
        self.assertEqual(appointment.patient_age, 32)
        self.assertEqual(appointment.patient_gender, Appointment.Gender.MALE)
        self.assertEqual(appointment.patient_phone, '9876543210')
        self.assertEqual(appointment.reason, 'Chest discomfort while walking')
        self.assertRegex(appointment.confirmation_id, r'^VH-\d{6}-\d{5}$')
        self.assertEqual(list(self.client.session['my_bookings']), [appointment.pk])

        # The fee appears only now, on the confirmation page.
        page = self.client.get(confirmation_url)
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        for fragment in (
            appointment.confirmation_id, 'Karthik Raman', 'Dr. Maran', 'Cardiology',
            '10:00 AM – 10:30 AM', 'Chest discomfort while walking', '₹800',
            'Consultation fee', 'Shown only after booking',
            self.next_monday.strftime('%d %b %Y'),
        ):
            self.assertIn(fragment, html, msg=fragment)

    def test_post_follow_redirect_shows_confirmation(self):
        response = self.client.post(self.url, self.payload(), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.redirect_chain), 1)
        appointment = Appointment.objects.get()
        self.assertContains(response, appointment.confirmation_id)
        self.assertContains(response, '₹800')
        self.assertContains(response, 'Appointment confirmed')

    def test_post_normalises_patient_fields(self):
        payload = self.payload(
            patient_name='  karthik    raman  ',
            patient_phone='+91 98765 43210',
            reason='   Follow-up visit   ',
            slot_time='14:30',
            patient_age='45',
            patient_gender='FEMALE',
        )
        response = self.client.post(self.url, payload)
        self.assertEqual(response.status_code, 302)
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.patient_name, 'karthik raman')
        self.assertEqual(appointment.patient_phone, '9876543210')
        self.assertEqual(appointment.reason, 'Follow-up visit')
        self.assertEqual(appointment.slot_time, time(14, 30))
        self.assertEqual(appointment.patient_age, 45)
        self.assertEqual(appointment.patient_gender, Appointment.Gender.FEMALE)

    def test_post_two_slots_for_same_patient_session_appends_both(self):
        first = self.client.post(self.url, self.payload())
        second = self.client.post(self.url, self.payload(slot_time='10:30', patient_name='Karthik Raman'))
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        appointments = list(Appointment.objects.order_by('pk'))
        self.assertEqual(len(appointments), 2)
        self.assertEqual(list(self.client.session['my_bookings']), [a.pk for a in appointments])

    # -- POST failures ------------------------------------------------------

    def test_post_duplicate_slot_is_rejected_for_another_patient(self):
        first = Client()
        self.assertEqual(first.post(self.url, self.payload()).status_code, 302)

        second = Client()
        response = second.post(self.url, self.payload(
            patient_name='Second Patient', patient_phone='9123456780', patient_age='54',
        ))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(Appointment.objects.get().patient_name, 'Karthik Raman')
        html = response.content.decode()
        self.assertIn('Sorry, this slot is already booked. Please choose another available slot.', html)
        self.assertIn('Please check the highlighted fields below.', html)
        # Entered values are preserved and the taken slot is no longer offered.
        self.assertIn('value="Second Patient"', html)
        self.assertIn('value="9123456780"', html)
        self.assertRegex(html, rf'name="doctor" value="{self.maran.pk}"\s+checked')
        self.assertIn(f'value="{self.next_monday.isoformat()}"', html)
        self.assertEqual(html.count('name="slot_time"'), 9)
        self.assertNotIn('value="10:00"', html)

    def test_post_slot_taken_between_validation_and_save_is_handled(self):
        message = 'Sorry, this slot was just booked by someone else. Please choose another available slot.'
        with patch('vasool_app.views.book_appointment', side_effect=SlotUnavailable(message)) as mocked:
            response = self.client.post(self.url, self.payload())
        mocked.assert_called_once()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Appointment.objects.count(), 0)
        html = response.content.decode()
        self.assertIn(message, html)
        self.assertRegex(html, r'id="slotError"\s*>\s*' + re.escape(message))
        self.assertNotIn('id="slotError" hidden', html)
        self.assertIn('value="Karthik Raman"', html)

    def test_post_other_doctor_same_time_is_allowed(self):
        first = self.client.post(self.url, self.payload())
        second = self.client.post(self.url, valid_booking_payload(self.raja, self.next_monday, slot='10:00'))
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(Appointment.objects.count(), 2)
        self.assertEqual(
            set(Appointment.objects.values_list('doctor__slug', flat=True)),
            {'maran', 'vasool-raja'},
        )

    def test_post_invalid_payloads_do_not_create_appointments(self):
        yesterday = self.today - timedelta(days=1)
        too_far = self.next_monday + timedelta(days=MAX_ADVANCE_BOOKING_DAYS + 1)
        cases = [
            ('missing name', {'patient_name': ''}, 'Please enter the patient’s name.'),
            ('short name', {'patient_name': 'A'}, 'Please enter the patient’s full name.'),
            ('symbols in name', {'patient_name': 'John123'}, 'Name may contain letters'),
            ('bad phone', {'patient_phone': '12345'}, 'Enter a valid 10-digit Indian mobile number'),
            ('age too high', {'patient_age': '150'}, 'Age must be 120 or below.'),
            ('age not a number', {'patient_age': 'abc'}, 'Age must be a whole number.'),
            ('missing gender', {'patient_gender': ''}, 'Please select a gender.'),
            ('short reason', {'reason': 'no'}, 'Please describe the reason for the visit in a little more detail.'),
            ('bad slot grid', {'slot_time': '10:15'}, 'Please choose one of the available time slots.'),
            ('slot before hours', {'slot_time': '09:00'}, 'Please choose one of the available time slots.'),
            ('slot at end time', {'slot_time': '15:00'}, 'Please choose one of the available time slots.'),
            ('bad slot format', {'slot_time': '10:00 AM'}, 'Please choose a valid time slot.'),
            ('bad date format', {'date': '28-12-2026'}, 'Enter a valid date (YYYY-MM-DD).'),
            ('past date', {'date': yesterday.isoformat()}, 'Please choose today or a future date.'),
            ('date beyond horizon', {'date': too_far.isoformat()}, 'Appointments can be booked up to 60 days in advance.'),
            ('non-consulting day', {'date': self.next_tuesday.isoformat()}, 'Dr. Maran does not consult on Tuesday.'),
            ('unknown doctor', {'doctor': '999999'}, 'Please choose a doctor from the list.'),
        ]
        for label, overrides, expected in cases:
            with self.subTest(label=label):
                response = self.client.post(self.url, self.payload(**overrides))
                self.assertEqual(response.status_code, 200, msg=label)
                html = response.content.decode()
                self.assertIn(expected, html, msg=label)
                self.assertIn('Please check the highlighted fields below.', html, msg=label)
                self.assertEqual(Appointment.objects.count(), 0, msg=label)

    def test_post_error_preserves_selected_doctor_date_and_slot(self):
        response = self.client.post(self.url, self.payload(patient_phone='12345'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_doctor'], self.maran)
        self.assertEqual(response.context['selected_day'], self.next_monday)
        self.assertEqual(response.context['selected_slot'], '10:00')
        html = response.content.decode()
        self.assertRegex(html, rf'name="doctor" value="{self.maran.pk}"\s+checked')
        self.assertRegex(html, r'name="slot_time" value="10:00"\s+checked')
        self.assertIn(f'value="{self.next_monday.isoformat()}"', html)
        self.assertIn('value="12345"', html)

    def test_get_after_booking_hides_the_booked_slot(self):
        make_appointment(self.maran, self.next_monday, time(10, 0))
        response = self.client.get(self.url, {'doctor': 'maran', 'date': self.next_monday.isoformat()})
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count('name="slot_time"'), 9)
        self.assertNotIn('value="10:00"', html)
        self.assertIn('value="10:30"', html)

    def test_cancelled_booking_puts_the_slot_back_on_the_page(self):
        appointment = make_appointment(self.maran, self.next_monday, time(10, 0))
        appointment.status = Appointment.Status.CANCELLED
        appointment.save()
        response = self.client.get(self.url, {'doctor': 'maran', 'date': self.next_monday.isoformat()})
        self.assertEqual(response.content.decode().count('name="slot_time"'), 10)

    def test_csrf_token_present_on_booking_form(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, 'method="post"')
        self.assertContains(response, f'action="{self.url}"')


class SlotsApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.maran = Doctor.objects.get(slug='maran')
        cls.cardiology = Speciality.objects.get(slug='cardiology')

    def setUp(self):
        self.url = reverse('vasool_app:slots')
        self.today = timezone.localdate()
        self.next_monday = next_weekday(0)
        self.next_tuesday = next_weekday(1)

    def test_missing_or_invalid_doctor_returns_400(self):
        inactive = Doctor.objects.create(
            speciality=self.cardiology, name='Dr. Inactive', slug='dr-inactive',
            role='Consultant', qualifications='MBBS', experience_years=5, is_active=False,
        )
        cases = [
            {'date': self.next_monday.isoformat()},
            {'doctor': 'abc', 'date': self.next_monday.isoformat()},
            {'doctor': '999999', 'date': self.next_monday.isoformat()},
            {'doctor': str(inactive.pk), 'date': self.next_monday.isoformat()},
        ]
        for params in cases:
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response['Cache-Control'], 'no-store')
                payload = response.json()
                self.assertFalse(payload['working'])
                self.assertEqual(payload['groups'], [])
                self.assertIn('choose a doctor', payload['message'].lower())

    def test_missing_or_invalid_date_returns_400(self):
        for params in ({'doctor': str(self.maran.pk)}, {'doctor': str(self.maran.pk), 'date': 'nope'}, {'doctor': str(self.maran.pk), 'date': '2026-13-40'}):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response['Cache-Control'], 'no-store')
                payload = response.json()
                self.assertFalse(payload['working'])
                self.assertEqual(payload['groups'], [])
                self.assertIn('valid date', payload['message'].lower())

    def test_valid_request_returns_groups_with_no_store_cache_header(self):
        response = self.client.get(self.url, {'doctor': str(self.maran.pk), 'date': self.next_monday.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response['Content-Type'], 'application/json')
        payload = response.json()
        self.assertEqual(payload['doctor'], self.maran.pk)
        self.assertEqual(payload['date'], self.next_monday.isoformat())
        self.assertTrue(payload['working'])
        self.assertEqual(payload['message'], '')
        self.assertEqual([g['name'] for g in payload['groups']], ['Morning', 'Afternoon'])
        self.assertEqual(payload['groups'][0]['slots'][0], {'value': '10:00', 'label': '10:00 AM'})
        self.assertEqual(payload['groups'][1]['slots'][-1], {'value': '14:30', 'label': '2:30 PM'})
        self.assertEqual(sum(len(g['slots']) for g in payload['groups']), 10)
        self.assertNotIn('fee', response.content.decode().lower())
        self.assertNotIn('₹', response.content.decode())

    def test_slots_reflect_bookings_and_cancellations(self):
        pending = make_appointment(self.maran, self.next_monday, time(10, 0))
        make_appointment(self.maran, self.next_monday, time(10, 30), status=Appointment.Status.COMPLETED)
        make_appointment(self.maran, self.next_monday, time(11, 0), status=Appointment.Status.CANCELLED)
        response = self.client.get(self.url, {'doctor': str(self.maran.pk), 'date': self.next_monday.isoformat()})
        payload = response.json()
        values = [slot['value'] for group in payload['groups'] for slot in group['slots']]
        self.assertEqual(len(values), 8)
        self.assertNotIn('10:00', values)
        self.assertNotIn('10:30', values)
        self.assertIn('11:00', values)

        pending.status = Appointment.Status.CANCELLED
        pending.save()
        values = [slot['value'] for group in self.client.get(
            self.url, {'doctor': str(self.maran.pk), 'date': self.next_monday.isoformat()},
        ).json()['groups'] for slot in group['slots']]
        self.assertIn('10:00', values)
        self.assertEqual(len(values), 9)

    def test_all_slots_booked_returns_empty_groups_with_message(self):
        for offset in range(0, 300, 30):
            minute = 10 * 60 + offset
            make_appointment(self.maran, self.next_monday, time(minute // 60, minute % 60))
        response = self.client.get(self.url, {'doctor': str(self.maran.pk), 'date': self.next_monday.isoformat()})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('All slots for Dr. Maran', payload['message'])
        self.assertIn('are booked', payload['message'])

    def test_non_consulting_day_returns_working_false(self):
        response = self.client.get(self.url, {'doctor': str(self.maran.pk), 'date': self.next_tuesday.isoformat()})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('does not consult on Tuesday', payload['message'])

    def test_past_date_and_beyond_horizon_messages(self):
        last_monday = previous_weekday(0)  # strictly before today
        response = self.client.get(self.url, {'doctor': str(self.maran.pk), 'date': last_monday.isoformat()})
        payload = response.json()
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('This date is in the past', payload['message'])

        far_day = next_weekday(0, after=self.today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS))
        response = self.client.get(self.url, {'doctor': str(self.maran.pk), 'date': far_day.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        payload = response.json()
        self.assertTrue(payload['working'])
        self.assertEqual(payload['groups'], [])
        self.assertIn('up to 60 days in advance', payload['message'])


class ConfirmationPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.maran = Doctor.objects.get(slug='maran')
        cls.next_monday = next_weekday(0)
        cls.appointment = make_appointment(
            cls.maran, cls.next_monday, time(10, 0),
            patient_name='Karthik Raman', patient_phone='9876543210',
            patient_age=32, patient_gender=Appointment.Gender.MALE,
            reason='Chest discomfort while walking',
        )
        cls.url = reverse('vasool_app:confirmation', args=[cls.appointment.confirmation_id])

    def _owner_client(self, pks=None):
        client = Client()
        session = client.session
        session['my_bookings'] = pks if pks is not None else [self.appointment.pk]
        session.save()
        return client

    def test_stranger_without_session_gets_404(self):
        self.assertEqual(Client().get(self.url).status_code, 404)

    def test_session_for_another_appointment_gets_404(self):
        other = make_appointment(self.maran, self.next_monday, time(11, 0))
        client = self._owner_client([other.pk])
        self.assertEqual(client.get(self.url).status_code, 404)

    def test_unknown_confirmation_id_returns_404_even_for_staff(self):
        staff = Client()
        staff.force_login(get_user_model().objects.get(username='vasool'))
        url = reverse('vasool_app:confirmation', args=['VH-000000-99999'])
        self.assertEqual(staff.get(url).status_code, 404)

    def test_owner_sees_full_confirmation_with_fee(self):
        response = self._owner_client().get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'confirmation.html')
        html = response.content.decode()
        for fragment in (
            self.appointment.confirmation_id, 'Karthik Raman', '32 yrs', 'Male',
            '+91 98765 43210', 'Dr. Maran', 'Cardiology', 'MBBS, MD, DM (Cardiology)',
            '10:00 AM – 10:30 AM', 'Chest discomfort while walking', '₹800',
            'Consultation fee', 'Pay at the reception desk during your visit.',
            'Shown only after booking', 'Pending', 'Booked on',
            'id="printConfirmation"', 'id="copyConfirmationId"',
            f'data-copy="{self.appointment.confirmation_id}"',
            'href="/book/"', 'href="/"', 'href="tel:+919876543210"',
        ):
            self.assertIn(fragment, html, msg=fragment)
        self.assertIn('#i-printer', html)
        self.assertNotIn('ticket__fee--muted', html)
        self.assertNotIn('confirm-hero--cancelled', html)

    def test_staff_can_view_any_confirmation(self):
        staff = Client()
        staff.force_login(get_user_model().objects.get(username='vasool'))
        response = staff.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.appointment.confirmation_id)
        self.assertContains(response, '₹800')

    def test_completed_status_is_reflected(self):
        Appointment.objects.filter(pk=self.appointment.pk).update(status=Appointment.Status.COMPLETED)
        response = self._owner_client().get(self.url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('Visit completed.', html.replace('</em>', '').replace('<em>', ''))
        self.assertIn('Completed', html)
        self.assertIn('₹800', html)
        self.assertNotIn('confirm-hero--cancelled', html)
        self.assertNotIn('ticket__fee--muted', html)

    def test_cancelled_status_is_reflected_and_fee_is_muted(self):
        Appointment.objects.filter(pk=self.appointment.pk).update(status=Appointment.Status.CANCELLED)
        response = self._owner_client().get(self.url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('confirm-hero--cancelled', html)
        self.assertIn('ticket__fee--muted', html)
        self.assertIn('This appointment was', html)
        self.assertIn('No fee is due for a cancelled appointment.', html)
        self.assertIn('Cancelled', html)
        self.assertNotIn('Pay at the reception desk during your visit.', html)
        self.assertIn('Print / save confirmation', html)

    def test_confirmation_robots_noindex(self):
        response = self._owner_client().get(self.url)
        self.assertContains(response, '<meta name="robots" content="noindex, nofollow">')
