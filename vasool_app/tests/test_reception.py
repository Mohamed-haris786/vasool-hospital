"""Tests for the staff-only reception desk, its actions and the staff login page."""

from __future__ import annotations

from datetime import time, timedelta
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import Appointment, Doctor
from ..services import SlotUnavailable, book_appointment, free_slot_times, validate_booking_slot
from .helpers import make_appointment, next_weekday

User = get_user_model()


class ReceptionBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            username='frontdesk', password='DeskPass!234', is_staff=True,
            first_name='Meena', last_name='Desk',
        )
        cls.normal = User.objects.create_user(username='visitor', password='VisitorPass!234')
        cls.maran = Doctor.objects.get(slug='maran')   # Mon/Wed/Fri 10:00–15:00
        cls.raja = Doctor.objects.get(slug='vasool-raja')  # Mon–Sat 09:00–14:00

    def setUp(self):
        self.today = timezone.localdate()
        self.next_monday = next_weekday(0)

    def staff_client(self) -> Client:
        client = Client()
        client.force_login(self.staff)
        return client


class ReceptionDeskTests(ReceptionBase):
    def setUp(self):
        super().setUp()
        self.url = reverse('vasool_app:reception')

    # -- Access control -----------------------------------------------------

    def test_anonymous_is_redirected_to_staff_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/login/?next=/reception/')
        page = self.client.get(response['Location'])
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Sign in to the reception desk')

    def test_non_staff_user_is_redirected_to_staff_login(self):
        appointment = make_appointment(self.maran, self.next_monday, time(10, 0))
        self.client.force_login(self.normal)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('/reception/login/?next='))

        action = self.client.post(
            reverse('vasool_app:reception_action', args=[appointment.pk]),
            {'action': 'complete'},
        )
        self.assertEqual(action.status_code, 302)
        self.assertTrue(action['Location'].startswith('/reception/login/?next='))
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.PENDING)

    def test_staff_can_open_the_desk_with_chrome_and_shortcuts(self):
        response = self.staff_client().get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'reception.html')
        self.assertContains(response, 'Reception desk')
        self.assertContains(response, 'Meena Desk')
        self.assertContains(response, 'desk-user__avatar')
        self.assertContains(response, 'css/pages.css')
        self.assertContains(response, 'href="/admin/"')
        self.assertContains(response, 'href="/book/"')
        self.assertContains(response, 'action="/reception/logout/"')
        self.assertContains(response, 'Sign out')
        self.assertContains(response, 'No appointments booked yet')
        self.assertContains(response, 'Open the booking form')
        self.assertContains(response, 'name="robots" content="noindex, nofollow"')

    # -- Counts, tabs and ordering -----------------------------------------

    def test_counts_tabs_and_empty_filters(self):
        pending_late = make_appointment(self.maran, self.today + timedelta(days=8), time(10, 0))
        pending_next = make_appointment(self.maran, self.today + timedelta(days=2), time(11, 0))
        pending_today = make_appointment(self.maran, self.today, time(10, 30))
        make_appointment(self.maran, self.today, time(12, 0), status=Appointment.Status.COMPLETED)
        make_appointment(self.maran, self.today + timedelta(days=1), time(10, 0), status=Appointment.Status.CANCELLED)
        make_appointment(self.maran, self.today + timedelta(days=3), time(10, 0), status=Appointment.Status.CANCELLED)

        response = self.staff_client().get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['counts'],
            {'total': 6, 'pending': 3, 'completed': 1, 'cancelled': 2, 'today': 2},
        )
        tabs = {tab['key']: tab for tab in response.context['tabs']}
        self.assertEqual(
            {key: tab['count'] for key, tab in tabs.items()},
            {'all': 6, 'pending': 3, 'completed': 1, 'cancelled': 2},
        )
        self.assertTrue(tabs['all']['active'])
        self.assertFalse(tabs['pending']['active'])
        self.assertEqual(tabs['all']['url'], '?')
        self.assertEqual(tabs['pending']['url'], '?status=pending')
        self.assertContains(response, 'Showing 1–6 of 6 appointments')
        self.assertContains(response, pending_today.confirmation_id)
        self.assertNotContains(response, 'No appointments booked yet')

    def test_pending_first_chronologically_then_history_latest_first(self):
        base = self.today
        a = make_appointment(self.maran, base + timedelta(days=7), time(10, 0), patient_name='A')
        b = make_appointment(self.maran, base + timedelta(days=1), time(11, 0), patient_name='B')
        c = make_appointment(self.maran, base + timedelta(days=1), time(10, 30), patient_name='C')
        d = make_appointment(self.maran, base - timedelta(days=2), time(10, 0), patient_name='D', status=Appointment.Status.COMPLETED)
        e = make_appointment(self.maran, base - timedelta(days=1), time(10, 0), patient_name='E', status=Appointment.Status.COMPLETED)
        f = make_appointment(self.maran, base + timedelta(days=5), time(10, 0), patient_name='F', status=Appointment.Status.CANCELLED)
        # A second pending row on the same date/slot ordering separator
        g = make_appointment(self.maran, base + timedelta(days=5), time(10, 30), patient_name='G', status=Appointment.Status.COMPLETED)

        response = self.staff_client().get(self.url)
        ordered = [appointment.pk for appointment in response.context['appointments']]
        # Pending ascending (C, B, A) then history newest-first (G, F, E, D).
        self.assertEqual(ordered, [c.pk, b.pk, a.pk, g.pk, f.pk, e.pk, d.pk])

    def test_status_tabs_filter_rows_but_keep_global_counts(self):
        pending = make_appointment(self.maran, self.next_monday, time(10, 0), patient_name='Pending Person')
        completed = make_appointment(self.maran, self.next_monday, time(10, 30), patient_name='Completed Person', status=Appointment.Status.COMPLETED)
        cancelled = make_appointment(self.maran, self.next_monday, time(11, 0), patient_name='Cancelled Person', status=Appointment.Status.CANCELLED)
        client = self.staff_client()

        for key, expected, active_name in (
            ('pending', [pending], 'Pending Person'),
            ('completed', [completed], 'Completed Person'),
            ('cancelled', [cancelled], 'Cancelled Person'),
        ):
            with self.subTest(status=key):
                response = client.get(self.url, {'status': key})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['status_key'], key)
                self.assertEqual([a.pk for a in response.context['appointments']], [a.pk for a in expected])
                self.assertEqual(response.context['counts']['total'], 3)
                self.assertEqual(response.context['counts']['pending'], 1)
                tabs = {tab['key']: tab for tab in response.context['tabs']}
                self.assertTrue(tabs[key]['active'])
                self.assertFalse(tabs['all']['active'])
                self.assertEqual(tabs['all']['url'], '?')
                self.assertContains(response, active_name)
                self.assertContains(response, f'class="status-pill status-pill--{key}"', html=False)
                self.assertContains(response, 'Showing 1–1 of 1 appointment')

        response = client.get(self.url, {'status': 'pending'})
        self.assertContains(response, 'Pending Person')
        self.assertNotContains(response, 'Completed Person')
        self.assertNotContains(response, 'Cancelled Person')

    def test_unknown_status_falls_back_to_all(self):
        make_appointment(self.maran, self.next_monday, time(10, 0), status=Appointment.Status.COMPLETED)
        make_appointment(self.maran, self.next_monday, time(10, 30), status=Appointment.Status.CANCELLED)
        response = self.staff_client().get(self.url, {'status': 'archived'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['status_key'], 'all')
        self.assertEqual(len(response.context['appointments']), 2)

    def test_search_matches_id_name_doctor_and_phone(self):
        karthik = make_appointment(self.maran, self.next_monday, time(10, 0), patient_name='Karthik Raman', patient_phone='9876543210')
        priya = make_appointment(self.raja, self.next_monday, time(10, 0), patient_name='Priya Sundar', patient_phone='9123456780')
        arjun = make_appointment(self.maran, self.next_monday, time(10, 30), patient_name='Arjun Das', patient_phone='9000012345')
        client = self.staff_client()

        cases = [
            ('karthik', {karthik.pk}),
            ('KAR', {karthik.pk}),  # case-insensitive match on "Karthik"
            ('Arjun', {arjun.pk}),
            ('das', {arjun.pk}),
            ('Maran', {karthik.pk, arjun.pk}),
            ('Dr. Maran', {karthik.pk, arjun.pk}),
            ('9876543210', {karthik.pk}),
            ('98765 43210', {karthik.pk}),
            ('+91 98765 43210', {karthik.pk}),
            (priya.confirmation_id, {priya.pk}),
            (priya.confirmation_id.lower(), {priya.pk}),
            ('3210', {karthik.pk}),
            ('nothing-matches', set()),
        ]
        for query, expected in cases:
            with self.subTest(q=query):
                response = client.get(self.url, {'q': query})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['query'], query)
                self.assertEqual({a.pk for a in response.context['appointments']}, expected)
                if not expected:
                    self.assertContains(response, 'No appointments match these filters')
                    self.assertContains(response, 'Clear filters')
                    self.assertTrue(response.context['has_filters'])

    def test_date_and_combined_filters(self):
        monday = self.next_monday
        tuesday = monday + timedelta(days=1)
        a = make_appointment(self.maran, monday, time(10, 0), patient_name='Karthik Monday')
        b = make_appointment(self.maran, tuesday, time(10, 0), patient_name='Karthik Tuesday')
        c = make_appointment(self.maran, tuesday, time(10, 30), patient_name='Priya Tuesday', status=Appointment.Status.COMPLETED)
        client = self.staff_client()

        response = client.get(self.url, {'date': monday.isoformat()})
        self.assertEqual([a_.pk for a_ in response.context['appointments']], [a.pk])
        self.assertEqual(response.context['selected_date'], monday)
        self.assertEqual(response.context['selected_date_value'], monday.isoformat())
        self.assertContains(response, f'value="{monday.isoformat()}"')
        self.assertTrue(response.context['has_filters'])

        response = client.get(self.url, {'date': 'not-a-date'})
        self.assertIsNone(response.context['selected_date'])
        self.assertEqual(len(response.context['appointments']), 3)

        response = client.get(self.url, {'date': tuesday.isoformat(), 'status': 'pending', 'q': 'Karthik'})
        self.assertEqual([a_.pk for a_ in response.context['appointments']], [b.pk])
        self.assertEqual(response.context['counts']['total'], 3)

        response = client.get(self.url, {'status': 'pending', 'q': 'no-such-person'})
        self.assertContains(response, 'No appointments match these filters')
        self.assertNotContains(response, 'No appointments booked yet')

    def test_tabs_preserve_filters_and_drop_page(self):
        response = self.staff_client().get(self.url, {
            'q': 'Karthik', 'date': self.next_monday.isoformat(), 'status': 'pending', 'page': '1',
        })
        tabs = {tab['key']: tab for tab in response.context['tabs']}
        self.assertTrue(tabs['pending']['active'])

        for key, tab in tabs.items():
            with self.subTest(tab=key):
                self.assertTrue(tab['url'].startswith('?'))
                params = parse_qs(tab['url'][1:])
                self.assertEqual(params.get('q'), ['Karthik'])
                self.assertEqual(params.get('date'), [self.next_monday.isoformat()])
                self.assertNotIn('page', params)
                if key == 'all':
                    self.assertNotIn('status', params)
                else:
                    self.assertEqual(params.get('status'), [key])

    def test_pagination_splits_rows_and_preserves_query_parameters(self):
        base = self.next_monday
        created = []
        for index in range(25):
            created.append(make_appointment(
                self.maran, base + timedelta(days=index), time(10, 0),
                patient_name=f'Paginated Patient {index + 1:02d}',
            ))
        client = self.staff_client()
        # Query params must be part of the URL path: passing a ``data`` dict to
        # Client.get() replaces any query string already present in the path.
        url = self.url + '?status=pending&q=Paginated'

        page1 = client.get(url + '&page=1')
        self.assertEqual(page1.status_code, 200)
        self.assertEqual(page1.context['status_key'], 'pending')
        self.assertEqual(page1.context['query'], 'Paginated')
        self.assertEqual(page1.context['page_obj'].paginator.count, 25)
        self.assertEqual(len(page1.context['appointments']), 20)
        self.assertEqual(page1.context['page_obj'].number, 1)
        self.assertTrue(page1.context['page_obj'].has_next())
        self.assertFalse(page1.context['page_obj'].has_previous())
        self.assertEqual(page1.context['appointments'][0].pk, created[0].pk)
        self.assertContains(page1, 'Showing 1–20 of 25 appointments')
        self.assertContains(page1, 'Page 1 of 2')
        self.assertContains(page1, 'href="?status=pending&amp;q=Paginated&amp;page=2"')
        self.assertNotContains(page1, 'page=0')

        page2 = client.get(url + '&page=2')
        self.assertEqual(page2.status_code, 200)
        self.assertEqual(len(page2.context['appointments']), 5)
        self.assertEqual(page2.context['page_obj'].number, 2)
        self.assertFalse(page2.context['page_obj'].has_next())
        self.assertEqual(page2.context['appointments'][0].pk, created[20].pk)
        self.assertContains(page2, 'Showing 21–25 of 25 appointments')
        self.assertContains(page2, 'Page 2 of 2')
        self.assertContains(page2, 'href="?status=pending&amp;q=Paginated&amp;page=1"')
        self.assertNotContains(page2, 'page=3')

        # Graceful handling of nonsense page numbers: out-of-range jumps to the
        # last page, non-numeric/blank values fall back to the first page.
        self.assertEqual(len(client.get(url + '&page=999').context['appointments']), 5)
        self.assertEqual(client.get(url + '&page=abc').context['page_obj'].number, 1)
        self.assertEqual(client.get(url + '&page=').context['page_obj'].number, 1)
        self.assertEqual(client.get(url + '&page=-3').context['page_obj'].number, 2)

        # No pager is rendered when everything fits on one page.
        small = client.get(self.url, {'q': 'Paginated Patient 01'})
        self.assertNotContains(small, 'class="pager"', html=False)
        self.assertContains(small, 'Showing 1–1 of 1 appointment')

    def test_pending_rows_have_action_forms_and_history_rows_do_not(self):
        pending = make_appointment(self.maran, self.next_monday, time(10, 0))
        completed = make_appointment(self.maran, self.next_monday, time(10, 30), status=Appointment.Status.COMPLETED)
        cancelled = make_appointment(self.maran, self.next_monday, time(11, 0), status=Appointment.Status.CANCELLED)
        response = self.staff_client().get(self.url)
        html = response.content.decode()
        action_url = reverse('vasool_app:reception_action', args=[pending.pk])
        self.assertEqual(html.count(f'action="{action_url}"'), 2)
        self.assertIn('name="action" value="complete"', html)
        self.assertIn('name="action" value="cancel"', html)
        self.assertIn('name="next" value="/reception/"', html)
        for done in (completed, cancelled):
            self.assertNotIn(reverse('vasool_app:reception_action', args=[done.pk]), html)
        self.assertEqual(html.count('No action needed'), 2)
        self.assertIn('desk-row--completed', html)
        self.assertIn('desk-row--cancelled', html)
        self.assertIn('₹800', html)
        self.assertIn('Dr. Maran', html)

    def test_csrf_token_present_in_action_and_filter_forms(self):
        make_appointment(self.maran, self.next_monday, time(10, 0))
        response = self.staff_client().get(self.url)
        html = response.content.decode()
        self.assertGreaterEqual(html.count('csrfmiddlewaretoken'), 3)  # logout + 2 action forms
        self.assertContains(response, 'method="get"')
        self.assertContains(response, 'name="q"')


