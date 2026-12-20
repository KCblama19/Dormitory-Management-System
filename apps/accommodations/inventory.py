"""Read-only inventory for the accommodation workspace."""

from django.db.models import Case, Count, Exists, F, OuterRef, Q, When

from apps.accommodations.models import Bed
from apps.assignments.models import Assignment
from apps.assignments.selectors import operational_bed_conditions, with_configured_bed_capacity
from apps.assignments.services.commitment_queries import open_booking_holds


def bed_inventory(beds):
    assignments = Assignment.objects.filter(bed_id=OuterRef("pk"))
    return with_configured_bed_capacity(beds).annotate(
        reserved=Exists(assignments.filter(status=Assignment.Status.RESERVED)),
        occupied=Exists(assignments.filter(status=Assignment.Status.CHECKED_IN)),
        operational=Case(When(operational_bed_conditions(), then=True), default=False),
        held=Exists(open_booking_holds().filter(bed_id=OuterRef("pk"))),
    )


def countable_inventory(beds):
    return bed_inventory(beds).alias(is_occupied=F("occupied"), is_reserved=F("reserved"), is_held=F("held"))


def occupancy_counts():
    return {
        "physical": Count("pk", filter=~Q(status=Bed.Status.RETIRED)),
        "occupied": Count("pk", filter=Q(is_occupied=True)),
    }


def inventory_counts():
    """Aggregate independent facts over the annotated physical bed rows."""
    return {
        **occupancy_counts(),
        "operational_capacity": Count("pk", filter=Q(operational=True)),
        "reserved": Count("pk", filter=Q(is_reserved=True)),
        "held": Count("pk", filter=Q(is_held=True)),
        "uncommitted": Count("pk", filter=Q(
            operational=True, is_occupied=False, is_reserved=False, is_held=False,
        )),
        "unavailable": Count("pk", filter=Q(operational=False) & ~Q(status=Bed.Status.RETIRED)),
        "retired": Count("pk", filter=Q(status=Bed.Status.RETIRED)),
    }


UNCOMMITTED = ("Uncommitted", "success", "bi-check")
HELD = ("Held", "warning", "bi-hourglass")
RESERVED = ("Reserved", "info", "bi-calendar-check")
OCCUPIED = ("Occupied", "danger", "bi-person-fill")
UNAVAILABLE = ("Unavailable", "neutral", "bi-slash-circle")
RETIRED = ("Retired", "neutral", "bi-archive")
BED_LEGEND = (UNCOMMITTED, HELD, RESERVED, OCCUPIED, UNAVAILABLE, RETIRED)


def bed_state(bed):
    """Choose a tile state while retaining independent commitment and condition facts."""
    if bed.occupied:
        return OCCUPIED
    if bed.reserved:
        return RESERVED
    if bed.held:
        return HELD
    if bed.status == Bed.Status.RETIRED:
        return RETIRED
    if not bed.operational:
        return UNAVAILABLE
    return UNCOMMITTED
