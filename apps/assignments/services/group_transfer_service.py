from django.db import transaction
from django.utils import timezone

from apps.core.audit.services import record
from apps.notifications.services import publish

from apps.assignments.models import TransferBatch, TransferConsent, TransferRequest
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_batch_service import (
    consent_digest, consent_review_state, lock_batch_selection, notify_batch_review, require_roommate_roster,
)
from apps.assignments.services.transfer_service import TransferService
from apps.bookings.models.roommates_models import RoommateGroup
from apps.core.db.locking import get_locked_instance, lock_rows
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies.actor import current_actor
from apps.core.policies.transfer_policy import TransferPolicy


def _validate_student_pairs(batch_day, reason, pairs):
    now = timezone.now()
    plans = {}
    for source, bed in pairs:
        if source.student.user is None or not TransferPolicy.is_student_account(source.student.user):
            raise ConflictError("A roommate no longer has an active student account.")
        TransferService._validate_approval_date(source, bed, batch_day, now)
        # Each signed invitation is for the participating student's own
        # transfer. Only the unanimous consent path writes those requests.
        plan, _ = TransferService._validate_new_locked(
            actor=source.student.user, source=source, destination=bed, reason=reason,
            requested_move_date=batch_day, authorize_placement=False, placement_academic_year=None,
        )
        plans[str(source.pk)] = plan
    if len({source.student.gender.code for source, _ in pairs}) != 1:
        raise ValidationError("Choose a room whose sharing policy fits the entire group.")
    return plans


def _lock_proposed_group(actor, group_id, selection):
    if not TransferPolicy.is_student_account(actor):
        raise PermissionDenied("Only the roommate group's student organizer may request consent.")
    if not RoommateGroup.objects.filter(pk=group_id, organizer__user=actor).exists():
        raise NotFoundError("The roommate group could not be found.")
    pairs = lock_batch_selection(selection, TransferBatch.Kind.GROUP)
    group = get_locked_instance(RoommateGroup, group_id, mode="shared")
    if group.organizer.user_id != actor.pk or not TransferPolicy.is_student_account(current_actor(actor)):
        raise PermissionDenied("Only the roommate group's organizer may request consent.")
    require_roommate_roster(group, pairs, group.organizer_id)
    return group, pairs


