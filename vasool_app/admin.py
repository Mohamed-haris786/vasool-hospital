from django.contrib import admin, messages
from django.db.models import Count
from django.utils import timezone
from django.utils.html import format_html
from django.utils.text import Truncator

from .models import SLOT_MINUTES, Appointment, Doctor, DoctorSchedule, Speciality

admin.site.site_header = 'Vasool Hospital Administration'
admin.site.site_title = 'Vasool Hospital Admin'
admin.site.index_title = 'Hospital overview'


# ---------------------------------------------------------------------------
# Specialities
# ---------------------------------------------------------------------------

@admin.register(Speciality)
class SpecialityAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'filter_label', 'icon', 'doctor_count', 'order')
    list_editable = ('order',)
    list_filter = ('icon',)
    search_fields = ('name', 'slug', 'filter_label', 'blurb')
    ordering = ('order', 'name')
    fieldsets = (
        ('Speciality', {'fields': ('name', 'slug', 'filter_label', 'icon')}),
        ('Website card', {'fields': ('blurb', 'order')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_doctor_count=Count('doctors'))

    @admin.display(description='Doctors', ordering='_doctor_count')
    def doctor_count(self, obj):
        return obj._doctor_count


# ---------------------------------------------------------------------------
# Doctors & weekly consulting schedule
# ---------------------------------------------------------------------------

class DoctorScheduleInline(admin.TabularInline):
    model = DoctorSchedule
    extra = 0
    fields = ('weekday', 'start_time', 'end_time', 'slots_preview')
    readonly_fields = ('slots_preview',)
    ordering = ('weekday',)
    verbose_name_plural = 'Consulting days (weekly schedule)'

    @admin.display(description='Slots / day')
    def slots_preview(self, obj):
        if obj is None or not obj.pk or not obj.start_time or not obj.end_time:
            return '—'
        return f'{obj.slots_count} × {SLOT_MINUTES} min'


@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = (
        'avatar',
        'name',
        'speciality',
        'experience_display',
        'fee_display_column',
        'days_summary',
        'hours_summary',
        'is_active',
    )
    list_editable = ('is_active',)
    list_filter = ('is_active', 'speciality')
    search_fields = ('name', 'slug', 'role', 'qualifications', 'speciality__name')
    list_select_related = ('speciality',)
    readonly_fields = ('photo_preview', 'created_at', 'updated_at')
    inlines = [DoctorScheduleInline]
    fieldsets = (
        ('Profile', {
            'fields': (
                'name',
                'slug',
                'speciality',
                'role',
                'qualifications',
                ('experience_years', 'is_active'),
            ),
        }),
        ('Photo & reputation', {
            'fields': ('image', 'photo_preview', ('rating', 'reviews_count')),
        }),
        ('Consultation fee (private)', {
            'fields': ('consultation_fee',),
            'description': 'The fee is never shown on public pages before an appointment is booked.',
        }),
        ('Record', {
            'fields': (('created_at', 'updated_at'),),
            'classes': ('collapse',),
        }),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('speciality').prefetch_related('schedules')

    @admin.display(description='Photo')
    def avatar(self, obj):
        if not obj.image:
            return '—'
        return format_html('<img src="{}" alt="" class="vs-admin-thumb">', obj.image_url)

    @admin.display(description='Photo preview')
    def photo_preview(self, obj):
        if not obj or not obj.image:
            return '—'
        return format_html('<img src="{}" alt="" class="vs-admin-preview">', obj.image_url)

    @admin.display(description='Experience')
    def experience_display(self, obj):
        return obj.experience

    @admin.display(description='Fee', ordering='consultation_fee')
    def fee_display_column(self, obj):
        return obj.fee_display

    @admin.display(description='Consulting days')
    def days_summary(self, obj):
        return obj.days_label

    @admin.display(description='Consulting hours')
    def hours_summary(self, obj):
        return obj.hours_label


@admin.register(DoctorSchedule)
class DoctorScheduleAdmin(admin.ModelAdmin):
    list_display = ('doctor', 'weekday', 'start_time', 'end_time', 'slots_count_column')
    list_filter = ('weekday', 'doctor')
    search_fields = ('doctor__name',)
    list_select_related = ('doctor',)
    ordering = ('doctor__name', 'weekday')

    @admin.display(description='Slots / day')
    def slots_count_column(self, obj):
        return f'{obj.slots_count} × {SLOT_MINUTES} min'


# ---------------------------------------------------------------------------
# Appointments
# ---------------------------------------------------------------------------

@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = (
        'confirmation_id',
        'patient_name',
        'patient_age',
        'patient_gender',
        'patient_phone',
        'reason_column',
        'doctor',
        'speciality_column',
        'date',
        'slot_display',
        'fee_column',
        'status_badge',
        'created_at',
    )
    list_filter = ('status', 'doctor', 'date', 'patient_gender')
    search_fields = ('confirmation_id', 'patient_name', 'patient_phone', 'doctor__name')
    date_hierarchy = 'date'
    list_select_related = ('doctor', 'doctor__speciality')
    readonly_fields = ('confirmation_id', 'created_at', 'updated_at')
    actions = ['mark_completed', 'mark_cancelled']
    ordering = ('-date', '-slot_time', '-id')
    fieldsets = (
        ('Appointment', {
            'fields': ('confirmation_id', 'doctor', 'date', ('slot_time', 'status')),
        }),
        ('Patient details', {
            'fields': ('patient_name', ('patient_age', 'patient_gender'), 'patient_phone', 'reason'),
        }),
        ('Record', {
            'fields': (('created_at', 'updated_at'),),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='Reason for visit')
    def reason_column(self, obj):
        reason = obj.reason or ''
        return format_html(
            '<span class="vs-reason" title="{}">{}</span>',
            reason,
            Truncator(reason).chars(42),
        )

    @admin.display(description='Speciality', ordering='doctor__speciality__name')
    def speciality_column(self, obj):
        return obj.doctor.speciality.name

    @admin.display(description='Time slot', ordering='slot_time')
    def slot_display(self, obj):
        return obj.slot_range

    @admin.display(description='Fee', ordering='doctor__consultation_fee')
    def fee_column(self, obj):
        return obj.doctor.fee_display

    @admin.display(description='Status', ordering='status')
    def status_badge(self, obj):
        return format_html(
            '<span class="vs-status vs-status--{}">{}</span>',
            obj.status.lower(),
            obj.get_status_display(),
        )

    def _bulk_status(self, request, queryset, new_status, done_message, skip_label):
        total = queryset.count()
        updated = queryset.filter(status=Appointment.Status.PENDING).update(
            status=new_status,
            updated_at=timezone.now(),
        )
        skipped = total - updated
        if updated:
            text = done_message.format(count=updated)
            if skipped:
                text += f' {skipped} skipped ({skip_label}).'
            self.message_user(request, text, level=messages.SUCCESS)
        else:
            self.message_user(request, f'No appointments were changed — none were pending.', level=messages.WARNING)

    @admin.action(description='Mark selected pending appointments as completed')
    def mark_completed(self, request, queryset):
        self._bulk_status(
            request,
            queryset,
            Appointment.Status.COMPLETED,
            '{count} appointment(s) marked as completed.',
            'not pending',
        )

    @admin.action(description='Cancel selected pending appointments (frees the slot)')
    def mark_cancelled(self, request, queryset):
        self._bulk_status(
            request,
            queryset,
            Appointment.Status.CANCELLED,
            '{count} appointment(s) cancelled — slot(s) released for rebooking.',
            'not pending',
        )
