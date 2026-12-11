"""Read-only overview data for the authorized workspace."""

from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from apps.accommodations.models import Bed, Building, Campus
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.selectors import (
    assignment_work_options,
    assignments_visible_to,
    filter_assignment_work,
    operational_bed_positions,
)
from apps.assignments.services.commitment_queries import (
    active_housing_assignments,
    open_booking_holds,
)
from apps.bookings.models.booking_models import BookingRequest
from apps.bookings.models.roommates_models import RoommateGroup
from apps.bookings.selectors import BOOKING_QUEUE_STATUSES, student_bookings
from apps.core.policies.base import BasePolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.university.models import University

PREVIEW_LIMIT = 5


def dashboard_context(actor):
    """Resolve authorization before selecting or aggregating housing records."""
    if not actor.is_claimed:
        return {}
    if BasePolicy.is_global_admin(actor):
        return operations_context(actor, administrator=True)
    if BasePolicy.is_student_account(actor):
        student = getattr(actor, "student", None)
        return student_context(actor, student) if student is not None else {}
    building = BasePolicy.managed_building(actor)
    if BasePolicy.works_in_building(actor, building):
        return operations_context(actor, building=building)
    return {}


def student_context(actor, student):
    bookings = student_bookings(actor, include_invitations=True).filter(
        closed_at__isnull=True,
    ).order_by("-submitted_at", "-pk")
    return {
        "dashboard_role": "Student",
        "greeting_name": student.first_name,
        "academic_campus": student.current_campus,
        "placements": assignments_visible_to(actor).filter(
            status__in=(Assignment.Status.CHECKED_IN, Assignment.Status.RESERVED),
        ).order_by("status", "expected_check_in", "pk"),
        "applications": bookings.filter(applicant_id=student.pk)[:PREVIEW_LIMIT],
        "invitations": bookings.exclude(applicant_id=student.pk)[:PREVIEW_LIMIT],
        "roommate_group_count": RoommateGroup.objects.filter(organizer=student).count(),
        "snapshot_at": timezone.now(),
    }


def bed_metrics(beds):
    """Count from bed rows so multiple historical records cannot inflate totals."""
    assignments = active_housing_assignments().filter(bed_id=OuterRef("pk"))
    holds = open_booking_holds().filter(bed_id=OuterRef("pk"))
    beds = beds.alias(
        is_occupied=Exists(assignments.filter(status=Assignment.Status.CHECKED_IN)),
        is_reserved=Exists(assignments.filter(status=Assignment.Status.RESERVED)),
        is_held=Exists(holds),
    )
    usable = operational_bed_positions(beds).order_by().values("pk")
    return beds.aggregate(
        physical=Count("pk", filter=~Q(status=Bed.Status.RETIRED)),
        occupied=Count("pk", filter=Q(is_occupied=True)),
        reserved=Count("pk", filter=Q(is_reserved=True)),
        held=Count("pk", filter=Q(is_held=True)),
        uncommitted=Count("pk", filter=Q(
            pk__in=usable, is_occupied=False, is_reserved=False, is_held=False,
        )),
        maintenance=Count("pk", filter=Q(status=Bed.Status.MAINTENANCE)),
        out_of_service=Count("pk", filter=Q(status=Bed.Status.OUT_OF_SERVICE)),
        retired=Count("pk", filter=Q(status=Bed.Status.RETIRED)),
        unavailable_positions=Count(
            "pk", filter=Q(status=Bed.Status.AVAILABLE) & ~Q(pk__in=usable),
        ),
    )


