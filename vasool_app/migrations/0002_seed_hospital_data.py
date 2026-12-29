from datetime import time

from django.db import migrations

WEEKDAYS = {
    'mon': 0,
    'tue': 1,
    'wed': 2,
    'thu': 3,
    'fri': 4,
    'sat': 5,
    'sun': 6,
}

SPECIALITIES = [
    {
        'slug': 'general-medicine',
        'name': 'General Medicine',
        'filter_label': 'General Medicine',
        'icon': 'stethoscope',
        'blurb': 'Fever, infections, diabetes and everyday care for the whole family.',
        'order': 1,
    },
    {
        'slug': 'cardiology',
        'name': 'Cardiology',
        'filter_label': 'Cardiology',
        'icon': 'heart',
        'blurb': 'Heart check-ups, ECG, echo and interventional cardiac care.',
        'order': 2,
    },
    {
        'slug': 'neurology',
        'name': 'Neurology & Spine',
        'filter_label': 'Neurology',
        'icon': 'brain',
        'blurb': 'Stroke care, headaches, epilepsy and advanced spine expertise.',
        'order': 3,
    },
    {
        'slug': 'gastroenterology',
        'name': 'Gastroenterology',
        'filter_label': 'Gastroenterology',
        'icon': 'digestive',
        'blurb': 'Digestive health, liver care, endoscopy and nutrition support.',
        'order': 4,
    },
    {
        'slug': 'orthopaedics',
        'name': 'Orthopaedics',
        'filter_label': 'Orthopaedics',
        'icon': 'bone',
        'blurb': 'Joint pain, sports injuries, fracture care and joint replacement.',
        'order': 5,
    },
    {
        'slug': 'mental-health',
        'name': 'Mental Health',
        'filter_label': 'Mental Health',
        'icon': 'flower',
        'blurb': 'Confidential counselling, stress care and psychiatric support.',
        'order': 6,
    },
]

DOCTORS = [
    {
        'slug': 'vasool-raja',
        'name': 'Dr. Vasool Raja',
        'speciality': 'general-medicine',
        'role': 'Chief Medical Officer',
        'qualifications': 'MBBS, MD (General Medicine)',
        'experience_years': 25,
        'rating': '4.9',
        'reviews_count': 1200,
        'consultation_fee': '500',
        'image': 'images/doctors/dr-vasool-raja.webp',
        'days': ['mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
        'start': (9, 0),
        'end': (14, 0),
    },
    {
        'slug': 'maran',
        'name': 'Dr. Maran',
        'speciality': 'cardiology',
        'role': 'Senior Consultant · Interventional Cardiology',
        'qualifications': 'MBBS, MD, DM (Cardiology)',
        'experience_years': 16,
        'rating': '4.8',
        'reviews_count': 860,
        'consultation_fee': '800',
        'image': 'images/doctors/dr-maran.webp',
        'days': ['mon', 'wed', 'fri'],
        'start': (10, 0),
        'end': (15, 0),
    },
    {
        'slug': 'rajini',
        'name': 'Dr. Rajini',
        'speciality': 'neurology',
        'role': 'Director · Neurosciences',
        'qualifications': 'MBBS, MCh (Neurosurgery)',
        'experience_years': 30,
        'rating': '4.9',
        'reviews_count': 1500,
        'consultation_fee': '1000',
        'image': 'images/doctors/dr-rajini.webp',
        'days': ['tue', 'thu', 'sat'],
        'start': (11, 0),
        'end': (16, 0),
    },
    {
        'slug': 'prakash-raj',
        'name': 'Dr. Prakash Raj',
        'speciality': 'gastroenterology',
        'role': 'Senior Consultant · Medical Gastroenterology',
        'qualifications': 'MBBS, MD, DM (Gastroenterology)',
        'experience_years': 22,
        'rating': '4.8',
        'reviews_count': 740,
        'consultation_fee': '750',
        'image': 'images/doctors/dr-prakash-raj.webp',
        'days': ['mon', 'tue', 'thu'],
        'start': (14, 0),
        'end': (18, 0),
    },
    {
        'slug': 'surya',
        'name': 'Dr. Surya',
        'speciality': 'orthopaedics',
        'role': 'Consultant · Orthopaedics & Sports Medicine',
        'qualifications': 'MBBS, MS (Orthopaedics)',
        'experience_years': 12,
        'rating': '4.7',
        'reviews_count': 520,
        'consultation_fee': '650',
        'image': 'images/doctors/dr-surya.webp',
        'days': ['wed', 'fri', 'sat'],
        'start': (9, 30),
        'end': (13, 30),
    },
    {
        'slug': 'vikram',
        'name': 'Dr. Vikram',
        'speciality': 'mental-health',
        'role': 'Consultant Psychiatrist',
        'qualifications': 'MBBS, MD (Psychiatry)',
        'experience_years': 14,
        'rating': '4.9',
        'reviews_count': 980,
        'consultation_fee': '700',
        'image': 'images/doctors/dr-vikram.webp',
        'days': ['mon', 'wed', 'sat'],
        'start': (16, 0),
        'end': (20, 0),
    },
]


def seed_hospital_data(apps, schema_editor):
    Speciality = apps.get_model('vasool_app', 'Speciality')
    Doctor = apps.get_model('vasool_app', 'Doctor')
    DoctorSchedule = apps.get_model('vasool_app', 'DoctorSchedule')

    specialities = {}
    for item in SPECIALITIES:
        fields = {key: value for key, value in item.items() if key != 'slug'}
        speciality, _created = Speciality.objects.get_or_create(slug=item['slug'], defaults=fields)
        specialities[item['slug']] = speciality

    for item in DOCTORS:
        speciality = specialities[item['speciality']]
        start_time = time(*item['start'])
        end_time = time(*item['end'])
        doctor, _created = Doctor.objects.get_or_create(
            slug=item['slug'],
            defaults={
                'name': item['name'],
                'speciality': speciality,
                'role': item['role'],
                'qualifications': item['qualifications'],
                'experience_years': item['experience_years'],
                'rating': item['rating'],
                'reviews_count': item['reviews_count'],
                'consultation_fee': item['consultation_fee'],
                'image': item['image'],
                'is_active': True,
            },
        )
        for day_code in item['days']:
            DoctorSchedule.objects.get_or_create(
                doctor=doctor,
                weekday=WEEKDAYS[day_code],
                defaults={'start_time': start_time, 'end_time': end_time},
            )


def unseed_hospital_data(apps, schema_editor):
    Speciality = apps.get_model('vasool_app', 'Speciality')
    Doctor = apps.get_model('vasool_app', 'Doctor')
    # Only remove the sample rows if they are still the seeded ones. Appointments
    # and doctors added later by the hospital are protected (PROTECT foreign keys
    # make this raise instead of silently deleting real data).
    Doctor.objects.filter(slug__in=[item['slug'] for item in DOCTORS]).delete()
    Speciality.objects.filter(slug__in=[item['slug'] for item in SPECIALITIES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('vasool_app', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_hospital_data, unseed_hospital_data),
    ]
