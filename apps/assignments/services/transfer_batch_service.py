from collections import defaultdict
from hashlib import sha256
import json

from django.db import transaction
from django.utils import timezone

from apps.core.audit.services import record
from apps.notifications.services import Audience, notify_operations

from apps.assignments.models import TransferBatch, TransferConsent, TransferRequest
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_service import TransferService, _lock_transfer_contexts
from apps.bookings.models.roommates_models import RoommateGroup
from apps.core.db.locking import get_locked_instance, lock_rows
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies.actor import current_actor
from apps.core.policies.transfer_policy import TransferPolicy


MAX_TRANSFER_PARTICIPANTS = 50


def batch_review_state(batch, transfers):
    """Capture the exact batch and child records shown on a decision page."""
    return [
        str(batch.pk), batch.updated_at.isoformat(), batch.kind, batch.status, batch.move_date.isoformat(), batch.reason,
        sorted([
            str(transfer.pk), transfer.updated_at.isoformat(), str(transfer.source_assignment_id),
            str(transfer.destination_bed_id), transfer.status,
        ] for transfer in transfers),
    ]


def consent_review_state(batch, consents):
    """Bind a participant's decision to the immutable group and bed mapping."""
    return [
        str(batch.pk), str(batch.initiated_by_id), batch.roommate_group_id,
        batch.move_date.isoformat(), batch.reason, batch.method,
        sorted([str(consent.source_id), str(consent.bed_id)] for consent in consents),
    ]


def consent_digest(review):
    return sha256(json.dumps(review, separators=(",", ":")).encode()).hexdigest()


def lock_batch_selection(selection, kind):
    if not 2 <= len(selection) <= MAX_TRANSFER_PARTICIPANTS:
        raise ValidationError(f"Select 2 to {MAX_TRANSFER_PARTICIPANTS} different source assignments.")
    if len(set(selection.values())) != len(selection):
        raise ValidationError("Choose a different destination bed for each student.")
    pairs = _lock_transfer_contexts(selection)
    if len({source.student_id for source, _ in pairs}) != len(pairs):
        raise ValidationError("Each student may appear only once in a transfer batch.")
    if kind == TransferBatch.Kind.GROUP and len({bed.room_id for _, bed in pairs}) != 1:
        raise ValidationError("Choose all roommate destinations in the same room.")
    return pairs


def require_roommate_roster(group, pairs, organizer_id):
    """Recheck membership with the roommate group locked before changing consent."""
    student_ids = {source.student_id for source, _ in pairs}
    if organizer_id != group.organizer_id or organizer_id not in student_ids:
        raise PermissionDenied("Include your own active stay in your roommate group's transfer.")
    current_members = set(group.memberships.values_list("student_id", flat=True))
    if not student_ids <= current_members | {organizer_id}:
        raise ConflictError("The roommate roster changed. Start a new group review.")
    source_buildings = {source.bed.building.pk for source, _ in pairs}
    if len(source_buildings) != 1 or source_buildings != {bed.building.pk for _, bed in pairs}:
        raise PermissionDenied("Student group transfers must stay within your current building.")


def _prepare_batch(actor, selection, *, reason, move_date, authorize_placement, placement_academic_year, kind):
    if not TransferPolicy.can_start_bulk_transfer(actor):
        raise PermissionDenied("You do not have permission to start an administrative transfer.")
    pairs = lock_batch_selection(selection, kind)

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


def notify_batch_review(batch, pairs, actor):
    buildings = {bed.building.pk: bed.building for source, destination in pairs for bed in (source.bed, destination)}
    if len(buildings) == 1:
        notify_operations("transfer_batch_review", target=batch.pk, building=next(iter(buildings.values())),
                          exclude=actor.pk)
    else:
        notify_operations("transfer_batch_review", target=batch.pk, audience=Audience.ADMIN, exclude=actor.pk)


def _record_decision(batch, actor, status):
    batch.status = status
    batch.decided_by = actor
    batch.decided_at = timezone.now()
    record("transfer.batch_decided", batch, actor=actor,
           new={"approved": status == TransferBatch.Status.APPROVED})
    return AssignmentService._save_workflow_request(
        batch, update_fields=["status", "decided_by", "decided_at"],
    )