def operations_context(actor, *, building=None, administrator=False):
    beds = Bed.objects.all()
    bookings = BookingRequest.objects.filter(closed_at__isnull=True)
    allocations = AllocationRequest.objects.unresolved()
    if building is not None:
        beds = beds.for_building(building.pk)
        bookings = bookings.filter(room__floor__building_id=building.pk)
        allocations = allocations.filter(building=building)

    manager = BookingPolicy.can_review_booking(actor, building) if building else False
    now = timezone.now()
    assignments = assignments_visible_to(actor)
    work = [
        {
            "key": key,
            "label": "Arrival reservations through the grace deadline" if key == "arrivals" else label,
            "count": filter_assignment_work(assignments, key, actor).count(),
            "url": reverse("assignments:assignment-list", query={"work": key}),
        }
        for key, label in assignment_work_options(actor).items()
    ]

    queue_url = reverse("bookings:staff_booking_entry")
    if building:
        queue_url = reverse("bookings:staff_booking_queue", args=[building.pk])
    review_queue = bookings.filter(status=BOOKING_QUEUE_STATUSES["review"])
    allocation_queue = bookings.filter(status=BOOKING_QUEUE_STATUSES["allocation"])
    decisions = [
        {
            "label": "Open bookings pending review" if manager or administrator else "Bookings awaiting manager review",
            "count": review_queue.count(),
            "url": f"{queue_url}?section=review" if building else queue_url,
        },
        {
            "label": "Open bookings in the allocation queue",
            "count": allocation_queue.count(),
            "url": f"{queue_url}?section=allocation" if building else queue_url,
        },
    ]
    strategies = (
        AllocationRequest.AllocationStrategy.RECOMMENDED,
        AllocationRequest.AllocationStrategy.MANUAL,
    )
    administrative = allocations.filter(source=AllocationRequest.Source.ADMINISTRATIVE)
    for status, label in (
        (AllocationRequest.Status.PENDING, "Pending administrative allocations"),
        (AllocationRequest.Status.AWAITING_CONFIRMATION, "Administrative proposals awaiting confirmation"),
        (AllocationRequest.Status.PARTIALLY_ALLOCATED, "Partially allocated administrative requests still open"),
    ):
        filters = {"source": AllocationRequest.Source.ADMINISTRATIVE, "status": status}
        decisions.append({
            "label": label,
            "count": administrative.filter(status=status).count(),
            "url": reverse("assignments:allocation-request-list", query=filters),
        })

    stages = allocation_queue.filter(
        allocation_request__source=AllocationRequest.Source.BOOKING,
        allocation_request__allocation_strategy__in=strategies,
    )
    live_stages = stages.filter(expires_at__gt=now)
    preparation = live_stages.filter(allocation_request__status=AllocationRequest.Status.PENDING)
    confirmations = live_stages.filter(
        allocation_request__status=AllocationRequest.Status.AWAITING_CONFIRMATION,
    )
    booking_stages = [
        ("Booking allocations pending preparation", preparation.count()),
        ("Booking allocations awaiting confirmation", confirmations.count()),
        ("Past-deadline open bookings in review or allocation", bookings.filter(
            status__in=(BOOKING_QUEUE_STATUSES["review"], BOOKING_QUEUE_STATUSES["allocation"]),
            expires_at__lte=now,
        ).count()),
    ]
    recent_bookings = bookings.filter(
        Q(status=BOOKING_QUEUE_STATUSES["review"]) | Q(pk__in=preparation) | Q(pk__in=confirmations),
        expires_at__gt=now,
    ).select_related("room__floor__building__campus", "allocation_request").order_by(
        "expires_at", "pk",
    )[:PREVIEW_LIMIT]

    context = {
        "dashboard_role": (
            "Global administrator" if administrator else "Building manager" if manager else "Building staff"
        ),
        "dashboard_building": building,
        "greeting_name": actor.first_name if administrator else BasePolicy.active_staff_profile(actor).first_name,
        "administrator": administrator,
        "can_manage_periods": manager and BookingPolicy.can_manage_periods(actor, building),
        "bed_metrics": bed_metrics(beds),
        "assignment_work": work,
        "decision_queues": decisions,
        "booking_stages": booking_stages,
        "recent_bookings": recent_bookings,
        "recent_proposals": administrative.filter(
            status=AllocationRequest.Status.AWAITING_CONFIRMATION,
        ).select_related("building__campus").order_by("-created_at", "pk")[:PREVIEW_LIMIT],
    }
    if administrator:
        context["assignment_work_by_key"] = {item["key"]: item for item in work}
        context["institution_totals"] = [
            ("Universities", University.objects.count()),
            ("Campuses", Campus.objects.count()),
            ("Buildings", Building.objects.count()),
        ]
    return context
