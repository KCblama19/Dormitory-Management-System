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


def bed_state(bed):
    """Choose a tile label while retaining each independent inventory flag."""
    if bed.occupied:
        return "Occupied", "danger"
    if bed.reserved:
        return "Reserved", "info"
    if bed.held:
        return "Held", "warning"
    if not bed.operational:
        return "Unavailable", "neutral"
    return "Uncommitted", "success"


BED_LEGEND = (
    ("Uncommitted", "success"), ("Held", "warning"), ("Reserved", "info"),
    ("Occupied", "danger"), ("Unavailable", "neutral"),
)
