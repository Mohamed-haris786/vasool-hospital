"""Template context shared by every page (footer speciality links, etc.)."""

from __future__ import annotations


def site_nav(request):
    from .models import Speciality

    return {'specialties': list(Speciality.objects.all())}
