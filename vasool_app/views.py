from __future__ import annotations

import re
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.views import LoginView, LogoutView
from django.core.paginator import Paginator
from django.db.models import Case, Count, DateField, F, Q, TimeField, Value, When
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import AppointmentBookingForm, StaffAuthenticationForm
from .models import (
    MAX_ADVANCE_BOOKING_DAYS,
    Appointment,
    Doctor,
    Speciality,
)
from .services import (
    SlotUnavailable,
    book_appointment,
    format_next_slot,
    next_available_slots,
    slot_groups_for,
)
from .utils import normalize_slot_value, parse_iso_date

FEATURED_DOCTOR_SLUG = 'maran'

# Patient stories are static marketing copy (not collected from users), so they
# stay here rather than in the database.
STORIES = [
    {
        'quote': 'Booked a cardiology slot at 9 AM and was with the doctor by 11. '
                 'Everything was clear, calm and right on time.',
        'name': 'Karthik R.',
        'meta': 'Cardiology · T. Nagar',
        'initials': 'KR',
        'featured': False,
    },
    {
        'quote': "My mother's knee replacement went so smoothly. The nurses treated "
                 'her like family and explained every step to us.',
        'name': 'Priya S.',
        'meta': 'Orthopaedics · Adyar',
        'initials': 'PS',
        'featured': True,
    },
    {
        'quote': 'Finally, a hospital website my parents can actually use. Booked in '
                 'a minute and the reports arrived the same evening.',
        'name': 'Mohammed A.',
        'meta': 'General Medicine · Velachery',
        'initials': 'MA',
        'featured': False,
    },
]


# ---------------------------------------------------------------------------
# Home page
# ---------------------------------------------------------------------------

def home(request):
    doctors = list(
        Doctor.objects.filter(is_active=True)
        .select_related('speciality')
        .prefetch_related('schedules')
        .order_by('speciality__order', 'id')
    )
    specialities = list(Speciality.objects.all())

    today = timezone.localdate()
    next_slots = next_available_slots(doctors)
    for doctor in doctors:
        found = next_slots.get(doctor.id)
        doctor._next_available = format_next_slot(found[0], found[1], today=today) if found else 'Call for slots'

    specialties = []
    for speciality in specialities:
        docs = [doctor for doctor in doctors if doctor.speciality_id == speciality.id]
        specialties.append({
            'slug': speciality.slug,
            'name': speciality.name,
            'filter_label': speciality.filter_label,
            'icon': speciality.icon,
            'blurb': speciality.blurb,
            'doctor_count': len(docs),
            'lead_doctor': docs[0] if docs else None,
        })

    featured_doctor = next((doctor for doctor in doctors if doctor.slug == FEATURED_DOCTOR_SLUG), None)
    if featured_doctor is None and doctors:
        featured_doctor = doctors[0]

    return render(request, 'home.html', {
        'specialties': specialties,
        'doctors': doctors,
        'stories': STORIES,
        'featured_doctor': featured_doctor,
        'today_iso': today.isoformat(),
        'max_date_iso': (today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)).isoformat(),
    })


# ---------------------------------------------------------------------------
# Booking flow
# ---------------------------------------------------------------------------

def _active_doctors():
    return list(
        Doctor.objects.filter(is_active=True)
        .select_related('speciality')
        .prefetch_related('schedules')
        .order_by('speciality__order', 'id')
    )


def _iso_date_input(raw) -> str:
    """Keep a YYYY-MM-DD value from the POST data so the date input stays filled."""
    raw = raw or ''
    return raw if re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw) else ''


