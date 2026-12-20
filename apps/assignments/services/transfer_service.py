from datetime import date, datetime

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.audit.services import record
from apps.notifications.services import Audience, notify_operations

# DJANGO EXCEPTIONS
from django.core.exceptions import (
    ObjectDoesNotExist,
    ValidationError as DjangoValidationError,
)

# MODELS AND hELPERS
from apps.accommodations.models import Bed
from apps.assignments.models import Assignment, TransferRequest
from apps.profiles.models import Student
from apps.assignments.services.assignment_service import (
    AssignmentService,
    _campus_local_date,
    notify_arrival,
    notify_resident,
    _last_check_in_date,
)

# SERVICES
from apps.assignments.services.commitment_queries import active_housing_assignments
from apps.assignments.services.housing_validation import (
    require_building_authorization, validate_housing_bed, validate_housing_student,
)
from apps.assignments.services.transfer_placement import (
    apply_transfer_placement, prepare_transfer_placement, revalidate_transfer_placement,
)

# APPLICATION DB LOCKING 
from apps.core.db.locking import get_locked_instance, lock_rows

# APPLICATION EXCEPTIONS
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)

# APPLICATION POLICIES
from apps.core.policies.actor import current_actor
from apps.core.policies.transfer_policy import TransferPolicy
from apps.core.policies.assignment_policy import AssignmentPolicy


def _bed_path(bed):
    room = bed.room
    floor = room.floor
    building = floor.building
    campus = building.campus
    return campus.university, campus, building, floor, room, bed


def _lock_transfer_context(*, source_id, destination_bed_id):
    return _lock_transfer_contexts({source_id: destination_bed_id})[0]


def _lock_transfer_contexts(selection):
    """Lock every transfer resource by tier before processing any participant."""
    sources = Assignment.objects.select_related(
        "student__user", "student__gender",
        "bed__room__floor__building__campus__university",
    )
    beds = Bed.objects.select_related("room__floor__building__campus__university")

    def load_pairs():
        source_rows = sources.in_bulk(selection)
        bed_rows = beds.in_bulk(selection.values())
        return [(source_rows[source_id], bed_rows[bed_id]) for source_id, bed_id in selection.items()]

    def paths(pairs):
        return [path for source, bed in pairs for path in (_bed_path(source.bed), _bed_path(bed))]

    try:
        pairs = load_pairs()
        student_ids = [source.student_id for source, _ in pairs]
        accommodation_paths = paths(pairs)
        lock_rows(Student, student_ids, mode="exclusive")

        # Room locks serialize destination checks across beds in the
        # same room, including checks against current room occupants.
        for level, resources in enumerate(zip(*accommodation_paths, strict=True)):
            lock_rows(
                type(resources[0]),
                [resource.pk for resource in resources],
                mode="exclusive" if level == 4 else "shared",
            )

        lock_rows(Assignment, selection, mode="exclusive")
        pairs = load_pairs()
    except (ObjectDoesNotExist, KeyError) as exc:
        raise NotFoundError(
            "The source assignment or destination bed could not be found."
        ) from exc

    if (
        [source.student_id for source, _ in pairs] != student_ids
        or paths(pairs) != accommodation_paths
    ):
        raise ConflictError("The transfer's accommodation changed. Please retry.")

    return pairs

def _get_locked_transfer(transfer_id):
    """Lock the source, both accommodation paths, and the transfer."""
    try:
        reference = TransferRequest.objects.get(pk=transfer_id)
        source, destination = _lock_transfer_context(
            source_id=reference.source_assignment_id,
            destination_bed_id=reference.destination_bed_id,
        )
        transfer = get_locked_instance(
            TransferRequest,
            transfer_id,
            mode="exclusive",
        )
    except TransferRequest.DoesNotExist as exc:
        raise NotFoundError("The transfer request could not be found.") from exc

    if (
        transfer.source_assignment_id != source.pk
        or transfer.destination_bed_id != destination.pk
    ):
        raise ConflictError(
            "The transfer's source or destination changed. Please retry."
        )

    return transfer, source, destination