class ReceptionActionTests(ReceptionBase):
    def setUp(self):
        super().setUp()
        self.appointment = make_appointment(
            self.maran, self.next_monday, time(10, 0),
            patient_name='Karthik Raman', patient_phone='9876543210',
        )
        self.url = reverse('vasool_app:reception_action', args=[self.appointment.pk])
        self.client.force_login(self.staff)

    def _post(self, action, **extra):
        data = {'action': action}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_complete_marks_completed_and_keeps_slot_occupied(self):
        response = self._post('complete', next='/reception/?status=pending&page=1')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/?status=pending&page=1')
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.COMPLETED)
        self.assertEqual(Appointment.objects.count(), 1)

        self.assertNotIn(time(10, 0), free_slot_times(self.maran, self.next_monday))
        with self.assertRaises(SlotUnavailable):
            validate_booking_slot(self.maran, self.next_monday, time(10, 0))
        with self.assertRaises(SlotUnavailable):
            book_appointment(
                doctor=self.maran, day=self.next_monday, slot=time(10, 0),
                patient_name='Another Patient', patient_age=40, patient_gender='FEMALE',
                patient_phone='9123456780', reason='Second opinion',
            )

        page = self.client.get('/reception/?status=completed')
        self.assertContains(page, f'Appointment {self.appointment.confirmation_id} marked as completed.')
        self.assertContains(page, 'Completed')
        self.assertContains(page, 'flash--success')

    def test_cancel_marks_cancelled_and_frees_slot_for_rebooking(self):
        response = self._post('cancel', next='/reception/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/')
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.CANCELLED)

        self.assertIn(time(10, 0), free_slot_times(self.maran, self.next_monday))
        validate_booking_slot(self.maran, self.next_monday, time(10, 0))
        rebooked = book_appointment(
            doctor=self.maran, day=self.next_monday, slot=time(10, 0),
            patient_name='Another Patient', patient_age=40, patient_gender='FEMALE',
            patient_phone='9123456780', reason='Second opinion',
        )
        self.assertEqual(rebooked.status, Appointment.Status.PENDING)
        self.assertNotEqual(rebooked.confirmation_id, self.appointment.confirmation_id)
        self.assertEqual(
            Appointment.objects.filter(doctor=self.maran, date=self.next_monday, slot_time=time(10, 0)).count(), 2,
        )

        page = self.client.get('/reception/')
        self.assertContains(
            page,
            f'Appointment {self.appointment.confirmation_id} cancelled. The slot is now open for rebooking.',
        )
        self.assertNotIn(time(10, 0), free_slot_times(self.maran, self.next_monday))

        # Cancelling the new pending booking releases the slot once again.
        second_url = reverse('vasool_app:reception_action', args=[rebooked.pk])
        response = self.client.post(second_url, {'action': 'cancel', 'next': '/reception/'})
        self.assertEqual(response.status_code, 302)
        rebooked.refresh_from_db()
        self.assertEqual(rebooked.status, Appointment.Status.CANCELLED)
        self.assertIn(time(10, 0), free_slot_times(self.maran, self.next_monday))

    def test_actions_on_non_pending_appointments_are_no_ops(self):
        Appointment.objects.filter(pk=self.appointment.pk).update(status=Appointment.Status.COMPLETED)
        self.appointment.refresh_from_db()
        response = self._post('cancel', next='/reception/')
        self.assertEqual(response.status_code, 302)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.COMPLETED)
        page = self.client.get('/reception/')
        self.assertContains(
            page,
            f'Appointment {self.appointment.confirmation_id} is already completed — no change was made.',
        )
        self.assertContains(page, 'flash--error')

        Appointment.objects.filter(pk=self.appointment.pk).update(status=Appointment.Status.CANCELLED)
        page = self.client.post(self.url, {'action': 'complete'}, follow=True)
        self.assertEqual(page.status_code, 200)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.CANCELLED)
        self.assertContains(
            page,
            f'Appointment {self.appointment.confirmation_id} is already cancelled — no change was made.',
        )

    def test_unknown_action_does_nothing(self):
        response = self._post('delete', next='/reception/?status=pending')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/?status=pending')
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.PENDING)
        page = self.client.get('/reception/')
        self.assertContains(page, 'Unknown action requested.')

    def test_next_redirect_must_be_a_safe_local_url(self):
        unsafe_targets = [
            'https://evil.example.com/steal',
            'http://evil.example.com/',
            '//evil.example.com/steal',
            'javascript:alert(1)',
            'http://testserver.evil.example.com/reception/',
        ]
        for target in unsafe_targets:
            with self.subTest(target=target):
                appointment = make_appointment(self.maran, self.next_monday + timedelta(days=7), time(11, 0))
                response = self.client.post(
                    reverse('vasool_app:reception_action', args=[appointment.pk]),
                    {'action': 'complete', 'next': target},
                )
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response['Location'], '/reception/')
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.COMPLETED)
                appointment.delete()

        # A safe absolute URL on the same host is allowed, and a missing next falls back too.
        other = make_appointment(self.maran, self.next_monday, time(12, 0))
        response = self.client.post(
            reverse('vasool_app:reception_action', args=[other.pk]),
            {'action': 'complete', 'next': 'http://testserver/reception/?status=completed'},
        )
        self.assertEqual(response['Location'], 'http://testserver/reception/?status=completed')

        third = make_appointment(self.maran, self.next_monday, time(12, 30))
        response = self.client.post(
            reverse('vasool_app:reception_action', args=[third.pk]), {'action': 'complete'},
        )
        self.assertEqual(response['Location'], '/reception/')

    def test_only_post_is_allowed(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.PENDING)

    def test_unknown_appointment_returns_404(self):
        url = reverse('vasool_app:reception_action', args=[999999])
        response = self.client.post(url, {'action': 'complete'})
        self.assertEqual(response.status_code, 404)

    def test_anonymous_and_non_staff_cannot_act(self):
        anonymous = Client()
        response = anonymous.post(self.url, {'action': 'cancel'})
        self.assertEqual(response.status_code, 302)

        visitor = Client()
        visitor.force_login(self.normal)
        response = visitor.post(self.url, {'action': 'cancel'})
        self.assertEqual(response.status_code, 302)

        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.PENDING)

    def test_csrf_token_is_required_for_staff(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.staff)
        response = client.post(self.url, {'action': 'complete'})
        self.assertEqual(response.status_code, 403)
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, Appointment.Status.PENDING)

    def test_invalid_action_type_is_rejected_with_http_405_on_put(self):
        response = self.client.put(self.url, {'action': 'complete'})
        self.assertEqual(response.status_code, 405)