def book(request):
    today = timezone.localdate()
    max_day = today + timedelta(days=MAX_ADVANCE_BOOKING_DAYS)
    doctors = _active_doctors()
    specialities = list(Speciality.objects.all())

    selected_doctor = None
    selected_day = None
    selected_speciality = ''
    selected_date_value = ''
    selected_slot = ''

    if request.method == 'POST':
        form = AppointmentBookingForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                appointment = book_appointment(
                    doctor=data['doctor'],
                    day=data['date'],
                    slot=data['slot_time'],
                    patient_name=data['patient_name'],
                    patient_age=data['patient_age'],
                    patient_gender=data['patient_gender'],
                    patient_phone=data['patient_phone'],
                    reason=data['reason'],
                )
            except SlotUnavailable as exc:
                # Most likely another visitor booked the slot between validation and save.
                form.add_error('slot_time', str(exc))
            else:
                my_bookings = [pk for pk in request.session.get('my_bookings', []) if pk != appointment.pk]
                my_bookings.append(appointment.pk)
                request.session['my_bookings'] = my_bookings[-20:]
                messages.success(
                    request,
                    f'Appointment confirmed — your confirmation ID is {appointment.confirmation_id}.',
                )
                return redirect('vasool_app:confirmation', confirmation_id=appointment.confirmation_id)

        doctor_raw = form.data.get('doctor', '')
        selected_doctor = next((doc for doc in doctors if str(doc.pk) == str(doctor_raw)), None)
        selected_day = parse_iso_date(form.data.get('date', ''))
        selected_date_value = _iso_date_input(form.data.get('date', ''))
        selected_slot = normalize_slot_value(form.data.get('slot_time', ''))
        if selected_doctor:
            selected_speciality = selected_doctor.speciality.slug
    else:
        doctor_param = (request.GET.get('doctor') or '').strip()
        if doctor_param and doctor_param != 'all':
            selected_doctor = next(
                (
                    doc for doc in doctors
                    if doc.slug == doctor_param or str(doc.pk) == doctor_param
                ),
                None,
            )
        parsed_day = parse_iso_date(request.GET.get('date'))
        if parsed_day and today <= parsed_day <= max_day:
            selected_day = parsed_day
        initial = {}
        if selected_doctor:
            initial['doctor'] = selected_doctor.pk
        if selected_day:
            initial['date'] = selected_day
        form = AppointmentBookingForm(initial=initial)
        selected_date_value = selected_day.isoformat() if selected_day else ''

        specialty_param = (request.GET.get('speciality') or '').strip()
        if selected_doctor:
            selected_speciality = selected_doctor.speciality.slug
        elif any(item.slug == specialty_param for item in specialities):
            selected_speciality = specialty_param

    if selected_doctor and selected_day:
        payload = slot_groups_for(selected_doctor, selected_day)
        slot_groups = payload['groups']
        slot_message = payload['message'] if not slot_groups else ''
    elif selected_doctor:
        slot_groups, slot_message = [], 'Pick a preferred date to see available time slots.'
    else:
        slot_groups, slot_message = [], 'Choose a doctor to see available time slots.'

    return render(request, 'booking.html', {
        'form': form,
        'doctors': doctors,
        'specialities': specialities,
        'selected_doctor': selected_doctor,
        'selected_day': selected_day,
        'selected_date_value': selected_date_value,
        'selected_slot': selected_slot,
        'selected_speciality': selected_speciality,
        'slot_groups': slot_groups,
        'slot_message': slot_message,
        'gender_choices': Appointment.Gender.choices,
        'today_iso': today.isoformat(),
        'max_date_iso': max_day.isoformat(),
    })


def slots_api(request):
    """JSON availability endpoint used by the booking page."""
    doctor_raw = (request.GET.get('doctor') or '').strip()
    day = parse_iso_date(request.GET.get('date'))
    doctor = None
    if doctor_raw.isdigit():
        doctor = (
            Doctor.objects.filter(pk=int(doctor_raw), is_active=True)
            .prefetch_related('schedules')
            .first()
        )

    if doctor is None:
        payload = {
            'working': False,
            'groups': [],
            'message': 'Please choose a doctor to see available time slots.',
        }
        response = JsonResponse(payload, status=400)
    elif day is None:
        payload = {
            'working': False,
            'groups': [],
            'message': 'Please pick a valid date to see available time slots.',
        }
        response = JsonResponse(payload, status=400)
    else:
        payload = slot_groups_for(doctor, day)
        response = JsonResponse({'doctor': doctor.pk, 'date': day.isoformat(), **payload})
    response['Cache-Control'] = 'no-store'
    return response


def confirmation(request, confirmation_id):
    appointment = get_object_or_404(
        Appointment.objects.select_related('doctor', 'doctor__speciality'),
        confirmation_id=confirmation_id,
    )
    owned_by_session = appointment.pk in request.session.get('my_bookings', [])
    is_staff = request.user.is_authenticated and request.user.is_staff
    if not (owned_by_session or is_staff):
        raise Http404('Appointment not found')
    return render(request, 'confirmation.html', {'appointment': appointment})


# ---------------------------------------------------------------------------
# Reception desk (staff only)
# ---------------------------------------------------------------------------

def _is_staff(user) -> bool:
    return user.is_authenticated and user.is_active and user.is_staff


staff_required = user_passes_test(_is_staff, login_url='vasool_app:reception_login')

RECEPTION_STATUS_TABS = (
    ('all', 'All'),
    ('pending', 'Pending'),
    ('completed', 'Completed'),
    ('cancelled', 'Cancelled'),
)