def _get_locked_destination_reservation(transfer, source, destination):
    try:
        reservation = Assignment.objects.select_for_update(
            of=("self",),
        ).get(transfer_request_id=transfer.pk)
    except Assignment.DoesNotExist as exc:
        raise ConflictError(
            "The approved transfer has no destination reservation."
        ) from exc

    if (
        reservation.student_id != source.student_id
        or reservation.bed_id != destination.pk
        or reservation.status != Assignment.Status.RESERVED
    ):
        raise ConflictError(
            "The destination reservation no longer matches this transfer."
        )

    return reservation

def _validate_destination(source, destination, *, destination_reservation=None):
    """Validate the exact locked bed and permitted housing commitments."""
    if source.status != Assignment.Status.CHECKED_IN:
        raise ConflictError("A transfer requires a checked-in source assignment.")
    if source.bed_id == destination.pk:
        raise ValidationError("Choose a destination other than the current bed.")

    validate_housing_student(source.student, source)
    assignments = active_housing_assignments().filter(student_id=source.student_id).exclude(pk=source.pk)
    if destination_reservation is not None:
        assignments = assignments.exclude(pk=destination_reservation.pk)
    if assignments.exists():
        raise ConflictError("The student already has another active assignment.")
    validate_housing_bed(source.student, destination, reservation=destination_reservation)


def _validate_move_date(move_date, *, local_date):
    if not isinstance(move_date, date) or isinstance(move_date, datetime):
        raise ValidationError("Supply a calendar date for the move.")

    if move_date < local_date:
        raise ValidationError("The move date cannot be in the past.")


def _notify_transfer_review(transfer, source, destination, actor):
    building = source.bed.room.floor.building
    audience = Audience.MANAGERS if destination.building.pk == building.pk else Audience.ADMIN
    notify_operations("transfer_review", target=source.pk, building=building, audience=audience,
                      occurrence=transfer.pk, exclude=actor.pk)


