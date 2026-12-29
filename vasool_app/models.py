from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.templatetags.static import static

from .utils import (
    WEEKDAY_NAMES,
    WEEKDAY_SHORT,
    format_inr,
    format_phone,
    format_time,
    format_time_24,
)

# Every appointment slot is 30 minutes long and bookings open up to 60 days ahead.
SLOT_MINUTES = 30
MAX_ADVANCE_BOOKING_DAYS = 60

WEEKDAY_CHOICES = [(number, WEEKDAY_NAMES[number]) for number in range(7)]

SPECIALITY_ICON_CHOICES = [
    ('stethoscope', 'Stethoscope — General Medicine'),
    ('heart', 'Heart — Cardiology'),
    ('brain', 'Brain — Neurology'),
    ('digestive', 'Digestive — Gastroenterology'),
    ('bone', 'Bone — Orthopaedics'),
    ('flower', 'Flower — Mental Health'),
]


def format_slot_range(start: time, minutes: int = SLOT_MINUTES) -> str:
    """Return '10:00 AM – 10:30 AM' for a slot starting at ``start``."""
    anchor = date(2000, 1, 1)
    end = (datetime.combine(anchor, start) + timedelta(minutes=minutes)).time()
    return f'{format_time(start)} – {format_time(end)}'


class Speciality(models.Model):
    """A clinical department shown on the website (e.g. Cardiology)."""

    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True, help_text='Used in URLs and filter buttons, e.g. cardiology.')
    filter_label = models.CharField(
        max_length=40,
        help_text='Short label shown on the doctor filter chips (e.g. "Neurology").',
    )
    icon = models.CharField(
        max_length=30,
        choices=SPECIALITY_ICON_CHOICES,
        default='stethoscope',
        help_text='Icon shown on the speciality card.',
    )
    blurb = models.CharField(max_length=200, help_text='One-line description shown on the speciality card.')
    order = models.PositiveSmallIntegerField(default=0, help_text='Lower numbers are shown first.')

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'speciality'
        verbose_name_plural = 'specialities'

    def __str__(self) -> str:
        return self.name


