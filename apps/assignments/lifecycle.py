from django.utils import timezone

from apps.assignments.models import Assignment, TransferRequest
from apps.assignments.services.assignment_service import _campus_local_date, _last_check_in_date
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.core.policies.transfer_policy import TransferPolicy


def is_ordinary_reservation(assignment):
    return assignment.status == Assignment.Status.RESERVED and not assignment.transfer_request_id


def local_date(assignment):
    return _campus_local_date(assignment.bed.room.floor.building.campus, timezone.now())


def within_grace(assignment):
    return local_date(assignment) <= _last_check_in_date(assignment)


def review_clear(assignment):
    return assignment.review_status not in (
        Assignment.ReviewStatus.PENDING, Assignment.ReviewStatus.REJECTED,
    )


def eligible_for_arrival(assignment):
    student = assignment.student
    return (
        review_clear(assignment)
        and student.admission_status == student.AdmissionStatus.ACCEPTED
        and student.eligibility_status == student.EligibilityStatus.ELIGIBLE
    )


def accommodation_entry_actions(actor, assignment, *, has_open_transfer, pending_checkout):
    """Expose only the lifecycle entry points available from the current state."""
    occupied = assignment.status == Assignment.Status.CHECKED_IN
    return {
        "check_in": (
            is_ordinary_reservation(assignment) and within_grace(assignment)
            and eligible_for_arrival(assignment) and AssignmentPolicy.can_check_in(actor, assignment)
        ),
        "request_checkout": (
            occupied and pending_checkout is None and AssignmentPolicy.can_request_checkout(actor, assignment)
        ),
        "decide_checkout": (
            pending_checkout is not None and AssignmentPolicy.can_resolve_checkout_request(actor, pending_checkout)
        ),
        "request_transfer": (
            occupied and not has_open_transfer and eligible_for_arrival(assignment)
            and TransferPolicy.can_request_transfer(
                actor, source=assignment, destination_building=assignment.bed.building,
            )
        ),
        "authorize_transfer": (
            occupied and not has_open_transfer and eligible_for_arrival(assignment)
            and TransferPolicy.can_approve_transfer(
                actor, source=assignment, destination_building=assignment.bed.building,
            )
        ),
    }


def transfer_action_state(transfer, action):
    pending = transfer.status == TransferRequest.Status.PENDING
    if pending and transfer.batch_id:
        return False
    approved = transfer.status == TransferRequest.Status.APPROVED
    cancellation_requested = transfer.cancellation_requested_at is not None
    if action == "cancel":
        return pending or approved
    if action == "request_cancellation":
        return (pending or approved) and not cancellation_requested
    source = transfer.source_assignment
    if source.status != Assignment.Status.CHECKED_IN or cancellation_requested:
        return False
    if action == "decide":
        return pending
    destination = getattr(transfer, "destination_assignment", None)
    return (
        approved
        and destination is not None
        and destination.status == Assignment.Status.RESERVED
        and eligible_for_arrival(source)
        and eligible_for_arrival(destination)
        and within_grace(destination)
    )


def transfer_actions(actor, transfer):
    policy_kwargs = {
        "source": transfer.source_assignment,
        "destination_building": transfer.destination_bed.room.floor.building,
    }
    return {
        action: policy(actor, **policy_kwargs) and transfer_action_state(transfer, action)
        for action, policy in (
            ("decide", TransferPolicy.can_approve_transfer),
            ("complete", TransferPolicy.can_complete_transfer),
            ("request_cancellation", TransferPolicy.can_request_transfer_cancellation),
            ("cancel", TransferPolicy.can_cancel_transfer),
        )
    }
