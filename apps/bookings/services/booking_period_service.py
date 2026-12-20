from datetime import datetime

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone

# MODELS
from apps.core.audit.services import record
from apps.accommodations.models.building.building_model import Building
from apps.bookings.models.booking_models import BookingPeriod
from apps.profiles.student.services.academic_year_service import AcademicYearService

# LOCKING STRATEGY
from apps.core.db.locking import get_locked_instance

# APPLICATION EXCEPTIONS
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)

# APPLICATION POLICIES
from apps.core.policies.actor import current_actor
from apps.core.policies.booking_policy import BookingPolicy


def require_open_booking_period(*, period_id, building_id, at=None):
    """Return the selected period if it accepts submissions for the building.

    Call this inside the submission transaction after locking the building
    and checking capacity. The building lock also coordinates changes to
    the period's opening and closing times.
    """
    try:
        period = BookingPeriod.objects.get(
            pk=period_id,
            building_id=building_id,
        )
    except BookingPeriod.DoesNotExist as exc:
        raise NotFoundError(
            "The selected booking period does not belong to this building."
        ) from exc

    now = timezone.now() if at is None else at

    if now < period.opens_at:
        raise ConflictError("This booking period has not opened yet.")

    if now >= period.closes_at:
        raise ConflictError("This booking period has closed.")

    return period

@transaction.atomic
def create_booking_period(*, actor, building_id, name, opens_at, closes_at, academic_year):
    """Create an application window for one building."""
    building, actor = _lock_manageable_building(actor=actor, building_id=building_id)

    if academic_year is None:
        raise ValidationError("Select an academic year for the booking period.")
    return _save_period(
        BookingPeriod(building=building), actor=actor,
        name=name,
        academic_year=academic_year,
        opens_at=opens_at,
        closes_at=closes_at,
    )


@transaction.atomic
def update_booking_period(
    *, actor, building_id, period_id, name, opens_at, closes_at, academic_year
):
    """Update the name and dates of a period in its existing building."""
    building, actor = _lock_manageable_building(actor=actor, building_id=building_id)

    # Acquire the workflow row after the building, and scope it to that building.
    try:
        period = BookingPeriod.objects.select_for_update().get(
            pk=period_id,
            building_id=building.pk,
        )
    except BookingPeriod.DoesNotExist as exc:
        raise NotFoundError(
            "The booking period was not found in this building."
        ) from exc

    return _save_period(
        period, actor=actor,
        name=name,
        academic_year=academic_year,
        opens_at=opens_at,
        closes_at=closes_at,
    )


def _lock_manageable_building(*, actor, building_id):
    # Submission takes a shared lock on the same building before reading its period.
    try:
        building = get_locked_instance(Building, building_id, mode="exclusive")
    except Building.DoesNotExist as exc:
        raise NotFoundError("The building was not found.") from exc

    actor = current_actor(actor, lock=True)
    if not BookingPolicy.can_manage_periods(actor, building):
        raise PermissionDenied(
            "You do not have permission to manage booking periods for this building."
        )

    return building, actor


def _save_period(period, *, actor, name, opens_at, closes_at, academic_year):
    if not isinstance(name, str):
        raise ValidationError("Enter a name for the booking period.")

    for label, value in (("Opening time", opens_at), ("Closing time", closes_at)):
        if not isinstance(value, datetime) or timezone.is_naive(value):
            raise ValidationError(f"{label} must include a timezone.")

    if closes_at <= opens_at:
        raise ValidationError("Closing time must be later than opening time.")

    if academic_year is None and period.academic_year_id is not None:
        raise ValidationError("A classified booking period must have an academic year.")
    if academic_year is not None:
        academic_year = AcademicYearService.lock_for_reference(academic_year)
    created = period.pk is None
    previous = {} if created else {
        "opens_at": period.opens_at, "closes_at": period.closes_at,
        "academic_year_id": period.academic_year_id,
    }
    changed = created or period.name != name.strip()
    period.academic_year = academic_year
    period.name = name.strip()
    period.opens_at = opens_at
    period.closes_at = closes_at

    try:
        period.full_clean()
    except DjangoValidationError as exc:
        raise ValidationError(" ".join(exc.messages)) from exc

    period.save()
    new = {"opens_at": period.opens_at, "closes_at": period.closes_at,
           "academic_year_id": period.academic_year_id}
    if changed or new != previous:
        record("booking.period_created" if created else "booking.period_updated",
               period, actor=actor, building=period.building, previous=previous, new=new)
    return period