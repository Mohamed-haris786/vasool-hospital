from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations


def create_admin_user(apps, schema_editor):
    """Create the assessment admin login (username: vasool / password: vasool)."""
    User = apps.get_model(settings.AUTH_USER_MODEL.split('.')[0], settings.AUTH_USER_MODEL.split('.')[1])
    if User.objects.filter(username='vasool').exists():
        return
    User.objects.create(
        username='vasool',
        first_name='Vasool',
        last_name='Admin',
        email='admin@vasoolhospital.in',
        password=make_password('vasool'),
        is_staff=True,
        is_superuser=True,
        is_active=True,
    )


def remove_admin_user(apps, schema_editor):
    User = apps.get_model(settings.AUTH_USER_MODEL.split('.')[0], settings.AUTH_USER_MODEL.split('.')[1])
    User.objects.filter(username='vasool', email='admin@vasoolhospital.in').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('vasool_app', '0002_seed_hospital_data'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(create_admin_user, remove_admin_user),
    ]