class StudentGroupTransferService:
    @staticmethod
    @transaction.atomic
    def review(*, actor, group_id, selection, reason, move_date, kind=TransferBatch.Kind.GROUP,
               authorize_placement=False, placement_academic_year=None):
        if kind != TransferBatch.Kind.GROUP or authorize_placement or placement_academic_year:
            raise PermissionDenied("Student group transfers require an existing building authorization.")
        _, pairs = _lock_proposed_group(current_actor(actor), group_id, selection)
        return _validate_student_pairs(move_date, reason, pairs)

    @staticmethod
    @transaction.atomic
    def submit(*, actor, group_id, selection, method, reason, move_date, reviewed_plans,
               kind=TransferBatch.Kind.GROUP, authorize=False, authorize_placement=False, placement_academic_year=None):
        if kind != TransferBatch.Kind.GROUP or authorize or authorize_placement or placement_academic_year:
            raise PermissionDenied("Student group transfers require roommate consent and authorized review.")
        actor = current_actor(actor)
        group, pairs = _lock_proposed_group(actor, group_id, selection)
        actor = current_actor(actor, lock=True)
        if not TransferPolicy.is_student_account(actor):
            raise PermissionDenied("Only the roommate group's student organizer may request consent.")
        if _validate_student_pairs(move_date, reason, pairs) != reviewed_plans:
            raise ConflictError("The group transfer changed. Review the exact destinations again.")
        # A repeated confirmation for the same plan reopens the same
        # invitations without creating an accommodation commitment.
        awaiting = TransferBatch.objects.filter(
            roommate_group=group, status=TransferBatch.Status.AWAITING_CONSENT,
            initiated_by=actor, move_date=move_date, method=method, reason=reason.strip(),
        ).prefetch_related("consents")
        for existing in awaiting:
            if dict((consent.source_id, consent.bed_id) for consent in existing.consents.all()) == selection:
                return existing
        batch = AssignmentService._save_workflow_request(TransferBatch(
            kind=TransferBatch.Kind.GROUP, roommate_group=group, status=TransferBatch.Status.AWAITING_CONSENT,
            method=method, reason=reason.strip(), move_date=move_date, initiated_by=actor,
        ))
        TransferConsent.objects.bulk_create([
            TransferConsent(batch=batch, source=source, bed=bed) for source, bed in pairs
        ])
        record("transfer.group_submitted", batch, actor=actor, context={"count": len(pairs)})
        publish("group_transfer_invited", target=batch.pk, recipients=[source.student.user_id for source, _ in pairs])
        return batch

    @staticmethod
    @transaction.atomic
    def respond(*, actor, batch_id, reviewed, decision):
        actor = current_actor(actor)
        if not TransferPolicy.is_student_account(actor):
            raise PermissionDenied("Only a participating student may respond to a group invitation.")
        try:
            reference = TransferBatch.objects.get(pk=batch_id, roommate_group__isnull=False)
        except TransferBatch.DoesNotExist as exc:
            raise NotFoundError("The group transfer could not be found.") from exc
        if not reference.consents.filter(source__student__user=actor).exists():
            raise NotFoundError("The group transfer could not be found.")
        if reference.status not in (TransferBatch.Status.AWAITING_CONSENT, TransferBatch.Status.PENDING):
            raise ConflictError("The group has closed consent or recorded its decision.")
        initial = list(reference.consents.order_by("source_id"))
        pairs = lock_batch_selection({consent.source_id: consent.bed_id for consent in initial}, reference.kind)
        group = get_locked_instance(RoommateGroup, reference.roommate_group_id, mode="shared")
        transfers = list(reference.transfers.order_by("source_assignment_id"))
        lock_rows(TransferRequest, [transfer.pk for transfer in transfers], mode="exclusive")
        batch = get_locked_instance(TransferBatch, batch_id)
        consents = list(batch.consents.select_for_update(of=("self",)).order_by("source_id"))
        if (
            batch.status not in (TransferBatch.Status.AWAITING_CONSENT, TransferBatch.Status.PENDING)
            or consent_review_state(batch, consents) != reviewed
            or consent_review_state(reference, initial) != reviewed
        ):
            raise ConflictError("The group transfer changed. Reopen it before responding.")

        actor = current_actor(actor, lock=True)
        if not TransferPolicy.is_student_account(actor):
            raise PermissionDenied("Only an active student may respond to a group invitation.")
        own_sources = {source.pk for source, _ in pairs if source.student.user_id == actor.pk}
        own = next((consent for consent in consents if consent.source_id in own_sources), None)
        if own is None:
            raise PermissionDenied("You may only respond for your own stay.")

        if own.status == TransferConsent.Status.PENDING and decision in ("accept", "decline"):
            status = TransferConsent.Status.ACCEPTED if decision == "accept" else TransferConsent.Status.DECLINED
        elif own.status == TransferConsent.Status.ACCEPTED and decision == "withdraw":
            status = TransferConsent.Status.WITHDRAWN
        else:
            raise ConflictError("This consent response is no longer available.")
        own.status = status
        own.responded_at = timezone.now()
        if status == TransferConsent.Status.ACCEPTED:
            own.review_digest = consent_digest(reviewed)
        AssignmentService._save_workflow_request(own, update_fields=["status", "responded_at", "review_digest"])

        record("transfer.group_consent", batch, actor=actor, new={"accepted": decision == "accept"})
        publish("group_transfer_response", target=batch.pk, recipients=[batch.initiated_by_id],
                occurrence=f"{own.pk}:{status}")
        if status != TransferConsent.Status.ACCEPTED:
            transfers = list(batch.transfers.order_by("source_assignment_id"))
            if any(transfer.status != TransferRequest.Status.PENDING for transfer in transfers):
                raise ConflictError("The group has already been authorized. Use your individual transfer actions.")
            if transfers:
                for transfer, (source, bed) in zip(transfers, pairs, strict=True):
                    TransferService._cancel_locked(
                        actor=actor, transfer=transfer, source=source, destination=bed,
                        reason="A roommate withdrew before group approval.",
                    )
            batch.status = TransferBatch.Status.CONSENT_CLOSED
            return AssignmentService._save_workflow_request(batch, update_fields=["status"])

        if group.organizer.user_id != batch.initiated_by_id:
            raise ConflictError("The roommate group's organizer changed. Start a new group review.")
        require_roommate_roster(group, pairs, group.organizer_id)
        if all(consent.status == TransferConsent.Status.ACCEPTED for consent in consents):
            if any(consent.review_digest != own.review_digest for consent in consents):
                raise ConflictError("The plan changed after a roommate consented. Close this request and start a new review.")
            plans = _validate_student_pairs(batch.move_date, batch.reason, pairs)
            for source, bed in pairs:
                TransferService._request_locked(
                    actor=source.student.user, source=source, destination=bed, reason=batch.reason,
                    requested_move_date=batch.move_date, authorize_placement=False, placement_academic_year=None,
                    batch=batch, reviewed_plan=plans[str(source.pk)],
                )
            batch.status = TransferBatch.Status.PENDING
            notify_batch_review(batch, pairs, actor)
            AssignmentService._save_workflow_request(batch, update_fields=["status"])
        return batch