class TransferBatchService:
    @staticmethod
    @transaction.atomic
    def review(*, actor, selection, reason, move_date, authorize_placement=False,
               placement_academic_year=None, kind=TransferBatch.Kind.BULK):
        """Validate the exact proposed mapping, without creating pending transfers."""
        _, plans = _prepare_batch(
            current_actor(actor), selection, reason=reason, move_date=move_date,
            authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
            kind=kind,
        )
        return plans

    @staticmethod
    @transaction.atomic
    def submit(*, actor, selection, method, reason, move_date, reviewed_plans,
               authorize=False, authorize_placement=False, placement_academic_year=None, kind=TransferBatch.Kind.BULK):
        """Save a pending proposal or authorize the exact reviewed batch atomically."""
        actor = current_actor(actor, lock=True)
        pairs, plans = _prepare_batch(
            actor, selection, reason=reason, move_date=move_date,
            authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
            kind=kind,
        )
        if reviewed_plans != plans:
            raise ConflictError("The institutional placement changed. Review all transfers again.")
        if authorize:
            for source, bed in pairs:
                TransferService._require_approval_access(actor, source, bed)
        batch = AssignmentService._save_workflow_request(TransferBatch(
            method=method, reason=reason.strip(), move_date=move_date, initiated_by=actor, kind=kind,
        ))
        transfers = [
            TransferService._request_locked(
                actor=actor, source=source, destination=bed, reason=reason, requested_move_date=move_date,
                authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
                reviewed_plan=plans[str(source.pk)], batch=batch,
            )
            for source, bed in pairs
        ]
        record("transfer.batch_submitted", batch, actor=actor,
               context={"count": len(transfers), "reason_recorded": bool(reason)})
        if authorize:
            for transfer, (source, bed) in zip(transfers, pairs, strict=True):
                TransferService._approve_locked(
                    actor=actor, transfer=transfer, source=source, destination=bed,
                    approved_move_date=move_date,
                )
            _record_decision(batch, actor, TransferBatch.Status.APPROVED)
        else:
            notify_batch_review(batch, pairs, actor)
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

        pairs = lock_batch_selection({
            transfer.source_assignment_id: transfer.destination_bed_id for transfer in reference
        }, batch_ref.kind)
        group = None
        if batch_ref.roommate_group_id:
            group = get_locked_instance(RoommateGroup, batch_ref.roommate_group_id, mode="shared")
        lock_rows(TransferRequest, [transfer.pk for transfer in reference], mode="exclusive")
        batch = get_locked_instance(TransferBatch, batch_id)
        transfers = list(batch.transfers.order_by("source_assignment_id"))
        if (
            batch.status != TransferBatch.Status.PENDING
            or batch_review_state(batch, transfers) != reviewed
            or batch_review_state(batch_ref, reference) != reviewed
            or any(transfer.status != TransferRequest.Status.PENDING for transfer in transfers)
            or batch.roommate_group_id != batch_ref.roommate_group_id
        ):
            raise ConflictError("The batch changed. Review all transfers again.")

        actor = current_actor(actor, lock=True)
        for source, bed in pairs:
            TransferService._require_approval_access(actor, source, bed)
        if approve and group is not None:
            organizer_source = next(
                (source for source, _ in pairs if source.student.user_id == batch.initiated_by_id), None,
            )
            if organizer_source is None:
                raise ConflictError("The reviewed group no longer contains its organizer.")
            require_roommate_roster(group, pairs, organizer_source.student_id)
            consents = list(batch.consents.order_by("source_id"))
            material = consent_digest(consent_review_state(batch, consents))
            accepted = {
                (consent.source_id, consent.bed_id) for consent in consents
                if consent.status == TransferConsent.Status.ACCEPTED and consent.review_digest == material
            }
            if accepted != {(source.pk, bed.pk) for source, bed in pairs} or len(consents) != len(pairs):
                raise ConflictError("Each roommate must consent to the exact mapping before approval.")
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
