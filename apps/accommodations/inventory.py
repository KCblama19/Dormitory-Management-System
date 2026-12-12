"""Read-only inventory for the accommodation workspace."""

from django.db.models import Exists, OuterRef

from apps.accommodations.models import Bed
from apps.assignments.models import Assignment
from apps.assignments.selectors import operational_bed_positions
from apps.assignments.services.commitment_queries import open_booking_holds


def bed_inventory(beds):
    assignments = Assignment.objects.filter(bed_id=OuterRef("pk"))
    return beds.annotate(
        reserved=Exists(assignments.filter(status=Assignment.Status.RESERVED)),
        occupied=Exists(assignments.filter(status=Assignment.Status.CHECKED_IN)),
        operational=Exists(operational_bed_positions(Bed.objects.filter(pk=OuterRef("pk")))),
        held=Exists(open_booking_holds().filter(bed_id=OuterRef("pk"))),
    )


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
