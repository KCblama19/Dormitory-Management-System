"""Backend-only maintenance for the academic catalog in Django admin."""

from apps.profiles.academic_catalog.admin import register_academic_catalog

register_academic_catalog()
