"""Tests for the Jazzmin admin configuration, screens and bulk actions."""

from __future__ import annotations

from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import Appointment, Doctor
from ..services import book_appointment, free_slot_times
from .helpers import make_appointment, next_weekday

User = get_user_model()

APPOINTMENT_CHANGELIST = '/admin/vasool_app/appointment/'


class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.get(username='vasool')
        cls.maran = Doctor.objects.get(slug='maran')       # Mon/Wed/Fri 10:00–15:00
        cls.raja = Doctor.objects.get(slug='vasool-raja')  # Mon–Sat 09:00–14:00

    def setUp(self):
        self.next_monday = next_weekday(0)
        self.client = Client()

    def login_admin(self):
        self.client.force_login(self.admin_user)
        return self.client

    def appointment_payload(self, **overrides):
        data = {
            'doctor': str(self.maran.pk),
            'date': self.next_monday.isoformat(),
            'slot_time': '10:00:00',
            'status': Appointment.Status.PENDING,
            'patient_name': 'Admin Booked',
            'patient_age': '45',
            'patient_gender': 'FEMALE',
            'patient_phone': '9876543210',
            'reason': 'Follow-up consultation',
        }
        data.update(overrides)
        return data

    # -- Seeded credentials & static assets ---------------------------------

    def test_seeded_admin_credentials(self):
        self.assertEqual(self.admin_user.username, 'vasool')
        self.assertTrue(self.admin_user.is_superuser)
        self.assertTrue(self.admin_user.is_staff)
        self.assertTrue(self.admin_user.is_active)
        self.assertTrue(self.admin_user.check_password('vasool'))
        self.assertEqual(self.admin_user.email, 'admin@vasoolhospital.in')
        self.assertTrue(self.admin_user.has_perm('vasool_app.add_appointment'))
        self.assertTrue(self.admin_user.has_perm('vasool_app.change_doctor'))

    def test_all_frontend_and_admin_assets_exist(self):
        assets = [
            'css/style.css', 'css/pages.css', 'css/admin.css',
            'js/main.js', 'js/booking.js',
            'images/logo-mark.png', 'images/logo-full.png', 'images/favicon.png',
            'fonts/plus-jakarta-sans-latin.woff2',
        ]
        assets += [f'images/doctors/{name}' for name in (
            'dr-vasool-raja.webp', 'dr-maran.webp', 'dr-rajini.webp',
            'dr-prakash-raj.webp', 'dr-surya.webp', 'dr-vikram.webp',
        )]
        for asset in assets:
            with self.subTest(asset=asset):
                self.assertIsNotNone(finders.find(asset), msg=f'Missing static asset {asset}')

    # -- Admin login --------------------------------------------------------

    def test_admin_login_page_is_branded_and_uses_jazzmin(self):
        response = self.client.get('/admin/login/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('Vasool Hospital — Admin Console', html)
        self.assertIn('/static/images/logo-full.png', html)
        self.assertIn('/static/css/admin.css', html)
        self.assertIn('login-page', html)
        self.assertIn('name="username"', html)
        self.assertIn('name="password"', html)
        self.assertIn('name="csrfmiddlewaretoken"', html)
        self.assertNotIn('fonts.googleapis.com', html)

    def test_admin_login_with_seeded_credentials(self):
        response = self.client.post(
            '/admin/login/',
            {'username': 'vasool', 'password': 'vasool', 'next': '/admin/'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/admin/')
        self.assertEqual(self.client.session['_auth_user_id'], str(self.admin_user.pk))

        page = self.client.get('/admin/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Dashboard')
        self.assertContains(page, 'Vasool Hospital')

    def test_admin_login_rejects_wrong_password(self):
        response = self.client.post('/admin/login/', {'username': 'vasool', 'password': 'wrong'})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertContains(response, 'login-page')

    def test_admin_requires_staff_login(self):
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/admin/login/?next=/admin/')

        visitor = User.objects.create_user(username='visitor-admin-test', password='VisitorPass!234')
        self.client.force_login(visitor)
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/admin/login/?next=/admin/')

    # -- Admin index & branding --------------------------------------------

    def test_admin_index_dashboard_branding_and_shortcuts(self):
        response = self.login_admin().get('/admin/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for fragment in (
            'Vasool Hospital', 'Hospital overview', 'Dashboard', 'dashboard',
            'info-box', '/static/css/admin.css', '/static/images/logo-mark.png',
            'data-jazzmin-brand="#0c6b4f"', 'data-bs-theme="light"',
            'Reception desk', 'Front desk', 'Public booking form', 'Hospital website',
            'Appointments', 'Doctors', 'Specialities', 'Consulting days',
        ):
            self.assertIn(fragment, html, msg=fragment)
        for url in (
            '/admin/vasool_app/appointment/', '/admin/vasool_app/doctor/',
            '/admin/vasool_app/speciality/', '/admin/vasool_app/doctorschedule/',
            '/admin/auth/user/', '/admin/auth/group/', '/reception/', '/book/', '/',
        ):
            self.assertIn(f'"{url}"', html, msg=url)
        self.assertNotIn('fonts.googleapis.com', html)
        self.assertNotIn('jazzy-ui-builder', html)
        self.assertNotIn('jazzy-theme-chooser', html)

    # -- Changelists --------------------------------------------------------

    def test_all_changelists_load(self):
        client = self.login_admin()
        for url in (
            APPOINTMENT_CHANGELIST, '/admin/vasool_app/doctor/', '/admin/vasool_app/speciality/',
            '/admin/vasool_app/doctorschedule/', '/admin/auth/user/', '/admin/auth/group/',
        ):
            with self.subTest(url=url):
                response = client.get(url)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                # Django only renders the results <table id="result_list"> when
                # the changelist has rows; the changelist shell is always there.
                self.assertIn('id="changelist"', html)
                if response.context['cl'].result_count:
                    self.assertIn('id="result_list"', html)
                self.assertIn('css/admin.css', html)
                self.assertIn('Vasool Hospital', html)

    def test_appointment_changelist_shows_all_patient_data_and_status_badges(self):
        pending = make_appointment(
            self.maran, self.next_monday, time(10, 0),
            patient_name='Karthik Raman', patient_phone='9876543210', patient_age=32,
            patient_gender=Appointment.Gender.MALE, reason='Chest discomfort',
        )
        completed = make_appointment(
            self.maran, self.next_monday, time(10, 30),
            patient_name='Priya Sundar', patient_phone='9123456780', patient_age=28,
            patient_gender=Appointment.Gender.FEMALE, reason='Follow-up',
            status=Appointment.Status.COMPLETED,
        )
        client = self.login_admin()
        response = client.get(APPOINTMENT_CHANGELIST)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for fragment in (
            pending.confirmation_id, completed.confirmation_id,
            'Karthik Raman', 'Priya Sundar', '9876543210', '9123456780',
            'Dr. Maran', 'Cardiology', '10:00 AM – 10:30 AM', '10:30 AM – 11:00 AM',
            '₹800', 'vs-status vs-status--pending', 'vs-status vs-status--completed',
            'Chest discomfort', 'Mark selected pending appointments as completed',
            'Cancel selected pending appointments (frees the slot)',
        ):
            self.assertIn(fragment, html, msg=fragment)

        search = client.get(APPOINTMENT_CHANGELIST, {'q': 'Karthik'})
        self.assertEqual(search.status_code, 200)
        self.assertContains(search, 'Karthik Raman')
        self.assertNotContains(search, 'Priya Sundar')

        by_status = client.get(APPOINTMENT_CHANGELIST, {'status__exact': 'COMPLETED'})
        self.assertEqual(by_status.status_code, 200)
        self.assertContains(by_status, 'Priya Sundar')
        self.assertNotContains(by_status, 'Karthik Raman')

        by_mobile = client.get(APPOINTMENT_CHANGELIST, {'q': '9123456780'})
        self.assertContains(by_mobile, 'Priya Sundar')
        self.assertNotContains(by_mobile, 'Karthik Raman')

    def test_doctor_changelist_shows_photo_fee_and_schedule_summary(self):
        client = self.login_admin()
        response = client.get('/admin/vasool_app/doctor/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for fragment in (
            'Dr. Maran', 'Dr. Vasool Raja', '₹800', '₹500', '16+ yrs', '25+ yrs',
            'Mon, Wed, Fri', 'Mon – Sat', '10:00 AM – 3:00 PM', '9:00 AM – 2:00 PM',
            'vs-admin-thumb', 'dr-maran.webp', 'Cardiology', 'General Medicine',
        ):
            self.assertIn(fragment, html, msg=fragment)

        search = client.get('/admin/vasool_app/doctor/', {'q': 'Maran'})
        self.assertContains(search, 'Dr. Maran')
        self.assertNotContains(search, 'Dr. Vasool Raja')

        inactive = client.get('/admin/vasool_app/doctor/', {'is_active__exact': '0'})
        self.assertEqual(inactive.status_code, 200)
        self.assertEqual(inactive.context['cl'].result_count, 0)
        self.assertNotContains(inactive, 'Dr. Maran')
        self.assertNotContains(inactive, 'Dr. Vasool Raja')

    def test_speciality_changelist_counts_doctors(self):
        response = self.login_admin().get('/admin/vasool_app/speciality/')
        self.assertEqual(response.status_code, 200)
        rows = {speciality.slug: speciality for speciality in response.context['cl'].result_list}
        self.assertEqual(
            set(rows),
            {'general-medicine', 'cardiology', 'neurology', 'gastroenterology', 'orthopaedics', 'mental-health'},
        )
        counts = {slug: getattr(speciality, '_doctor_count', None) for slug, speciality in rows.items()}
        self.assertEqual(set(counts.values()), {1})
        self.assertContains(response, 'Cardiology')
        self.assertContains(response, 'Neurology &amp; Spine')

    def test_schedule_changelist_loads(self):
        response = self.login_admin().get('/admin/vasool_app/doctorschedule/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Dr. Maran')
        self.assertContains(response, '10 × 30 min')
        self.assertContains(response, '9:00 AM – 2:00 PM')

    # -- Change / add forms -------------------------------------------------

    def test_appointment_change_page_shows_readonly_fields(self):
        appointment = make_appointment(
            self.maran, self.next_monday, time(10, 0),
            patient_name='Karthik Raman', patient_phone='9876543210', reason='Chest discomfort',
        )
        url = reverse('admin:vasool_app_appointment_change', args=[appointment.pk])
        response = self.login_admin().get(url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for fragment in (
            appointment.confirmation_id, 'Karthik Raman', 'Chest discomfort', 'Patient details',
            'name="patient_name"', 'name="patient_age"', 'name="patient_gender"',
            'name="patient_phone"', 'name="reason"', 'name="doctor"', 'name="date"',
            'name="slot_time"', 'name="status"', 'name="csrfmiddlewaretoken"',
        ):
            self.assertIn(fragment, html, msg=fragment)
        for readonly in ('confirmation_id', 'created_at', 'updated_at'):
            self.assertNotIn(f'name="{readonly}"', html, msg=readonly)

    def test_appointment_add_page_loads(self):
        response = self.login_admin().get('/admin/vasool_app/appointment/add/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="patient_name"')
        self.assertContains(response, 'name="slot_time"')
        self.assertNotContains(response, 'name="confirmation_id"')

    def test_admin_add_appointment_creates_record_and_confirmation_id(self):
        response = self.login_admin().post(APPOINTMENT_CHANGELIST + 'add/', self.appointment_payload())
        self.assertEqual(response.status_code, 302)
        appointment = Appointment.objects.get(patient_name='Admin Booked')
        self.assertEqual(appointment.doctor, self.maran)
        self.assertEqual(appointment.date, self.next_monday)
        self.assertEqual(appointment.slot_time, time(10, 0))
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertEqual(appointment.patient_gender, Appointment.Gender.FEMALE)
        self.assertEqual(appointment.confirmation_id, f'VH-{self.next_monday:%y%m%d}-{appointment.pk:05d}')

    def test_admin_add_rejects_duplicate_slot_and_schedule_rules(self):
        existing = make_appointment(self.maran, self.next_monday, time(10, 0))
        client = self.login_admin()

        duplicate = client.post(APPOINTMENT_CHANGELIST + 'add/', self.appointment_payload())
        self.assertEqual(duplicate.status_code, 200)
        self.assertContains(duplicate, 'already has an active appointment in this slot')
        self.assertEqual(Appointment.objects.count(), 1)

        tuesday = self.next_monday + timedelta(days=1)
        non_consulting = client.post(
            APPOINTMENT_CHANGELIST + 'add/', self.appointment_payload(date=tuesday.isoformat()),
        )
        self.assertEqual(non_consulting.status_code, 200)
        self.assertContains(non_consulting, 'does not consult on Tuesday')
        self.assertEqual(Appointment.objects.count(), 1)

        off_grid = client.post(APPOINTMENT_CHANGELIST + 'add/', self.appointment_payload(slot_time='10:15:00'))
        self.assertEqual(off_grid.status_code, 200)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertContains(off_grid, 'Slots on Monday run every 30 minutes')

        # A different slot on the same day is fine, and cancelling the existing row frees its slot.
        Appointment.objects.filter(pk=existing.pk).update(status=Appointment.Status.CANCELLED)
        freed = client.post(APPOINTMENT_CHANGELIST + 'add/', self.appointment_payload())
        self.assertEqual(freed.status_code, 302)
        self.assertEqual(
            Appointment.objects.filter(doctor=self.maran, date=self.next_monday, slot_time=time(10, 0)).count(), 2,
        )

    def test_doctor_change_page_with_schedule_inline_and_add_page(self):
        client = self.login_admin()
        url = reverse('admin:vasool_app_doctor_change', args=[self.maran.pk])
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for fragment in (
            'Dr. Maran', 'Consulting days (weekly schedule)', 'Consultation fee (private)',
            'The fee is never shown on public pages before an appointment is booked.',
            'vs-admin-preview', 'dr-maran.webp', 'name="schedules-TOTAL_FORMS"',
            'name="schedules-0-weekday"', 'name="schedules-0-start_time"',
            'name="schedules-0-end_time"', '10 × 30 min', 'name="consultation_fee"',
            'name="rating"', 'name="reviews_count"', 'name="is_active"',
        ):
            self.assertIn(fragment, html, msg=fragment)
        self.assertNotIn('name="created_at"', html)
        self.assertNotIn('name="updated_at"', html)
        self.assertEqual(html.count('name="schedules-0-slots_preview"'), 0)

        add_page = client.get('/admin/vasool_app/doctor/add/')
        self.assertEqual(add_page.status_code, 200)
        self.assertContains(add_page, 'name="name"')
        self.assertContains(add_page, 'name="schedules-TOTAL_FORMS"')

    def test_admin_can_add_a_speciality(self):
        response = self.login_admin().post('/admin/vasool_app/speciality/add/', {
            'name': 'Dermatology', 'slug': 'dermatology', 'filter_label': 'Dermatology',
            'icon': 'stethoscope', 'blurb': 'Skin, hair and nail care.', 'order': '7',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Doctor.objects.none().exists() is False)
        from ..models import Speciality

        speciality = Speciality.objects.get(slug='dermatology')
        self.assertEqual(speciality.name, 'Dermatology')
        self.assertEqual(speciality.order, 7)

    # -- Bulk actions -------------------------------------------------------

    def _run_action(self, action, pks):
        return self.login_admin().post(APPOINTMENT_CHANGELIST, {
            'action': action,
            '_selected_action': [str(pk) for pk in pks],
            'select_across': '0',
            'index': '0',
        }, follow=True)

    def test_bulk_complete_only_changes_pending_appointments(self):
        p1 = make_appointment(self.maran, self.next_monday, time(10, 0), patient_name='P1')
        p2 = make_appointment(self.maran, self.next_monday, time(10, 30), patient_name='P2')
        p3 = make_appointment(self.maran, self.next_monday, time(11, 0), patient_name='P3', status=Appointment.Status.COMPLETED)
        response = self._run_action('mark_completed', [p1.pk, p2.pk, p3.pk])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '2 appointment(s) marked as completed. 1 skipped (not pending).')
        for pk in (p1.pk, p2.pk, p3.pk):
            self.assertEqual(Appointment.objects.get(pk=pk).status, Appointment.Status.COMPLETED)
        self.assertNotIn(time(10, 0), free_slot_times(self.maran, self.next_monday))

        no_change = self._run_action('mark_completed', [p1.pk])
        self.assertContains(no_change, 'No appointments were changed — none were pending.')

    def test_bulk_cancel_releases_slots_for_rebooking(self):
        q1 = make_appointment(self.maran, self.next_monday, time(12, 0), patient_name='Q1')
        q2 = make_appointment(self.maran, self.next_monday, time(12, 30), patient_name='Q2')
        q3 = make_appointment(self.maran, self.next_monday, time(13, 0), patient_name='Q3', status=Appointment.Status.COMPLETED)
        response = self._run_action('mark_cancelled', [q1.pk, q2.pk, q3.pk])
        self.assertContains(
            response,
            '2 appointment(s) cancelled — slot(s) released for rebooking. 1 skipped (not pending).',
        )
        self.assertEqual(Appointment.objects.get(pk=q1.pk).status, Appointment.Status.CANCELLED)
        self.assertEqual(Appointment.objects.get(pk=q2.pk).status, Appointment.Status.CANCELLED)
        self.assertEqual(Appointment.objects.get(pk=q3.pk).status, Appointment.Status.COMPLETED)

        self.assertIn(time(12, 0), free_slot_times(self.maran, self.next_monday))
        self.assertNotIn(time(13, 0), free_slot_times(self.maran, self.next_monday))
        rebooked = book_appointment(
            doctor=self.maran, day=self.next_monday, slot=time(12, 0),
            patient_name='Rebooked Patient', patient_age=30, patient_gender='MALE',
            patient_phone='9876500000', reason='Rescheduled visit',
        )
        self.assertEqual(rebooked.status, Appointment.Status.PENDING)

    def test_bulk_action_with_no_selection_redirects_without_changes(self):
        p1 = make_appointment(self.maran, self.next_monday, time(10, 0))
        response = self.login_admin().post(APPOINTMENT_CHANGELIST, {
            'action': 'mark_completed', 'select_across': '0', 'index': '0',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Items must be selected in order to perform actions on them')
        self.assertEqual(Appointment.objects.get(pk=p1.pk).status, Appointment.Status.PENDING)
