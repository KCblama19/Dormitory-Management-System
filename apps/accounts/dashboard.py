"""Read-only overview data for the authorized workspace."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count, F, Q
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accommodations.inventory import countable_inventory, inventory_counts, occupancy_counts
from apps.accommodations.models import Bed, Building, Campus
from apps.assignments.lifecycle import accommodation_entry_actions
from apps.assignments.reception import queue_data
from apps.assignments.models import AllocationRequest, Assignment, CheckoutRequest, TransferRequest
from apps.assignments.selectors import (
    assignment_work_options,
    assignments_visible_to,
    filter_assignment_work,
)
from apps.bookings.models.booking_models import BookingParticipant, BookingRequest
from apps.bookings.models.roommates_models import RoommateGroup
from apps.bookings.selectors import BOOKING_QUEUE_STATUSES, student_bookings, student_discovery_scope
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.base import BasePolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.university.models import University

PREVIEW_LIMIT = 5


def dashboard_context(actor, params=None):
    """Resolve authorization before selecting or aggregating housing records."""
    if not actor.is_claimed:
        return {}
    if BasePolicy.is_global_admin(actor):
        context = operations_context(actor, administrator=True)
        from apps.accounts.admin_dashboard import administrator_context
        context.update(administrator_context(actor, params or {}, context))
        return context
    if BasePolicy.is_student_account(actor):
        student = getattr(actor, "student", None)
        return student_context(actor, student) if student is not None else {}
    building = BasePolicy.managed_building(actor)
    if BasePolicy.works_in_building(actor, building):
        context = operations_context(actor, building=building)
        from apps.accounts.admin_dashboard import floor_workspace
        context["floor_workspace"] = floor_workspace(params or {}, building=building)
        context.update(building_operations_context(actor, building, params or {}, context))
        return context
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
    campus, building, scope, has_future = student_discovery_scope(student)
    profile_ready = scope == "current"
    profile_can_search = profile_ready or has_future
    placements = list(assignments.filter(
        status__in=(Assignment.Status.CHECKED_IN, Assignment.Status.RESERVED),
    ).order_by("status", "expected_check_in", "pk"))
    for placement in placements:
        if placement.status == Assignment.Status.CHECKED_IN:
            placement.student_actions = accommodation_entry_actions(
                actor, placement,
                has_open_transfer=placement.transfer_requests.filter(status__in=TransferRequest.OPEN_STATUSES).exists(),
                pending_checkout=placement.checkout_requests.filter(status=CheckoutRequest.Status.PENDING).first(),
            )
    assignment_url = reverse("assignments:assignment-list")
    booking_url = reverse("bookings:student_booking_list")
    readiness_url = reverse("profiles:student-detail", args=[student.pk])
    if not profile_ready:
        readiness_url += "#profile-readiness"
    find_url = reverse("bookings:student_booking_create")
    # A physical commitment takes precedence; pending work is still listed separately.
    if placements:
        primary_action = (_("My accommodation"), assignment_url, "bi-house-door")
    elif booking:
        primary_action = (
            _("Open booking"), reverse("bookings:student_booking_detail", args=[booking.pk]), "bi-calendar-event",
        )
    elif current_bookings:
        primary_action = (_("View bookings"), booking_url, "bi-calendar-event")
    elif (invitation := actionable_invitations.order_by("expires_at", "pk").first()):
        primary_action = (
            _("Respond to invitation"),
            reverse("bookings:student_booking_invitation", args=[invitation.pk]),
            "bi-envelope",
        )
    elif profile_can_search:
        label = _("Find accommodation") if profile_ready else _("Check planned arrival")
        primary_action = (label, find_url, "bi-compass")
    else:
        primary_action = (_("Check profile readiness"), readiness_url, "bi-person-check")

    return {
        "dashboard_role": "Student",
        "greeting_name": student.first_name,
        "academic_campus": campus,
        "student_identifier": student.student_id,
        "placements": placements,
        "building": building,
        "scope": scope,
        "has_future": has_future,
        "applications": applications[:PREVIEW_LIMIT],
        "invitations": invitations[:PREVIEW_LIMIT],
        "booking_value": booking_value,
        "current_booking": booking,
        "latest_booking": booking or student_bookings(actor, include_invitations=True).order_by("-submitted_at", "-pk").first(),
        "has_current_bookings": bool(current_bookings),
        "invitation_count": actionable_invitations.count(),
        "transfer_count": TransferRequest.objects.filter(
            source_assignment__student_id=student.pk, status__in=TransferRequest.OPEN_STATUSES,
        ).count(),
        "checkout_count": CheckoutRequest.objects.filter(
            assignment__student=student, status=CheckoutRequest.Status.PENDING,
        ).count(),
        "past_stay_count": assignments.filter(actual_check_out__isnull=False).count(),
        "profile_can_search": profile_can_search,
        "profile_ready": profile_ready,
        "readiness_url": readiness_url,
        "find_url": find_url,
        "assignment_url": assignment_url,
        "assignment_history_url": reverse("assignments:assignment-list", query={"scope": "all"}),
        "primary_action": primary_action,
        "roommate_group_count": RoommateGroup.objects.filter(organizer=student).count(),
        "snapshot_at": now,
    }


def occupancy_comparison(beds, scope_path):
    """Group occupancy using the same bed-row counts as the headline metric."""
    return countable_inventory(beds).annotate(
        scope_id=F(f"{scope_path}__pk"), scope_name=F(f"{scope_path}__name"),
    ).values("scope_id", "scope_name").annotate(
        **occupancy_counts(), reserved=Count("pk", filter=Q(is_reserved=True)),
    ).order_by(Lower("scope_name"), "scope_id")[:PREVIEW_LIMIT]


def bed_metrics(beds):
    """Count from bed rows so multiple historical records cannot inflate totals."""
    counts = inventory_counts()
    return countable_inventory(beds).aggregate(
        **{key: counts[key] for key in ("physical", "occupied", "reserved", "held", "uncommitted", "retired")},
        maintenance=Count("pk", filter=Q(status=Bed.Status.MAINTENANCE)),
        out_of_service=Count("pk", filter=Q(status=Bed.Status.OUT_OF_SERVICE)),
        unavailable_positions=Count(
            "pk", filter=Q(status=Bed.Status.AVAILABLE, operational=False),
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
        ) if building else ("Open reception", reverse("assignments:reception"), "bi-clipboard-check"),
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


def building_operations_context(actor, building, params, context):
    """Operational queues use the same scoped queries as their destinations."""
    day = timezone.localdate(timezone=ZoneInfo(building.campus.timezone))
    reception_url = reverse("assignments:reception")
    arrivals, counts = queue_data(actor, {"building": building, "day": day}, "arrivals")
    departures, _ = queue_data(actor, {"building": building, "day": day}, "departures", include_counts=False)
    desk = "departures" if params.get("desk") == "departures" else "arrivals"
    work = context["assignment_work_by_key"]
    decisions = context["decision_queues"]

    def card(label, url, icon, count=None):
        return {"label": label, "url": url, "icon": icon, "count": count}

    def queue_card(label, item, icon):
        return card(label, item["url"], icon, item["count"])

    def reception_link(queue, today=False):
        filters = {"queue": queue}
        if today:
            filters["day"] = day
        return reverse("assignments:reception", query=filters)

    manager = context["manager"]
    allocation_url = reverse("assignments:allocation-new")
    transfers = TransferRequest.objects.filter(
        source_assignment__bed__room__floor__building=building,
        destination_bed__room__floor__building=building,
        source_assignment__status=Assignment.Status.CHECKED_IN,
    )
    if manager:
        decision_cards = [
            queue_card("Booking approvals", decisions[0], "bi-calendar-check"),
            queue_card("Allocation proposals", decisions[3], "bi-clipboard-check"),
            card("Transfer reviews", work["transfers"]["url"], "bi-arrow-left-right",
                 transfers.filter(status=TransferRequest.Status.PENDING).count()),
            queue_card("Deadline extensions", work["extensions"], "bi-clock"),
            queue_card("Checkout requests", work["checkout"], "bi-box-arrow-right"),
        ]
        actions = []
        if AllocationPolicy.can_initiate_allocation(actor, building):
            actions.append(card("Allocate accommodation", allocation_url, "bi-person-plus"))
        if context["can_manage_periods"]:
            actions.append(card("Manage booking periods", reverse("bookings:staff_booking_period_list", args=[building.pk]), "bi-calendar"))
        actions.extend([
            card("Review bookings", decisions[0]["url"], "bi-clipboard-check"),
            card("Manage building", reverse("accommodation:building-detail", args=[building.pk]), "bi-building"),
            card("Open reception", reception_url, "bi-door-open"),
        ])
        followup = [
            queue_card("Overdue arrivals", work["overdue"], "bi-clock"),
            card("Transfers awaiting completion", work["transfers"]["url"], "bi-arrow-left-right",
                 transfers.filter(status=TransferRequest.Status.APPROVED).count()),
            card("Upcoming review deadlines", decisions[0]["url"], "bi-calendar-event",
                 BookingRequest.objects.filter(room__floor__building=building, closed_at__isnull=True,
                     status=BOOKING_QUEUE_STATUSES["review"],
                     expires_at__gt=timezone.now(), expires_at__lte=timezone.now() + timedelta(days=1)).count()),
            queue_card("Eligibility reviews", work["eligibility"], "bi-person-check"),
        ]
    else:
        decision_cards = []
        actions = [
            card("Check in student", reception_link("arrivals"), "bi-door-open"),
            card("Process checkout", reception_link("departures"), "bi-box-arrow-right"),
        ]
        if AllocationPolicy.can_initiate_allocation(actor, building):
            actions.append(card("Prepare allocation", allocation_url, "bi-clipboard"))
        actions.extend([
            card("View residents", reverse("assignments:assignment-list", query={"status": Assignment.Status.CHECKED_IN}), "bi-people"),
            card("Browse inventory", reverse("accommodation:bed-list"), "bi-grid"),
        ])
        followup = [
            queue_card("Overdue arrivals", work["overdue"], "bi-clock"),
            card("Transfers awaiting completion", work["transfers"]["url"], "bi-arrow-left-right",
                 transfers.filter(status=TransferRequest.Status.APPROVED).count()),
            queue_card("Allocation preparation", decisions[2], "bi-clipboard"),
            queue_card("Reservations awaiting arrival", work["arrivals"], "bi-calendar-check"),
        ]
        context["primary_action"] = ("Open reception", reception_url, "bi-door-open")
    return {
        "decision_cards": decision_cards, "quick_actions": actions, "followup_cards": followup,
        "pending_approvals": sum(item["count"] for item in decision_cards),
        "reception_url": reception_url, "reception_counts": counts,
        "arrivals_url": reception_link("arrivals", today=True),
        "departures_url": reception_link("departures", today=True),
        "desk": desk, "desk_rows": list((departures if desk == "departures" else arrivals)[:PREVIEW_LIMIT]),
    }
