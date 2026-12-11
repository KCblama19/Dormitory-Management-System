from django.utils import timezone

from apps.assignments.models import Assignment, TransferRequest
from apps.assignments.services.assignment_service import _campus_local_date, _last_check_in_date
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


def transfer_action_state(transfer, action):
    pending = transfer.status == TransferRequest.Status.PENDING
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
