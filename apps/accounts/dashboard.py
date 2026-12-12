"""Read-only overview data for the authorized workspace."""

from django.db.models import Count, DateField, Exists, F, Func, OuterRef, Q
from django.db.models.functions import Cast, Lower, Now
from django.urls import reverse
from django.utils import timezone

from apps.accommodations.models import Bed, Building, Campus
from apps.assignments.models import AllocationRequest, Assignment, TransferRequest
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
from apps.bookings.models.booking_models import BookingParticipant, BookingRequest
from apps.bookings.models.roommates_models import RoommateGroup
from apps.bookings.selectors import BOOKING_QUEUE_STATUSES, student_bookings
from apps.core.policies.base import BasePolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.profiles.student.models.building_placement import StudentBuildingPlacement
from apps.profiles.student.services.building_placement_service import assess_building_compatibility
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
    now = timezone.now()
    bookings = student_bookings(actor, include_invitations=True).filter(
        closed_at__isnull=True,
    ).order_by("-submitted_at", "-pk")
    applications = bookings.filter(applicant_id=student.pk)
    invitations = bookings.exclude(applicant_id=student.pk)
    actionable_invitations = invitations.filter(
        status=BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
        my_consent=BookingParticipant.ConsentStatus.PENDING,
        expires_at__gt=now,
    )
    consent = BookingParticipant.ConsentStatus
    current_bookings = list(bookings.filter(
        Q(applicant_id=student.pk) | Q(my_consent=consent.ACCEPTED),
    )[:2])
    booking = current_bookings[0] if len(current_bookings) == 1 else None
    if booking:
        booking_value = "Closure pending" if booking.expires_at <= now else {
            BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION: "Roommate consent",
            BookingRequest.Status.PENDING_ADMIN_REVIEW: "Under review",
            BookingRequest.Status.APPROVED: "Approved",
        }.get(booking.status, booking.get_status_display())
    else:
        booking_value = "Multiple open" if current_bookings else "None"
    assignments = assignments_visible_to(actor)
    placement = student.current_building_placement
    campus = placement.building.campus if placement else student.current_campus
    profile_can_search = (
        placement is not None
        and student.admission_status == student.AdmissionStatus.ACCEPTED
        and student.eligibility_status == student.EligibilityStatus.ELIGIBLE
        and not assess_building_compatibility(
            building=placement.building, campus=campus,
            nationality=student.nationality, gender=student.gender,
        )
    )
    if (
        not profile_can_search
        and student.admission_status == student.AdmissionStatus.ACCEPTED
        and student.eligibility_status == student.EligibilityStatus.ELIGIBLE
    ):
        future = StudentBuildingPlacement.objects.filter(
            campus_placement__student=student, campus_placement__campus=F("building__campus"),
        ).alias(
            local_today=Cast(Func("building__campus__timezone", Now(), function="timezone"), DateField()),
        ).filter(start_date__gt=F("local_today")).select_related("building__campus__university")
        profile_can_search = any(
            not assess_building_compatibility(
                building=authorization.building, campus=authorization.building.campus,
                nationality=student.nationality, gender=student.gender,
            )
            for authorization in future
        )
    placements = list(assignments.filter(
        status__in=(Assignment.Status.CHECKED_IN, Assignment.Status.RESERVED),
    ).order_by("status", "expected_check_in", "pk"))
    assignment_url = reverse("assignments:assignment-list")
    booking_url = reverse("bookings:student_booking_list")
    readiness_url = reverse("profiles:student-detail", args=[student.pk]) + "#profile-readiness"
    find_url = reverse("bookings:student_booking_create")
    if placements:
        primary_action = ("My accommodation", assignment_url, "bi-house-door")
    elif booking:
        primary_action = (
            "Open booking", reverse("bookings:student_booking_detail", args=[booking.pk]), "bi-calendar-event",
        )
    elif current_bookings:
        primary_action = ("View bookings", booking_url, "bi-calendar-event")
    elif (invitation := actionable_invitations.order_by("expires_at", "pk").first()):
        primary_action = (
            "Respond to invitation",
            reverse("bookings:student_booking_invitation", args=[invitation.pk]),
            "bi-envelope",
        )
    elif profile_can_search:
        primary_action = ("Find accommodation", find_url, "bi-compass")
    else:
        primary_action = ("Check profile readiness", readiness_url, "bi-person-check")

    return {
        "dashboard_role": "Student",
        "greeting_name": student.first_name,
        "academic_campus": campus,
        "student_identifier": student.student_id,
        "placements": placements,
        "applications": applications[:PREVIEW_LIMIT],
        "invitations": invitations[:PREVIEW_LIMIT],
        "booking_value": booking_value,
        "current_booking": booking,
        "has_current_bookings": bool(current_bookings),
        "invitation_count": actionable_invitations.count(),
        "transfer_count": TransferRequest.objects.filter(
            source_assignment__student_id=student.pk, status__in=TransferRequest.OPEN_STATUSES,
        ).count(),
        "past_stay_count": assignments.filter(actual_check_out__isnull=False).count(),
        "profile_can_search": profile_can_search,
        "readiness_url": readiness_url,
        "find_url": find_url,
        "assignment_url": assignment_url,
        "assignment_history_url": reverse("assignments:assignment-list", query={"scope": "all"}),
        "primary_action": primary_action,
        "roommate_group_count": RoommateGroup.objects.filter(organizer=student).count(),
        "snapshot_at": now,
    }


