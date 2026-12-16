from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from apps.assignments.models import TransferBatch, TransferRequest
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_service import TransferService, _lock_transfer_contexts
from apps.core.db.locking import get_locked_instance, lock_rows
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies.actor import current_actor
from apps.core.policies.transfer_policy import TransferPolicy


MAX_TRANSFER_PARTICIPANTS = 50


def batch_review_state(batch, transfers):
    """Capture the exact batch and child records shown on a decision page."""
    return [
        str(batch.pk), batch.updated_at.isoformat(), batch.status, batch.move_date.isoformat(), batch.reason,
        sorted([
            str(transfer.pk), transfer.updated_at.isoformat(), str(transfer.source_assignment_id),
            str(transfer.destination_bed_id), transfer.status,
        ] for transfer in transfers),
    ]


def _prepare_batch(actor, selection, *, reason, move_date, authorize_placement, placement_academic_year):
    if not TransferPolicy.can_start_bulk_transfer(actor):
        raise PermissionDenied("You do not have permission to start an administrative transfer.")
    if not 2 <= len(selection) <= MAX_TRANSFER_PARTICIPANTS:
        raise ValidationError(f"Select 2 to {MAX_TRANSFER_PARTICIPANTS} different source assignments.")
    if len(set(selection.values())) != len(selection):
        raise ValidationError("Choose a different destination bed for each student.")
    pairs = _lock_transfer_contexts(selection)
    if len({source.student_id for source, _ in pairs}) != len(pairs):
        raise ValidationError("Each student may appear only once in a transfer batch.")

    # Validate the proposed roommates as well as the commitments already
    # in each room. Final authorization rechecks inventory as it writes.
    destination_room_genders = defaultdict(set)
    plans = {}
    now = timezone.now()
    for source, bed in pairs:
        if not TransferPolicy.can_request_transfer(actor, source=source, destination_building=bed.building):
            raise PermissionDenied("Your building scope must cover every selected transfer.")
        TransferService._validate_approval_date(source, bed, move_date, now)
        plan, _ = TransferService._validate_new_locked(
            actor=actor, source=source, destination=bed, reason=reason,
            requested_move_date=move_date, authorize_placement=authorize_placement,
            placement_academic_year=placement_academic_year,
        )
        destination_room_genders[bed.room_id].add(source.student.gender.code)
        plans[str(source.pk)] = plan
    if any(len(genders) > 1 for genders in destination_room_genders.values()):
        raise ValidationError("Choose destination rooms that are compatible with all proposed roommates.")
    return pairs, plans


def _record_decision(batch, actor, status):
    batch.status = status
    batch.decided_by = actor
    batch.decided_at = timezone.now()
    return AssignmentService._save_workflow_request(
        batch, update_fields=["status", "decided_by", "decided_at"],
    )


class TransferBatchService:
    @staticmethod
    @transaction.atomic
    def review(*, actor, selection, reason, move_date, authorize_placement=False, placement_academic_year=None):
        """Validate the exact proposed mapping, without creating pending transfers."""
        _, plans = _prepare_batch(
            current_actor(actor), selection, reason=reason, move_date=move_date,
            authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
        )
        return plans

    @staticmethod
    @transaction.atomic
    def submit(*, actor, selection, method, reason, move_date, reviewed_plans,
               authorize=False, authorize_placement=False, placement_academic_year=None):
        """Save a pending proposal or authorize the exact reviewed batch atomically."""
        actor = current_actor(actor)
        pairs, plans = _prepare_batch(
            actor, selection, reason=reason, move_date=move_date,
            authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
        )
        if reviewed_plans != plans:
            raise ConflictError("The institutional placement changed. Review all transfers again.")
        if authorize:
            for source, bed in pairs:
                TransferService._require_approval_access(actor, source, bed)
        batch = AssignmentService._save_workflow_request(TransferBatch(
            method=method, reason=reason.strip(), move_date=move_date, initiated_by=actor,
        ))
        transfers = [
            TransferService._request_locked(
                actor=actor, source=source, destination=bed, reason=reason, requested_move_date=move_date,
                authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
                reviewed_plan=plans[str(source.pk)], batch=batch,
            )
            for source, bed in pairs
        ]
        if authorize:
            for transfer, (source, bed) in zip(transfers, pairs, strict=True):
                TransferService._approve_locked(
                    actor=actor, transfer=transfer, source=source, destination=bed,
                    approved_move_date=move_date,
                )
            _record_decision(batch, actor, TransferBatch.Status.APPROVED)
        return batch

    @staticmethod
    @transaction.atomic
    def decide(*, actor, batch_id, reviewed, approve):
        """Approve or reject all pending members using one deterministic lock set."""
        try:
            batch_ref = TransferBatch.objects.get(pk=batch_id)
        except TransferBatch.DoesNotExist as exc:
            raise NotFoundError("The transfer batch could not be found.") from exc
        reference = list(batch_ref.transfers.order_by("source_assignment_id"))
        if len(reference) < 2 or batch_ref.status != TransferBatch.Status.PENDING:
            raise ConflictError("This transfer batch is no longer pending.")

        pairs = _lock_transfer_contexts({
            transfer.source_assignment_id: transfer.destination_bed_id for transfer in reference
        })
        lock_rows(TransferRequest, [transfer.pk for transfer in reference], mode="exclusive")
        batch = get_locked_instance(TransferBatch, batch_id)
        transfers = list(batch.transfers.order_by("source_assignment_id"))
        if (
            batch.status != TransferBatch.Status.PENDING
            or batch_review_state(batch, transfers) != reviewed
            or batch_review_state(batch_ref, reference) != reviewed
            or any(transfer.status != TransferRequest.Status.PENDING for transfer in transfers)
        ):
            raise ConflictError("The batch changed. Review all transfers again.")

        actor = current_actor(actor)
        for source, bed in pairs:
            TransferService._require_approval_access(actor, source, bed)
        for transfer, (source, bed) in zip(transfers, pairs, strict=True):
            if approve:
                TransferService._approve_locked(
                    actor=actor, transfer=transfer, source=source, destination=bed,
                    approved_move_date=batch.move_date,
                )
            else:
                TransferService._reject_locked(actor=actor, transfer=transfer, source=source, destination=bed)
        return _record_decision(
            batch, actor, TransferBatch.Status.APPROVED if approve else TransferBatch.Status.REJECTED,
        )
