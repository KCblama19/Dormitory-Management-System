from django.db.models import Exists, OuterRef, Q

from apps.assignments.models import AllocationRequest, AllocationRequestMember, Assignment, TransferRequest
from apps.bookings.models.booking_models import BookingHold, BookingParticipant


def student_allocation_commitments(**student_filter):
    """Return the three commitment queries shared by roster discovery and validation."""
    return (
        active_housing_assignments().filter(**student_filter),
        AllocationRequestMember.objects.unresolved().filter(**student_filter),
        BookingParticipant.objects.filter(
            **student_filter,
            booking__closed_at__isnull=True,
            consent_status=BookingParticipant.ConsentStatus.ACCEPTED,
        ),
    )


def placement_commitments(student):
    """Open housing decisions that must be resolved before ending authorization."""
    return {
        "reservations": active_housing_assignments().filter(student=student, status=Assignment.Status.RESERVED),
        "transfers": TransferRequest.objects.filter(
            source_assignment__student=student, status__in=TransferRequest.OPEN_STATUSES,
        ),
        "allocations": AllocationRequest.objects.unresolved().filter(
            members__in=AllocationRequestMember.objects.unresolved().filter(student=student),
        ).distinct(),
        "bookings": BookingParticipant.objects.filter(
            student=student, booking__closed_at__isnull=True,
        ).select_related("booking__room__floor"),
    }


def open_booking_holds():
    """Return bed holds whose capacity has not yet been released."""
    return BookingHold.objects.filter(closed_at__isnull=True)

def campus_has_unresolved_commitments(*, campus_id):
    """Check campus commitments while the caller holds the campus lock."""
    if Assignment.objects.filter(
        bed__room__floor__building__campus_id=campus_id,
        status__in=[
            Assignment.Status.RESERVED,
            Assignment.Status.CHECKED_IN,
        ],
    ).exists():
        return True

    if AllocationRequest.objects.unresolved().filter(
        building__campus_id=campus_id,
    ).exists():
        return True
    
    if open_booking_holds().filter(
        bed__room__floor__building__campus_id=campus_id,
    ).exists():
        return True

    # A pending transfer can involve this campus before approval has
    # created a destination reservation.
    return TransferRequest.objects.filter(
        Q(source_assignment__bed__room__floor__building__campus_id=campus_id)
        | Q(destination_bed__room__floor__building__campus_id=campus_id),
        status__in=[
            TransferRequest.Status.PENDING,
            TransferRequest.Status.APPROVED,
        ],
    ).exists()
    
def committed_bed_ids(*, bed_ids):
    """Return the supplied beds that are reserved or checked in.

    Callers changing inventory must hold the relevant room and bed locks
    before using this result to decide whether a change can proceed.
    """
    return set(
        Assignment.objects.filter(
            bed_id__in=bed_ids,
            status__in=(
                Assignment.Status.RESERVED,
                Assignment.Status.CHECKED_IN,
            ),
        )
        .order_by()
        .values_list("bed_id", flat=True)
    )
    
def active_housing_assignments():
    """Return the Assignments that currently commit a bed."""
    return Assignment.objects.filter(
        status__in=(
            Assignment.Status.RESERVED,
            Assignment.Status.CHECKED_IN,
        ),
    )


def floor_has_active_assignments(*, floor_id):
    """Check floor commitments while the caller holds the exclusive floor lock."""
    return active_housing_assignments().filter(
        bed__room__floor_id=floor_id,
    ).exists()


def building_has_unresolved_commitments(*, building_id):
    """Check whether the building can be taken out of use.

    Call this while holding the exclusive building lock. A pending
    transfer can affect the building before a destination bed is reserved.
    """
    if Assignment.objects.filter(
        bed__room__floor__building_id=building_id,
        status__in=(
            Assignment.Status.RESERVED,
            Assignment.Status.CHECKED_IN,
        ),
    ).exists():
        return True

    if (
        AllocationRequest.objects.unresolved()
        .filter(building_id=building_id)
        .exists()
    ):
        return True
    
    if open_booking_holds().filter(
        bed__room__floor__building_id=building_id,
    ).exists():
        return True

    return TransferRequest.objects.filter(
        Q(source_assignment__bed__room__floor__building_id=building_id)
        | Q(destination_bed__room__floor__building_id=building_id),
        status__in=(
            TransferRequest.Status.PENDING,
            TransferRequest.Status.APPROVED,
        ),
    ).exists()
    
def beds_requiring_valid_position(beds):
    """Return beds whose positions must fit the current configuration."""
    from apps.accommodations.models import Bed

    active_assignment = active_housing_assignments().filter(
        bed_id=OuterRef("pk"),
    )
    open_hold = open_booking_holds().filter(
        bed_id=OuterRef("pk"),
    )

    # Retired beds can keep their historical positions once all claims are closed.
    return beds.filter(
        ~Q(status=Bed.Status.RETIRED)
        | Exists(active_assignment)
        | Exists(open_hold)
    )
    
def beds_with_housing_commitments(*, bed_ids):
    """Return supplied bed IDs with an active Assignment or open Booking hold."""
    from apps.accommodations.models import Bed

    active_assignment = active_housing_assignments().filter(
        bed_id=OuterRef("pk"),
    )
    open_hold = open_booking_holds().filter(
        bed_id=OuterRef("pk"),
    )

    return set(
        Bed.objects.filter(pk__in=bed_ids)
        .filter(Exists(active_assignment) | Exists(open_hold))
        .order_by()
        .values_list("pk", flat=True)
    )


def floor_has_housing_commitments(*, floor_id):
    """Check Assignments and holds while the caller holds the floor lock."""
    return floor_has_active_assignments(floor_id=floor_id) or (
        open_booking_holds()
        .filter(bed__room__floor_id=floor_id)
        .exists()
    )
    
def exclude_committed_beds(beds):
    """Filter a bed queryset to beds with no Assignment or open Booking hold."""
    assignment_bed_ids = active_housing_assignments().order_by().values("bed_id")
    held_bed_ids = open_booking_holds().order_by().values("bed_id")

    return beds.exclude(pk__in=assignment_bed_ids).exclude(pk__in=held_bed_ids)