def occupancy_beds(beds):
    assignments = active_housing_assignments().filter(bed_id=OuterRef("pk"))
    return beds.alias(
        is_occupied=Exists(assignments.filter(status=Assignment.Status.CHECKED_IN)),
    )


def occupancy_counts():
    return {
        "physical": Count("pk", filter=~Q(status=Bed.Status.RETIRED)),
        "occupied": Count("pk", filter=Q(is_occupied=True)),
    }


def occupancy_comparison(beds, scope_path):
    """Group occupancy using the same bed-row counts as the headline metric."""
    return occupancy_beds(beds).annotate(
        scope_id=F(f"{scope_path}__pk"), scope_name=F(f"{scope_path}__name"),
    ).values("scope_id", "scope_name").annotate(
        **occupancy_counts(),
    ).order_by(Lower("scope_name"), "scope_id")[:PREVIEW_LIMIT]


def bed_metrics(beds):
    """Count from bed rows so multiple historical records cannot inflate totals."""
    assignments = active_housing_assignments().filter(bed_id=OuterRef("pk"))
    holds = open_booking_holds().filter(bed_id=OuterRef("pk"))
    beds = occupancy_beds(beds).alias(
        is_reserved=Exists(assignments.filter(status=Assignment.Status.RESERVED)),
        is_held=Exists(holds),
    )
    usable = operational_bed_positions(beds).order_by().values("pk")
    return beds.aggregate(
        **occupancy_counts(),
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
            "label": "Legacy bookings awaiting reconciliation",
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
    preparation_count = preparation.count()
    confirmation_count = confirmations.count()
    booking_stages = [
        ("Legacy held beds awaiting review", preparation_count),
        ("Legacy reservations awaiting confirmation", confirmation_count),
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

    work_by_key = {item["key"]: item for item in work}
    context = {
        "dashboard_role": (
            "Global administrator" if administrator else "Building manager" if manager else "Building staff"
        ),
        "dashboard_building": building,
        "greeting_name": actor.first_name if administrator else BasePolicy.active_staff_profile(actor).first_name,
        "administrator": administrator,
        "manager": manager,
        "can_manage_periods": manager and BookingPolicy.can_manage_periods(actor, building),
        "bed_metrics": bed_metrics(beds),
        "assignment_work": work,
        "assignment_work_by_key": work_by_key,
        "decision_queues": decisions,
        "primary_action": (
            ("Review bookings", decisions[0]["url"], "bi-clipboard-check") if manager
            else ("Open arrival reservations", work_by_key["arrivals"]["url"], "bi-calendar-check")
        ) if building else None,
        "booking_preparation_count": preparation_count,
        "booking_stages": booking_stages,
        "recent_bookings": recent_bookings,
        "recent_proposals": administrative.filter(
            status=AllocationRequest.Status.AWAITING_CONFIRMATION,
        ).select_related("building__campus").order_by("-created_at", "pk")[:PREVIEW_LIMIT],
    }
    if administrator:
        context["campus_occupancy"] = occupancy_comparison(beds, "room__floor__building__campus")
        context["building_occupancy"] = occupancy_comparison(beds, "room__floor__building")
        context["institution_totals"] = [
            ("Universities", University.objects.count()),
            ("Campuses", Campus.objects.count()),
            ("Buildings", Building.objects.count()),
        ]
    return context
