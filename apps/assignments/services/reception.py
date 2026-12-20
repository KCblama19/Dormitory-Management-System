from django.db import transaction
from django.utils import timezone

from apps.assignments.models import Assignment, CheckoutRequest, TransferRequest
from apps.assignments.services.assignment_service import AssignmentService
from apps.core.exceptions import ConflictError, DomainError, PermissionDenied
from apps.core.policies.actor import current_actor
from apps.core.policies.assignment_policy import AssignmentPolicy


# Match the existing operational transfer batch cap.
BATCH_LIMIT = 50


def pending_checkouts():
    return CheckoutRequest.objects.filter(status=CheckoutRequest.Status.PENDING)


def open_transfers():
    return TransferRequest.objects.filter(status__in=TransferRequest.OPEN_STATUSES)


def reviewed_mapping(assignment, checkout=None):
    bed = assignment.bed
    campus = bed.room.floor.building.campus
    return [
        str(assignment.pk), assignment.student_id, assignment.bed_id,
        assignment.updated_at.isoformat(), assignment.status, assignment.review_status,
        assignment.expected_check_in.isoformat(), assignment.check_in_deadline.isoformat(),
        assignment.grace_period_days,
        assignment.expected_check_out.isoformat() if assignment.expected_check_out else None,
        [bed.room_id, bed.room.floor_id, bed.room.floor.building_id, campus.pk, campus.timezone],
        str(checkout.pk) if checkout else None, checkout.updated_at.isoformat() if checkout else None,
        checkout.requested_checkout_date.isoformat() if checkout else None,
    ]


def checkout_blocker(actor, assignment, checkout, *, has_transfer):
    if assignment.status != Assignment.Status.CHECKED_IN:
        return "The assignment is no longer occupied."
    if has_transfer:
        return "Resolve the open transfer before checkout."
    if checkout is None:
        return "Awaiting a student checkout request."
    if not (
        AssignmentPolicy.can_resolve_checkout_request(actor, checkout)
        and AssignmentPolicy.can_complete_checkout(actor, assignment)
    ):
        return "A building manager or global administrator must decide the checkout request."
    return ""


def review_arrival(actor, assignment):
    if not AssignmentPolicy.can_check_in(actor, assignment):
        raise PermissionDenied("You do not have permission to check in this student.")
    day = AssignmentService.arrival_date(assignment, now=timezone.now())
    early = day < assignment.expected_check_in
    if early and not AssignmentPolicy.can_approve_early_check_in(actor, assignment):
        raise PermissionDenied("Early arrival requires an authorized approver.")
    AssignmentService.validate_arrival_mapping(assignment, day=day)
    return early


@transaction.atomic
def confirm_reception(actor, operation, reviewed, *, approve_early):
    """Keep the exact reviewed batch and its lifecycle events in one transaction."""
    if operation not in {"arrival", "departure"}:
        raise ConflictError("Select a valid reception operation.")
    ids = [row[0] for row in reviewed]
    if not 1 <= len(ids) <= BATCH_LIMIT or len(ids) != len(set(ids)):
        raise ConflictError("Select a bounded set of distinct assignments.")
    # UUID objects keep the same type as the keys returned by in_bulk.
    ids = [Assignment._meta.pk.to_python(pk) for pk in ids]
    assignments = AssignmentService.lock_assignments(ids)
    actor = current_actor(actor, lock=True)
    if len({item.student_id for item in assignments.values()}) != len(ids):
        raise ConflictError("Select only one assignment per student.")
    checkouts = {
        item.assignment_id: item for item in pending_checkouts().filter(assignment_id__in=ids)
    } if operation == "departure" else {}

    for pk, mapping in zip(ids, reviewed, strict=True):
        assignment = assignments[pk]
        if not AssignmentPolicy.can_view_assignment(actor, assignment):
            raise PermissionDenied(f"Assignment {pk} is outside your reception scope.")
        try:
            checkout = checkouts.get(pk)
            if reviewed_mapping(assignment, checkout) != mapping:
                raise ConflictError("The assignment or checkout request changed after review.")
            if operation == "arrival":
                AssignmentService.check_in(actor=actor, assignment=assignment, approve_early=approve_early)
            else:
                if checkout:
                    checkout.assignment = assignment
                blocker = checkout_blocker(
                    actor, assignment, checkout,
                    has_transfer=open_transfers().filter(source_assignment=assignment).exists(),
                )
                if blocker:
                    raise ConflictError(blocker)
                AssignmentService.resolve_checkout_request(
                    actor=actor, checkout_request=checkout, approve=True, departure_confirmed=True,
                )
        except DomainError as exc:
            raise ConflictError(f"{assignment.student.full_name} ({pk}) — {exc.message}") from exc
