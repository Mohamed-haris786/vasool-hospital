from __future__ import annotations

import re
from datetime import timedelta

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import MAX_ADVANCE_BOOKING_DAYS, WEEKDAY_NAMES, Appointment, Doctor
from .services import schedule_for
from .utils import normalize_indian_mobile

NAME_PATTERN = re.compile(r"^[A-Za-z\u0B80-\u0BFF][A-Za-z\u0B80-\u0BFF .'\-]*$")


class AppointmentBookingForm(forms.Form):
    """Public appointment booking form (validated again on the server)."""

    doctor = forms.ModelChoiceField(
        queryset=Doctor.objects.filter(is_active=True).select_related('speciality').order_by('speciality__order', 'id'),
        empty_label=None,
        error_messages={
            'required': 'Please choose a doctor.',
            'invalid_choice': 'Please choose a doctor from the list.',
        },
    )
    date = forms.DateField(
        input_formats=['%Y-%m-%d'],
        widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        error_messages={
            'required': 'Please choose a preferred date.',
            'invalid': 'Enter a valid date (YYYY-MM-DD).',
        },
    )
    slot_time = forms.TimeField(
        input_formats=['%H:%M', '%H:%M:%S'],
        error_messages={
            'required': 'Please choose a time slot.',
            'invalid': 'Please choose a valid time slot.',
        },
    )
    patient_name = forms.CharField(
        max_length=120,
        strip=True,
        widget=forms.TextInput(attrs={'autocomplete': 'name', 'placeholder': 'e.g. Karthik Raman'}),
        error_messages={
            'required': 'Please enter the patient’s name.',
            'max_length': 'Name can be at most 120 characters.',
        },
    )
    patient_age = forms.IntegerField(
        min_value=0,
        max_value=120,
        widget=forms.NumberInput(attrs={'min': 0, 'max': 120, 'inputmode': 'numeric', 'placeholder': 'e.g. 32'}),
        error_messages={
            'required': 'Please enter the patient’s age.',
            'invalid': 'Age must be a whole number.',
            'min_value': 'Age cannot be negative.',
            'max_value': 'Age must be 120 or below.',
        },
    )
    patient_gender = forms.ChoiceField(
        choices=Appointment.Gender.choices,
        widget=forms.RadioSelect,
        error_messages={
            'required': 'Please select a gender.',
            'invalid_choice': 'Please select a valid gender.',
        },
    )
    patient_phone = forms.CharField(
        max_length=20,
        strip=True,
        widget=forms.TextInput(
            attrs={
                'type': 'tel',
                'autocomplete': 'tel',
                'inputmode': 'tel',
                'placeholder': '98765 43210',
                'maxlength': 16,
            }
        ),
        error_messages={'required': 'Please enter a mobile number.'},
    )
    reason = forms.CharField(
        max_length=500,
        strip=True,
        widget=forms.Textarea(
            attrs={
                'rows': 3,
                'placeholder': 'Briefly describe the symptoms or reason for the visit',
                'maxlength': 500,
            }
        ),
        error_messages={
            'required': 'Please tell us the reason for the visit.',
            'max_length': 'Please keep the reason under 500 characters.',
        },
    )

    # -- Field-level cleaning ------------------------------------------------

    def clean_patient_name(self) -> str:
        name = ' '.join(self.cleaned_data['patient_name'].split())
        if len(name) < 2:
            raise forms.ValidationError('Please enter the patient’s full name.')
        if not NAME_PATTERN.fullmatch(name):
            raise forms.ValidationError('Name may contain letters, spaces, dots, apostrophes and hyphens only.')
        return name

    def clean_patient_phone(self) -> str:
        phone = normalize_indian_mobile(self.cleaned_data['patient_phone'])
        if not phone:
            raise forms.ValidationError('Enter a valid 10-digit Indian mobile number (e.g. 98765 43210).')
        return phone

    def clean_reason(self) -> str:
        reason = self.cleaned_data['reason'].strip()
        if len(reason) < 3:
            raise forms.ValidationError('Please describe the reason for the visit in a little more detail.')
        return reason

    # -- Cross-field validation ----------------------------------------------

    def clean(self):
        cleaned = super().clean()
        doctor = cleaned.get('doctor')
        day = cleaned.get('date')
        slot = cleaned.get('slot_time')
        if not doctor or not day:
            return cleaned

        today = timezone.localdate()
        if day < today:
            self.add_error('date', 'Please choose today or a future date.')
            return cleaned
        if (day - today).days > MAX_ADVANCE_BOOKING_DAYS:
            self.add_error('date', f'Appointments can be booked up to {MAX_ADVANCE_BOOKING_DAYS} days in advance.')
            return cleaned

        schedule = schedule_for(doctor, day)
        if schedule is None:
            self.add_error(
                'date',
                f'{doctor.name} does not consult on {WEEKDAY_NAMES[day.weekday()]}. '
                f'Available days: {doctor.days_label}.',
            )
            return cleaned

        if slot is None:
            return cleaned
        if slot not in schedule.slot_times():
            self.add_error('slot_time', 'Please choose one of the available time slots.')
            return cleaned
        if day == today and slot <= timezone.localtime().time():
            self.add_error('slot_time', 'That time slot has already passed. Please choose a later slot.')
            return cleaned

        already_booked = (
            Appointment.objects.filter(doctor=doctor, date=day, slot_time=slot)
            .exclude(status=Appointment.Status.CANCELLED)
            .exists()
        )
        if already_booked:
            self.add_error('slot_time', 'Sorry, this slot is already booked. Please choose another available slot.')
        return cleaned


class StaffAuthenticationForm(AuthenticationForm):
    """Login form for the reception desk — staff accounts only."""

    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'Incorrect username or password. Please try again.',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update(
            {'placeholder': 'Username', 'autocomplete': 'username', 'autocapitalize': 'none'}
        )
        self.fields['password'].widget.attrs.update({'placeholder': 'Password', 'autocomplete': 'current-password'})

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise ValidationError('This login is for hospital staff only.', code='not_staff')