class Doctor(models.Model):
    """A doctor who can be booked through the website."""

    speciality = models.ForeignKey(
        Speciality,
        on_delete=models.PROTECT,
        related_name='doctors',
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=80, unique=True, help_text='Used in URLs, e.g. maran.')
    role = models.CharField(max_length=160, help_text='Designation shown under the doctor’s name.')
    qualifications = models.CharField(max_length=160, help_text='e.g. MBBS, MD (General Medicine).')
    experience_years = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(70)],
        help_text='Completed years of experience (shown as "25+ yrs").',
    )
    rating = models.DecimalField(
        max_digits=2,
        decimal_places=1,
        default=Decimal('4.8'),
        validators=[MinValueValidator(Decimal('0.0')), MaxValueValidator(Decimal('5.0'))],
        help_text='Patient rating out of 5.0.',
    )
    reviews_count = models.PositiveIntegerField(default=0, help_text='Number of patient reviews (1200 shows as 1.2k).')
    consultation_fee = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal('500'),
        validators=[MinValueValidator(Decimal('0'))],
        help_text='PRIVATE. Shown to the patient only after an appointment is booked.',
    )
    image = models.CharField(
        max_length=200,
        default='images/doctors/dr-vasool-raja.webp',
        help_text='Portrait path under /static/, e.g. images/doctors/dr-maran.webp.',
    )
    is_active = models.BooleanField(
        default=True,
        help_text='Inactive doctors are hidden from the website and cannot be booked.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['speciality__order', 'id']
        constraints = [
            models.CheckConstraint(
                condition=Q(rating__gte=0) & Q(rating__lte=5),
                name='doctor_rating_between_0_and_5',
            ),
            models.CheckConstraint(
                condition=Q(consultation_fee__gte=0),
                name='doctor_fee_not_negative',
            ),
        ]

    def __str__(self) -> str:
        return self.name

    # -- Display helpers used by templates and the admin ---------------------

    @property
    def image_url(self) -> str:
        return static(self.image) if self.image else ''

    @property
    def experience(self) -> str:
        return f'{self.experience_years}+ yrs'

    @property
    def reviews(self) -> str:
        if self.reviews_count >= 1000:
            return f'{self.reviews_count / 1000:.1f}k'
        return str(self.reviews_count)

    @property
    def fee_display(self) -> str:
        return format_inr(self.consultation_fee)

    @property
    def days_label(self) -> str:
        """Return 'Mon – Sat', 'Mon, Wed, Fri', etc. from the consulting days."""
        days = sorted({schedule.weekday for schedule in self.schedules.all()})
        if not days:
            return 'No consulting days'
        if days == [0, 1, 2, 3, 4, 5]:
            return 'Mon – Sat'
        if days == [0, 1, 2, 3, 4, 5, 6]:
            return 'All week'
        return ', '.join(WEEKDAY_SHORT[day] for day in days)

    @property
    def hours_label(self) -> str:
        """Return '9:00 AM – 2:00 PM' when the hours are the same every day."""
        spans = {(schedule.start_time, schedule.end_time) for schedule in self.schedules.all()}
        if not spans:
            return 'Hours unavailable'
        if len(spans) == 1:
            start, end = next(iter(spans))
            return f'{format_time(start)} – {format_time(end)}'
        return 'Varies by day'

    @property
    def next_available(self) -> str:
        """First free slot label. The home view pre-computes this for every doctor."""
        cached = getattr(self, '_next_available', None)
        if cached is not None:
            return cached
        from .services import next_available_label

        return next_available_label(self)


class DoctorSchedule(models.Model):
    """A weekday on which a doctor consults, with the consulting window."""

    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name='schedules')
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAY_CHOICES)
    start_time = models.TimeField(help_text='First appointment slot starts at this time.')
    end_time = models.TimeField(help_text='Consulting ends at this time; the last slot finishes here.')

    class Meta:
        ordering = ['weekday', 'start_time']
        verbose_name = 'consulting day'
        verbose_name_plural = 'consulting days'
        constraints = [
            models.UniqueConstraint(fields=['doctor', 'weekday'], name='unique_doctor_weekday_schedule'),
            models.CheckConstraint(condition=Q(end_time__gt=models.F('start_time')), name='schedule_ends_after_start'),
        ]

    def __str__(self) -> str:
        return (
            f'{self.doctor.name} · {WEEKDAY_NAMES[self.weekday]} '
            f'{format_time(self.start_time)} – {format_time(self.end_time)}'
        )

    def clean(self) -> None:
        super().clean()
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({'end_time': 'End time must be after the start time.'})

    @property
    def weekday_short(self) -> str:
        return WEEKDAY_SHORT[self.weekday]

    def slot_times(self) -> list[time]:
        """Every slot start time between start_time and end_time (step = SLOT_MINUTES)."""
        if not self.start_time or not self.end_time:
            return []
        anchor = date(2000, 1, 1)
        cursor = datetime.combine(anchor, self.start_time)
        end = datetime.combine(anchor, self.end_time)
        step = timedelta(minutes=SLOT_MINUTES)
        slots: list[time] = []
        while cursor + step <= end:
            slots.append(cursor.time())
            cursor += step
        return slots

    @property
    def slots_count(self) -> int:
        return len(self.slot_times())