class TransferService:
    @staticmethod
    @transaction.atomic
    def request_transfer(
        *,
        actor,
        source_assignment,
        destination_bed,
        reason,
        requested_move_date=None,
        authorize_placement=False,
        placement_academic_year=None,
    ):
        source, destination = _lock_transfer_context(
            source_id=source_assignment.pk,
            destination_bed_id=destination_bed.pk,
        )
        actor = current_actor(actor, lock=True)
        transfer = TransferService._request_locked(
            actor=actor, source=source, destination=destination,
            reason=reason, requested_move_date=requested_move_date,
            authorize_placement=authorize_placement, placement_academic_year=placement_academic_year,
        )
        record("transfer.requested", transfer, actor=actor, building=source.bed.room.floor.building, context={
            "assignment_id": source.pk, "destination_bed_id": destination.pk, "reason_recorded": True,
        })
        notify_resident("transfer_requested", source, occurrence=transfer.pk)
        _notify_transfer_review(transfer, source, destination, actor)
        return transfer

    @staticmethod
    def _request_locked(*, actor, source, destination, reason, requested_move_date,
                        authorize_placement, placement_academic_year, reviewed_plan=None, batch=None):
        plan, year = TransferService._validate_new_locked(
            actor=actor, source=source, destination=destination, reason=reason,
            requested_move_date=requested_move_date, authorize_placement=authorize_placement,
            placement_academic_year=placement_academic_year,
        )
        if reviewed_plan is not None and reviewed_plan != plan:
            raise ConflictError("The institutional placement changed. Review the transfer again.")
        return AssignmentService._save_workflow_request(
            TransferRequest(
                source_assignment=source,
                destination_bed=destination,
                initiated_by=actor,
                transfer_reason=reason.strip(),
                requested_move_date=requested_move_date,
                placement_plan=plan,
                placement_academic_year=year,
                batch=batch,
            )
        )

    @staticmethod
    def _validate_new_locked(*, actor, source, destination, reason, requested_move_date,
                             authorize_placement, placement_academic_year):
        _, campus, building, _, _, _ = _bed_path(destination)

        if not TransferPolicy.can_request_transfer(
            actor, source=source, destination_building=building,
        ):
            raise PermissionDenied("You do not have permission to request this transfer.")
        
        source_campus = source.bed.room.floor.building.campus

        if not source_campus.is_active:
            raise ConflictError(
                "A transfer cannot be requested from an inactive campus."
            )
            
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("A transfer reason is required.")

        now = timezone.now()
        local_today = _campus_local_date(campus, now)
        cross_building = building.pk != source.bed.room.floor.building_id
        if requested_move_date is not None or cross_building or TransferPolicy.is_student_account(actor):
            _validate_move_date(requested_move_date, local_date=local_today)

        if TransferRequest.objects.filter(status__in=TransferRequest.OPEN_STATUSES).filter(
            Q(source_assignment_id=source.pk) | Q(destination_bed_id=destination.pk)
        ).exists():
            raise ConflictError("The source or destination already has an open transfer.")

        _validate_destination(source, destination)
        plan = {}
        year = None
        if cross_building:
            plan, year = prepare_transfer_placement(
                source, destination, requested_move_date,
                source_today=_campus_local_date(source_campus, now),
                confirmed=authorize_placement is True, year=placement_academic_year, reason=reason.strip(),
            )
        else:
            require_building_authorization(source.student, building, requested_move_date or local_today)

        return plan, year

    @staticmethod
    def _require_approval_access(actor, source, destination):
        _, _, building, _, _, _ = _bed_path(destination)
        if not TransferPolicy.can_approve_transfer(actor, source=source, destination_building=building):
            raise PermissionDenied("You do not have permission to authorize this transfer.")

    @staticmethod
    @transaction.atomic
    def review_authorized_transfer(*, actor, source_assignment, destination_bed, reason, requested_move_date,
                                   authorize_placement=False, placement_academic_year=None):
        """Validate a direct transfer for review without saving a request or reservation."""
        source, destination = _lock_transfer_context(
            source_id=source_assignment.pk, destination_bed_id=destination_bed.pk,
        )
        actor = current_actor(actor)
        TransferService._require_approval_access(actor, source, destination)
        TransferService._validate_approval_date(source, destination, requested_move_date, timezone.now())
        return TransferService._validate_new_locked(
            actor=actor, source=source, destination=destination, reason=reason,
            requested_move_date=requested_move_date, authorize_placement=authorize_placement,
            placement_academic_year=placement_academic_year,
        )

    @staticmethod
    @transaction.atomic
    def approve_transfer(*, actor, transfer_request, approved_move_date):
        transfer, source, destination = _get_locked_transfer(transfer_request.pk)
        TransferService._require_individual_decision(transfer)
        return TransferService._approve_locked(
            actor=current_actor(actor, lock=True), transfer=transfer, source=source,
            destination=destination, approved_move_date=approved_move_date,
        )

    @staticmethod
    @transaction.atomic
    def authorize_transfer(*, actor, source_assignment, destination_bed, reason, requested_move_date,
                           authorize_placement=False, placement_academic_year=None, reviewed_plan=None):
        """Initiate and approve one exact transfer under the same resource locks."""
        source, destination = _lock_transfer_context(
            source_id=source_assignment.pk, destination_bed_id=destination_bed.pk,
        )
        actor = current_actor(actor, lock=True)
        TransferService._require_approval_access(actor, source, destination)
        transfer = TransferService._request_locked(
            actor=actor, source=source, destination=destination, reason=reason,
            requested_move_date=requested_move_date, authorize_placement=authorize_placement,
            placement_academic_year=placement_academic_year, reviewed_plan=reviewed_plan,
        )
        return TransferService._approve_locked(
            actor=actor, transfer=transfer, source=source, destination=destination,
            approved_move_date=requested_move_date,
        )

    @staticmethod
    def _validate_approval_date(source, destination, day, now):
        _, campus, _, _, _, _ = _bed_path(destination)
        _validate_move_date(day, local_date=_campus_local_date(campus, now))
        if source.expected_check_out and day >= source.expected_check_out:
            raise ValidationError("The move date must be before the planned checkout date.")

    @staticmethod
    def _approve_locked(*, actor, transfer, source, destination, approved_move_date):
        _, _, building, _, _, _ = _bed_path(destination)
        TransferService._require_approval_access(actor, source, destination)
        if transfer.status != TransferRequest.Status.PENDING:
            raise ConflictError("Only a pending transfer can be approved.")
        
        if transfer.cancellation_requested_at is not None:
            raise ConflictError("Process the pending transfer cancellation first.")

        now = timezone.now()
        TransferService._validate_approval_date(source, destination, approved_move_date, now)

        _validate_destination(source, destination)
        if transfer.placement_plan:
            revalidate_transfer_placement(transfer, source, destination, approved_move_date)
        else:
            require_building_authorization(source.student, building, approved_move_date)

        transfer.status = TransferRequest.Status.APPROVED
        transfer.approved_move_date = approved_move_date
        transfer.decided_by = actor
        transfer.decided_at = now

        AssignmentService._save_workflow_request(
            transfer,
            update_fields=["status", "approved_move_date", "decided_by", "decided_at"],
        )

        reservation = Assignment(
            student=source.student,
            bed=destination,
            transfer_request=transfer,
            status=Assignment.Status.RESERVED,
            expected_check_in=approved_move_date,
            expected_check_out=source.expected_check_out,
            check_in_deadline=approved_move_date,
            grace_period_days=source.grace_period_days,
            reserved_at=now,
        )

        try:
            with transaction.atomic():
                reservation.full_clean()
                reservation.save(force_insert=True)
        except DjangoValidationError as exc:
            raise ValidationError(" ".join(exc.messages)) from exc
        except IntegrityError as exc:
            raise ConflictError("The destination bed could not be reserved.") from exc

        record("transfer.approved", transfer, actor=actor, building=source.bed.room.floor.building)
        notify_resident("transfer_approved", source, occurrence=transfer.pk)
        return transfer

    @staticmethod
    @transaction.atomic
    def complete_transfer(
        *,
        actor,
        transfer_request,
        move_confirmed=False,
        approve_early=False,
    ):
        """Complete a verified physical move between the two assignments."""
        transfer, source, destination = _get_locked_transfer(transfer_request.pk)
        _, campus, building, _, _, _ = _bed_path(destination)

        actor = current_actor(actor, lock=True)
        if not TransferPolicy.can_complete_transfer(
            actor,
            source=source,
            destination_building=building,
        ):
            raise PermissionDenied(
                "You do not have permission to complete this transfer."
            )

        if transfer.status != TransferRequest.Status.APPROVED:
            raise ConflictError("Only an approved transfer can be completed.")
        
        if transfer.cancellation_requested_at is not None:
            raise ConflictError("Process the pending transfer cancellation first.")
        
        if move_confirmed is not True:
            raise ValidationError(
                "Confirm that the student has vacated the source and "
                "moved into the destination."
            )

        destination_assignment = _get_locked_destination_reservation(transfer, source, destination)
        if destination_assignment.expected_check_in != transfer.approved_move_date:
            raise ConflictError("The destination arrival date no longer matches the approved transfer. Review the reservation.")
        validate_housing_student(source.student, destination_assignment)

        # Use a fresh timestamp after acquiring the locks. The grace
        # period includes the entire final day in the configured timezone.
        now = timezone.now()
        local_date = _campus_local_date(campus, now)

        if local_date > _last_check_in_date(destination_assignment):
            raise ConflictError("The destination reservation's grace period has ended.")

        is_early = local_date < destination_assignment.expected_check_in

        if is_early:
            if approve_early is not True:
                raise ValidationError("An early move requires explicit approval.")

            destination_assignment.bed = destination
            if not AssignmentPolicy.can_approve_early_check_in(
                actor,
                destination_assignment,
            ):
                raise PermissionDenied("You do not have permission to approve an early move.")

        _validate_destination(source, destination, destination_reservation=destination_assignment)
        if transfer.placement_plan:
            source_campus = source.bed.room.floor.building.campus
            if (
                transfer.placement_plan["change"] and source_campus.pk != campus.pk
                and _campus_local_date(source_campus, now) != local_date
            ):
                raise ConflictError(
                    "The campuses are on different calendar dates. Complete this placement change "
                    "when the local dates agree, within the approved arrival window."
                )
            reviewed = revalidate_transfer_placement(
                transfer, source, destination, local_date, reservation=destination_assignment,
            )
            apply_transfer_placement(transfer, destination, reviewed, actor, local_date)
        else:
            require_building_authorization(source.student, building, local_date)

        # Close the source first so the student never has two checked-in
        # assignments. A failure later in the transaction restores it.
        source.status = Assignment.Status.CHECKED_OUT
        source.actual_check_out = now
        AssignmentService._save_assignment(
            source,
            fields=["status", "actual_check_out"],
        )

        destination_assignment.status = Assignment.Status.CHECKED_IN
        destination_assignment.actual_check_in = now
        destination_assignment.early_check_in_approved_by = actor if is_early else None
        AssignmentService._save_assignment(
            destination_assignment,
            fields=["status", "actual_check_in", "early_check_in_approved_by"],
        )

        transfer.status = TransferRequest.Status.COMPLETED
        transfer.completed_by = actor
        transfer.completed_at = now
        record("transfer.completed", transfer, actor=actor, building=source.bed.room.floor.building, context={"destination_assignment_id": destination_assignment.pk})
        notify_resident("transfer_completed", destination_assignment, occurrence=transfer.pk)
        return AssignmentService._save_workflow_request(
            transfer,
            update_fields=["status", "completed_by", "completed_at"],
        )
        
    @staticmethod
    @transaction.atomic
    def reject_transfer(*, actor, transfer_request):
        """Reject a pending transfer before a destination is reserved."""
        transfer, source, destination = _get_locked_transfer(transfer_request.pk)
        TransferService._require_individual_decision(transfer)
        return TransferService._reject_locked(actor=current_actor(actor, lock=True), transfer=transfer,
                                              source=source, destination=destination)

    @staticmethod
    def _reject_locked(*, actor, transfer, source, destination):
        TransferService._require_approval_access(actor, source, destination)
        if transfer.status != TransferRequest.Status.PENDING:
            raise ConflictError("Only a pending transfer can be rejected.")

        if transfer.cancellation_requested_at is not None:
            raise ConflictError("Process the pending transfer cancellation first.")

        transfer.status = TransferRequest.Status.REJECTED
        transfer.decided_by = actor
        transfer.decided_at = timezone.now()
        record("transfer.rejected", transfer, actor=actor, building=source.bed.room.floor.building)
        notify_resident("transfer_rejected", source, occurrence=transfer.pk)

        return AssignmentService._save_workflow_request(
            transfer,
            update_fields=["status", "decided_by", "decided_at"],
        )

    @staticmethod
    def _require_individual_decision(transfer):
        if transfer.batch_id and transfer.status == TransferRequest.Status.PENDING:
            raise ConflictError("Review pending transfers from their batch.")

    @staticmethod
    @transaction.atomic
    def request_transfer_cancellation(*, actor, transfer_request, reason):
        """Record a student's request for staff to cancel a same-building move."""
        transfer, source, destination = _get_locked_transfer(transfer_request.pk)
        building = destination.room.floor.building

        actor = current_actor(actor, lock=True)
        if not TransferPolicy.can_request_transfer_cancellation(
            actor, source=source, destination_building=building,
        ):
            raise PermissionDenied(
                "You can only request cancellation of your own same-building transfer."
            )

        if transfer.status not in TransferRequest.OPEN_STATUSES:
            raise ConflictError("Only an open transfer can be cancelled.")
        TransferService._require_individual_decision(transfer)

        if transfer.cancellation_requested_at is not None:
            raise ConflictError("A cancellation has already been requested.")

        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("A cancellation reason is required.")

        transfer.cancellation_requested_by = actor
        transfer.cancellation_requested_at = timezone.now()
        transfer.cancellation_reason = reason.strip()
        record("transfer.cancellation_requested", transfer, actor=actor, building=building,
               context={"reason_recorded": True})

        return AssignmentService._save_workflow_request(
            transfer,
            update_fields=[
                "cancellation_requested_by",
                "cancellation_requested_at",
                "cancellation_reason",
            ],
        )

    @staticmethod
    @transaction.atomic
    def cancel_transfer(*, actor, transfer_request, reason=None):
        """Cancel a transfer and release its destination reservation, if any."""
        transfer, source, destination = _get_locked_transfer(transfer_request.pk)
        building = destination.room.floor.building

        actor = current_actor(actor, lock=True)
        if not TransferPolicy.can_cancel_transfer(
            actor, source=source, destination_building=building,
        ):
            raise PermissionDenied("You do not have permission to cancel this transfer.")

        if transfer.status not in TransferRequest.OPEN_STATUSES:
            raise ConflictError("Only an open transfer can be cancelled.")
        TransferService._require_individual_decision(transfer)
        return TransferService._cancel_locked(
            actor=actor, transfer=transfer, source=source, destination=destination, reason=reason,
        )

    @staticmethod
    def _cancel_locked(*, actor, transfer, source, destination, reason):
        # Preserve the student's reason when staff processes their request.
        if transfer.cancellation_requested_at is not None:
            reason = transfer.cancellation_reason

        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("A cancellation reason is required.")

        reason = reason.strip()
        now = timezone.now()

        if transfer.status == TransferRequest.Status.APPROVED:
            reservation = _get_locked_destination_reservation(
                transfer, source, destination,
            )
            reservation.status = Assignment.Status.CANCELLED
            reservation.cancelled_by = actor
            reservation.cancelled_at = now
            reservation.cancellation_reason = reason

            AssignmentService._save_assignment(
                reservation,
                fields=["status", "cancelled_by", "cancelled_at", "cancellation_reason"],
            )

        transfer.status = TransferRequest.Status.CANCELLED
        transfer.cancelled_by = actor
        transfer.cancelled_at = now
        transfer.cancellation_reason = reason
        record("transfer.cancelled", transfer, actor=actor, building=source.bed.room.floor.building)
        notify_resident("transfer_cancelled", source, occurrence=transfer.pk)

        return AssignmentService._save_workflow_request(
            transfer,
            update_fields=["status", "cancelled_by", "cancelled_at", "cancellation_reason"],
        )

    @staticmethod
    @transaction.atomic
    def process_transfer_deadline(*, transfer_id):
        """Mark the destination overdue or expire it with the transfer."""
        transfer, source, destination = _get_locked_transfer(transfer_id)

        if transfer.status != TransferRequest.Status.APPROVED:
            return None

        reservation = _get_locked_destination_reservation(
            transfer, source, destination,
        )
        _, campus, _, _, _, _ = _bed_path(destination)
        now = timezone.now()
        local_date = _campus_local_date(campus, now)

        if local_date > _last_check_in_date(reservation):
            reservation.status = Assignment.Status.EXPIRED
            reservation.expired_at = now
            AssignmentService._save_assignment(
                reservation,
                fields=["status", "expired_at"],
            )

            transfer.status = TransferRequest.Status.EXPIRED
            AssignmentService._save_workflow_request(
                transfer,
                update_fields=["status"],
            )
            record("transfer.reservation_expired", transfer, actor=None, building=reservation.bed.room.floor.building, context={"assignment_id": reservation.pk})
            notify_resident("reservation_expired", reservation)
            return "expired"

        if (
            local_date > reservation.check_in_deadline
            and reservation.overdue_at is None
        ):
            reservation.overdue_at = now
            AssignmentService._save_assignment(
                reservation,
                fields=["overdue_at"],
            )
            notify_arrival("arrival_overdue", reservation)
            return "overdue"

        if 0 <= (reservation.check_in_deadline - local_date).days <= 2:
            notify_arrival("arrival_due", reservation)
        return None
