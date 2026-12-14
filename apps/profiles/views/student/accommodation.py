from zoneinfo import ZoneInfo

from django.db.models import Exists
from django.urls import reverse
from django.utils import timezone

from apps.assignments.lifecycle import accommodation_entry_actions, transfer_actions
from apps.assignments.models import Assignment, CheckoutRequest, TransferRequest
from apps.assignments.selectors import assignments_visible_to, visible_source_transfers
from apps.assignments.services.commitment_queries import student_allocation_commitments
from apps.assignments.views.allocation_choices import allocation_candidates
from apps.bookings.selectors import discover_rooms, student_bookings
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.profiles.student.models.student_models import Student


def profile_accommodation(actor, student, placement):
    assignments = assignments_visible_to(actor).filter(student=student)
    assignment = assignments.filter(
        status__in=(Assignment.Status.CHECKED_IN, Assignment.Status.RESERVED),
    ).order_by("status", "-expected_check_in", "pk").first()
    if assignment and not AssignmentPolicy.can_view_assignment(actor, assignment):
        assignment = None
    admin = AssignmentPolicy.is_global_admin(actor)
    actions = []
    if assignment:
        actions = assignment_links(actor, assignment)
    elif placement:
        actions = accommodation_entry_links(actor, student, placement)

    return {
        "record": assignment,
        "actions": actions,
        "history_url": reverse(
            "assignments:assignment-list", query={"scope": "all", **({"student": student.pk} if admin else {})},
        ),
    }


def assignment_links(actor, assignment):
    args = [assignment.pk]
    detail = reverse("assignments:assignment-detail", args=args)
    links = [("View reservation" if assignment.status == Assignment.Status.RESERVED else "View current accommodation", detail)]
    pending_checkout = assignment.checkout_requests.filter(status=CheckoutRequest.Status.PENDING).first()
    open_transfers = assignment.transfer_requests.filter(status__in=TransferRequest.OPEN_STATUSES)
    transfer = visible_source_transfers(open_transfers, actor).select_related(
        "destination_bed__room__floor__building",
        "destination_assignment__student", "destination_assignment__bed__room__floor__building__campus",
    ).order_by("-created_at", "pk").first()
    allowed = accommodation_entry_actions(
        actor, assignment, has_open_transfer=transfer is not None or open_transfers.exists(),
        pending_checkout=pending_checkout,
    )
    if transfer:
        links.append(("View transfer", f"{detail}#transfer-{transfer.pk}"))
        transfer_args = [assignment.pk, transfer.pk]
        workflow = transfer_actions(actor, transfer)
        if workflow["decide"]:
            links.append(("Review transfer", reverse("assignments:transfer-decide", args=transfer_args)))
        elif workflow["complete"]:
            links.append(("Complete transfer", reverse("assignments:transfer-complete", args=transfer_args)))
        elif transfer.cancellation_requested_at and workflow["cancel"]:
            links.append(("Review cancellation", reverse("assignments:transfer-cancel", args=transfer_args)))
        elif workflow["request_cancellation"]:
            links.append(("Request transfer cancellation", reverse("assignments:transfer-cancellation-request", args=transfer_args)))
    if allowed["check_in"]:
        links.append(("Check in", reverse("assignments:assignment-check-in", args=args)))
    if allowed["request_transfer"]:
        links.append(("Request transfer", reverse("assignments:transfer-request", args=args)))
    if allowed["request_checkout"]:
        links.append(("Request checkout", reverse("assignments:checkout-request", args=args)))
    if allowed["decide_checkout"]:
        links.append(("Review checkout", reverse("assignments:checkout-decide", args=[*args, pending_checkout.pk])))
    return links


def accommodation_entry_links(actor, student, placement):
    building = placement.building
    now = timezone.now()
    day = timezone.localdate(now, ZoneInfo(building.campus.timezone))
    if AllocationPolicy.can_initiate_allocation(actor, building):
        if (
            building.is_active and building.campus.is_active and building.campus.university.is_active
            and allocation_candidates(building, day).filter(pk=student.pk).exists()
        ):
            return [("Allocate accommodation", reverse("assignments:allocation-new", query={
                "student": student.pk, "building_id": building.pk,
                "expected_check_in": day.isoformat(), "q": student.student_id,
            }))]
    elif BookingPolicy.is_student_account(actor) and actor.is_claimed and student.user_id == actor.pk:
        active = student_bookings(actor, include_invitations=True).filter(closed_at__isnull=True).first()
        if active:
            return [("View booking", reverse("bookings:student_booking_detail", args=[active.pk]))]
        free_to_apply = Student.objects.filter(
            *(~Exists(query) for query in student_allocation_commitments(student_id=student.pk)),
            pk=student.pk,
        ).exists()
        if free_to_apply and discover_rooms(students=[student], check_in=day, now=now).exists():
            return [("Find accommodation", reverse("bookings:student_booking_create", query={
                "stage": "discover", "building_id": building.pk, "planned_check_in": day.isoformat(),
            }))]
    return []