class Appointment(models.Model):
    """A booked consultation for one patient with one doctor in one slot."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    class Gender(models.TextChoices):
        MALE = 'MALE', 'Male'
        FEMALE = 'FEMALE', 'Female'
        OTHER = 'OTHER', 'Other'

    confirmation_id = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        editable=False,
        help_text='Generated automatically when the appointment is saved (e.g. VH-261228-00007).',
    )
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT, related_name='appointments')
    date = models.DateField(db_index=True, help_text='Date of the visit (YYYY-MM-DD).')
    slot_time = models.TimeField(help_text='Start time of the 30-minute slot, e.g. 10:00.')

    # Patient details collected in the public booking form
    patient_name = models.CharField(max_length=120)
    patient_age = models.PositiveSmallIntegerField(validators=[MaxValueValidator(120)])
    patient_gender = models.CharField(max_length=10, choices=Gender.choices)
    patient_phone = models.CharField(
        max_length=10,
        validators=[RegexValidator(r'^[6-9]\d{9}$', 'Enter a valid 10-digit Indian mobile number.')],
        help_text='10-digit Indian mobile number.',
    )
    reason = models.TextField(max_length=500, help_text='Reason for the visit / symptoms.')

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-slot_time', '-id']
        indexes = [
            models.Index(fields=['doctor', 'date'], name='appt_doctor_date_idx'),
            models.Index(fields=['status', 'date'], name='appt_status_date_idx'),
        ]
        constraints = [
            # The database itself guarantees that the same doctor + date + slot can
            # never hold two active appointments, even under concurrent requests.
            # Cancelled appointments are excluded so their slot can be rebooked.
            models.UniqueConstraint(
                fields=['doctor', 'date', 'slot_time'],
                condition=~Q(status='CANCELLED'),
                name='unique_active_doctor_slot',
            ),
            models.CheckConstraint(condition=Q(patient_age__lte=120), name='appointment_age_max_120'),
        ]

    def __str__(self) -> str:
        return f'{self.confirmation_id or "Unsaved appointment"} — {self.patient_name}'

    # -- Persistence ---------------------------------------------------------

    def build_confirmation_id(self) -> str:
        return f'VH-{self.date:%y%m%d}-{self.pk:05d}'

    def save(self, *args, **kwargs):
        if self._state.adding and not self.confirmation_id:
            # Insert first so the auto primary key is available, then stamp the
            # readable confirmation ID in the same transaction.
            super().save(*args, **kwargs)
            self.confirmation_id = self.build_confirmation_id()
            super().save(update_fields=['confirmation_id'])
            return
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        if not self.doctor_id or not self.date or self.slot_time is None:
            return

        errors = {}
        weekday = self.date.weekday()
        schedule = next(
            (item for item in self.doctor.schedules.all() if item.weekday == weekday),
            None,
        )
        if schedule is None:
            errors['date'] = (
                f'{self.doctor.name} does not consult on {WEEKDAY_NAMES[weekday]}. '
                f'Consulting days: {self.doctor.days_label}.'
            )
        elif self.slot_time not in schedule.slot_times():
            errors['slot_time'] = (
                f'Slots on {WEEKDAY_NAMES[weekday]} run every {SLOT_MINUTES} minutes from '
                f'{format_time(schedule.start_time)} to {format_time(schedule.end_time)}.'
            )

        if not errors and self.status != self.Status.CANCELLED:
            clash = (
                Appointment.objects.filter(doctor_id=self.doctor_id, date=self.date, slot_time=self.slot_time)
                .exclude(pk=self.pk)
                .exclude(status=self.Status.CANCELLED)
            )
            if clash.exists():
                errors['slot_time'] = 'This doctor already has an active appointment in this slot.'

        if errors:
            raise ValidationError(errors)

    # -- Display helpers -----------------------------------------------------

    @property
    def fee_display(self) -> str:
        return self.doctor.fee_display

    @property
    def patient_phone_display(self) -> str:
        return format_phone(self.patient_phone)

    @property
    def slot_label(self) -> str:
        return format_time(self.slot_time)

    @property
    def slot_range(self) -> str:
        return format_slot_range(self.slot_time)

    @property
    def slot_value(self) -> str:
        return format_time_24(self.slot_time)

    @property
    def is_pending(self) -> bool:
        return self.status == self.Status.PENDING

    @property
    def is_completed(self) -> bool:
        return self.status == self.Status.COMPLETED

    @property
    def is_cancelled(self) -> bool:
        return self.status == self.Status.CANCELLED