class StaffAuthTests(ReceptionBase):
    def setUp(self):
        super().setUp()
        self.login_url = reverse('vasool_app:reception_login')
        self.reception_url = reverse('vasool_app:reception')
        self.logout_url = reverse('vasool_app:reception_logout')

    def test_login_page_renders_form_and_demo_credentials(self):
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'reception_login.html')
        for fragment in (
            'Sign in to the reception desk', 'name="username"', 'name="password"',
            'csrfmiddlewaretoken', 'action="/reception/login/"',
            '<code>vasool</code>', 'Assessment demo login', 'Back to hospital website',
            'css/pages.css', 'auth-page',
        ):
            self.assertContains(response, fragment)
        self.assertNotContains(response, 'name="next"')
        self.assertNotContains(response, 'name="next" value="/reception/"')

    def test_login_page_embeds_next_only_when_present(self):
        response = self.client.get(self.login_url, {'next': '/reception/?status=pending'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="next" value="/reception/?status=pending"')

    def test_staff_login_redirects_to_next(self):
        response = self.client.post(self.login_url, {
            'username': 'frontdesk', 'password': 'DeskPass!234', 'next': '/reception/?status=pending',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/?status=pending')
        self.assertIn('_auth_user_id', self.client.session)
        page = self.client.get(response['Location'])
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Meena Desk')

    def test_staff_login_default_redirect(self):
        response = self.client.post(self.login_url, {'username': 'frontdesk', 'password': 'DeskPass!234'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.reception_url)

    def test_staff_login_ignores_unsafe_next(self):
        response = self.client.post(self.login_url, {
            'username': 'frontdesk', 'password': 'DeskPass!234', 'next': 'https://evil.example.com/',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.reception_url)

    def test_non_staff_credentials_are_rejected(self):
        response = self.client.post(self.login_url, {'username': 'visitor', 'password': 'VisitorPass!234'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This login is for hospital staff only.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_invalid_credentials_are_rejected(self):
        for username, password in (('frontdesk', 'wrong-password'), ('nobody', 'DeskPass!234'), ('wronguser', 'DeskPass!234')):
            with self.subTest(username=username, password=password):
                response = self.client.post(self.login_url, {'username': username, 'password': password})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Incorrect username or password. Please try again.')
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_blank_password_shows_required_field_error(self):
        response = self.client.post(self.login_url, {'username': 'frontdesk', 'password': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This field is required.')
        self.assertNotContains(response, 'Incorrect username or password.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_inactive_or_non_staff_users_cannot_sign_in(self):
        User.objects.create_user(username='former', password='FormerPass!234', is_staff=True, is_active=False)
        response = self.client.post(self.login_url, {'username': 'former', 'password': 'FormerPass!234'})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertContains(response, 'form-alert')

    def test_authenticated_staff_is_redirected_away_from_login(self):
        self.client.force_login(self.staff)
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.reception_url)

        response = self.client.get(self.login_url, {'next': '/reception/?status=completed'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/?status=completed')

    def test_authenticated_non_staff_is_not_redirected_to_reception(self):
        self.client.force_login(self.normal)
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'reception_login.html')

    def test_logout_requires_post_and_redirects_home(self):
        self.client.force_login(self.staff)
        response = self.client.get(self.logout_url)
        self.assertEqual(response.status_code, 405)
        self.assertIn('_auth_user_id', self.client.session)

        response = self.client.post(self.logout_url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/')
        self.assertNotIn('_auth_user_id', self.client.session)

        response = self.client.get(self.reception_url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('/reception/login/?next='))

    def test_seeded_assessment_account_can_sign_in(self):
        response = self.client.post(self.login_url, {'username': 'vasool', 'password': 'vasool'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.reception_url)
        page = self.client.get(response['Location'])
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Vasool Admin')

    def test_full_login_flow_from_protected_page_returns_to_it(self):
        response = self.client.get(self.reception_url + '?status=pending')
        self.assertEqual(response.status_code, 302)
        location = response['Location']
        parsed = urlparse(location)
        self.assertEqual(parsed.path, '/reception/login/')
        next_value = parse_qs(parsed.query)['next'][0]
        self.assertEqual(next_value, '/reception/?status=pending')

        login_page = self.client.get(location)
        self.assertContains(login_page, 'name="next" value="/reception/?status=pending"')

        response = self.client.post(parsed.path, {
            'username': 'frontdesk', 'password': 'DeskPass!234', 'next': next_value,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/reception/?status=pending')
        page = self.client.get(response['Location'])
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['status_key'], 'pending')