@staff_required
def reception(request):
    today = timezone.localdate()
    status_key = (request.GET.get('status') or 'all').lower()
    if status_key not in {'all', 'pending', 'completed', 'cancelled'}:
        status_key = 'all'
    selected_date = parse_iso_date(request.GET.get('date'))
    query = (request.GET.get('q') or '').strip()

    counts = Appointment.objects.aggregate(
        total=Count('id'),
        pending=Count('id', filter=Q(status=Appointment.Status.PENDING)),
        completed=Count('id', filter=Q(status=Appointment.Status.COMPLETED)),
        cancelled=Count('id', filter=Q(status=Appointment.Status.CANCELLED)),
        today=Count('id', filter=Q(date=today)),
    )

    qs = Appointment.objects.select_related('doctor', 'doctor__speciality')
    if status_key != 'all':
        qs = qs.filter(status=status_key.upper())
    if selected_date:
        qs = qs.filter(date=selected_date)
    if query:
        condition = (
            Q(confirmation_id__icontains=query)
            | Q(patient_name__icontains=query)
            | Q(doctor__name__icontains=query)
        )
        digits = re.sub(r'\D', '', query)
        if digits:
            # Match the digits as typed, and also the last 10 digits so a number
            # pasted with +91 / 0 prefix still finds the patient.
            phone_condition = Q(patient_phone__icontains=digits)
            if len(digits) > 10:
                phone_condition |= Q(patient_phone__icontains=digits[-10:])
            condition |= phone_condition
        qs = qs.filter(condition)

    # Pending visits first (chronological, next up at the top), then history (latest first).
    qs = qs.annotate(
        pending_rank=Case(
            When(status=Appointment.Status.PENDING, then=Value(0)),
            default=Value(1),
        ),
        pending_date=Case(
            When(status=Appointment.Status.PENDING, then=F('date')),
            default=Value(None),
            output_field=DateField(),
        ),
        pending_slot=Case(
            When(status=Appointment.Status.PENDING, then=F('slot_time')),
            default=Value(None),
            output_field=TimeField(),
        ),
        history_date=Case(
            When(status=Appointment.Status.PENDING, then=Value(None)),
            default=F('date'),
            output_field=DateField(),
        ),
        history_slot=Case(
            When(status=Appointment.Status.PENDING, then=Value(None)),
            default=F('slot_time'),
            output_field=TimeField(),
        ),
    ).order_by(
        'pending_rank', 'pending_date', 'pending_slot',
        '-history_date', '-history_slot', '-pk',
    )

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    tab_counts = {
        'all': counts['total'],
        'pending': counts['pending'],
        'completed': counts['completed'],
        'cancelled': counts['cancelled'],
    }
    base_params = request.GET.copy()
    base_params.pop('status', None)
    base_params.pop('page', None)
    tabs = []
    for key, label in RECEPTION_STATUS_TABS:
        params = base_params.copy()
        if key != 'all':
            params['status'] = key
        encoded = params.urlencode()
        tabs.append({
            'key': key,
            'label': label,
            'count': tab_counts[key],
            'active': key == status_key,
            'url': f'?{encoded}' if encoded else '?',
        })

    return render(request, 'reception.html', {
        'page_obj': page_obj,
        'appointments': page_obj.object_list,
        'counts': counts,
        'tabs': tabs,
        'status_key': status_key,
        'selected_date': selected_date,
        'selected_date_value': selected_date.isoformat() if selected_date else '',
        'query': query,
        'today': today,
        'has_filters': bool(status_key != 'all' or selected_date or query),
    })


@staff_required
@require_POST
def reception_action(request, pk):
    action = request.POST.get('action')
    next_url = request.POST.get('next') or ''
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = reverse('vasool_app:reception')

    appointment = get_object_or_404(Appointment, pk=pk)

    if action == 'complete':
        new_status = Appointment.Status.COMPLETED
    elif action == 'cancel':
        new_status = Appointment.Status.CANCELLED
    else:
        messages.error(request, 'Unknown action requested.')
        return redirect(next_url)

    # Conditional UPDATE: two receptionists acting at once cannot both win.
    updated = Appointment.objects.filter(
        pk=appointment.pk,
        status=Appointment.Status.PENDING,
    ).update(status=new_status, updated_at=timezone.now())

    if not updated:
        appointment.refresh_from_db()
        messages.error(
            request,
            f'Appointment {appointment.confirmation_id} is already '
            f'{appointment.get_status_display().lower()} — no change was made.',
        )
    elif new_status == Appointment.Status.CANCELLED:
        messages.success(
            request,
            f'Appointment {appointment.confirmation_id} cancelled. The slot is now open for rebooking.',
        )
    else:
        messages.success(request, f'Appointment {appointment.confirmation_id} marked as completed.')
    return redirect(next_url)


class StaffLoginView(LoginView):
    template_name = 'reception_login.html'
    authentication_form = StaffAuthenticationForm

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_staff:
            return redirect(self.get_success_url())
        return super().dispatch(request, *args, **kwargs)


reception_login = StaffLoginView.as_view()
reception_logout = LogoutView.as_view()
