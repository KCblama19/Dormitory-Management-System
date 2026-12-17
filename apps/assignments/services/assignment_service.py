from datetime import timedelta, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# DJANGO EXCEPTIONS
from django.core.exceptions import (
    ImproperlyConfigured,
    ObjectDoesNotExist,
    ValidationError as DjangoValidationError,
)

# TimeZone and db
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.audit.services import record
from apps.notifications.services import Audience, notify_operations, publish

# MODELS IMPORT
from apps.assignments.models import (
    Assignment, 
    AssignmentExtension,
    CheckoutRequest,
    TransferRequest
)

# CORE AND APPLICATION EXCEPTIONS
from apps.core.db.locking import get_locked_instance, lock_instance, lock_rows
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)

# POLICIES
from apps.core.policies.actor import current_actor
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.assignments.services.housing_validation import (
    require_building_authorization, validate_housing_bed, validate_housing_student,
)


def _campus_local_date(campus, instant):
    """Convert an aware timestamp to the university's calendar date."""
    zone_name = getattr(campus, "timezone", None)

    if not isinstance(zone_name, str) or not zone_name.strip():
        raise ImproperlyConfigured(
            f"{campus.name} must have a configured IANA timezone."
        )

    try:
        campus_zone = ZoneInfo(zone_name.strip())
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ImproperlyConfigured(
            f"{campus.name} Campus timezone {zone_name!r} is invalid."
        ) from exc

    return timezone.localdate(instant, campus_zone)


def _last_check_in_date(assignment):
    """Return the last calendar date on which check-in is permitted."""
    return assignment.check_in_deadline + timedelta(
        days=assignment.grace_period_days,
    )


def notify_resident(event, assignment, *, occurrence=None):
    publish(event, target=assignment.pk, recipients=[assignment.student.user_id], occurrence=occurrence)


def notify_arrival(event, assignment):
    deadline = assignment.check_in_deadline
    notify_resident(event, assignment, occurrence=deadline)
    notify_operations(event, target=assignment.pk, building=assignment.bed.room.floor.building,
                      audience=Audience.OPERATIONS, occurrence=deadline)


class AssignmentService:
    """Manage the reservation lifecycle for allocation-origin assignments."""

    @classmethod
    def _get_locked_assignment(cls, assignment_id):
        assignment_id = Assignment._meta.pk.to_python(assignment_id)
        return cls.lock_assignments([assignment_id])[assignment_id]

    @staticmethod
    def lock_assignments(assignment_ids):
        """Lock all students and accommodation paths by tier before assignment rows."""
        assignments = Assignment.objects.select_related(
            "student",
            "bed__room__floor__building__campus__university",
        )

        def lock_path(assignment):
            bed = assignment.bed
            room = bed.room
            floor = room.floor
            building = floor.building
            campus = building.campus

            return (
                assignment.student,
                campus.university,
                campus,
                building,
                floor,
                room,
                bed,
            )

        try:
            references = assignments.in_bulk(assignment_ids)
            paths = {pk: lock_path(references[pk]) for pk in assignment_ids}

            # The accommodation services take exclusive locks when
            # changing these resources. Assignment operations only read them.
            for tier in zip(*paths.values(), strict=True):
                lock_rows(type(tier[0]), (resource.pk for resource in tier), mode="shared")
            lock_rows(Assignment, assignment_ids)
            current = assignments.in_bulk(assignment_ids)
        except (ObjectDoesNotExist, KeyError) as exc:
            raise NotFoundError(
                "The assignment or its accommodation could not be found."
            ) from exc

        if {pk: lock_path(assignment) for pk, assignment in current.items()} != paths:
            raise ConflictError(
                "The assignment's student or accommodation changed. Please retry."
            )

        return current

    @staticmethod
    def _require_allocation_reservation(assignment):
        if assignment.status != Assignment.Status.RESERVED:
            raise ConflictError("The assignment must be reserved.")

        if assignment.transfer_request_id is not None:
            raise ConflictError(
                "Complete or cancel this reservation through its transfer request."
            )

    @staticmethod
    def _save_assignment(assignment, *, fields):
        try:
            with transaction.atomic():
                assignment.full_clean()
                assignment.save(update_fields=[*fields, "updated_at"])
        except DjangoValidationError as exc:
            raise ValidationError(" ".join(exc.messages)) from exc
        except IntegrityError as exc:
            raise ConflictError(
                "The assignment transition conflicts with an existing record."
            ) from exc

        return assignment

    @classmethod
    @transaction.atomic
    def cancel_reservation(cls, *, actor, assignment, reason):
        """Cancel a reservation and record who cancelled it and why."""
        assignment = cls._get_locked_assignment(assignment.pk)

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_cancel_reservation(actor, assignment):
            raise PermissionDenied(
                "You do not have permission to cancel this reservation."
            )

        cls._require_allocation_reservation(assignment)

        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("A cancellation reason is required.")

        assignment.status = Assignment.Status.CANCELLED
        assignment.cancelled_at = timezone.now()
        assignment.cancelled_by = actor
        assignment.cancellation_reason = reason.strip()
        record("assignment.reservation_cancelled", assignment, actor=actor, building=assignment.bed.room.floor.building, context={"reason_recorded": bool(reason)})
        notify_resident("reservation_cancelled", assignment)

        return cls._save_assignment(
            assignment,
            fields=[
                "status",
                "cancelled_at",
                "cancelled_by",
                "cancellation_reason",
            ],
        )

    @classmethod
    @transaction.atomic
    def check_in(cls, *, actor, assignment, approve_early=False):
        """Check in a student, recording explicit early approval when needed."""
        assignment = cls._get_locked_assignment(assignment.pk)

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_check_in(actor, assignment):
            raise PermissionDenied(
                "You do not have permission to check in this student."
            )

        # Take the timestamp after locking. A call that waited across
        # midnight must use the new campus-local date.
        now = timezone.now()
        day = cls.arrival_date(assignment, now=now)
        is_early = day < assignment.expected_check_in

        if is_early:
            if approve_early is not True:
                raise ValidationError("Early check-in requires explicit approval.")

            if not AssignmentPolicy.can_approve_early_check_in(actor, assignment):
                raise PermissionDenied(
                    "You do not have permission to approve early check-in."
                )

        cls.validate_arrival_mapping(assignment, day=day)
        assignment.status = Assignment.Status.CHECKED_IN
        assignment.actual_check_in = now
        assignment.early_check_in_approved_by = actor if is_early else None
        record("assignment.checked_in", assignment, actor=actor, building=assignment.bed.room.floor.building)
        notify_resident("checked_in", assignment)

        return cls._save_assignment(
            assignment,
            fields=["status", "actual_check_in", "early_check_in_approved_by"],
        )

    @classmethod
    def arrival_date(cls, assignment, *, now):
        """Return the campus-local check-in date for an open ordinary reservation."""
        cls._require_allocation_reservation(assignment)
        day = _campus_local_date(assignment.bed.room.floor.building.campus, now)
        if day > _last_check_in_date(assignment):
            raise ConflictError("The check-in deadline and grace period have passed.")
        return day

    @staticmethod
    def validate_arrival_mapping(assignment, *, day):
        """Validate the student and the exact reserved bed on the campus-local day."""
        bed = assignment.bed
        building = bed.room.floor.building
        student = assignment.student
        validate_housing_student(student, assignment)
        require_building_authorization(student, building, day)
        member = assignment.allocation_member
        if (
            member is None or member.student_id != student.pk or member.assigned_bed_id != bed.pk
            or member.allocation_request.building_id != building.pk or member.status != member.Status.ALLOCATED
        ):
            raise ConflictError("The reservation no longer matches its allocation. Review the allocation before check-in.")
        validate_housing_bed(student, bed, reservation=assignment)
        
    @classmethod
    @transaction.atomic
    def process_reservation_deadline(cls, *, assignment_id):
        """Apply one overdue or expiration transition for the scheduler."""
        assignment = cls._get_locked_assignment(assignment_id)

        if (
            assignment.status != Assignment.Status.RESERVED
            or assignment.transfer_request_id is not None
        ):
            return None

        # Check the clock and deadline after locking. A check-in or
        # extension approval may have completed while this call waited.
        now = timezone.now()
        campus = assignment.bed.room.floor.building.campus
        local_date = _campus_local_date(campus, now)

        if local_date > _last_check_in_date(assignment):
            assignment.status = Assignment.Status.EXPIRED
            assignment.expired_at = now
            cls._save_assignment(
                assignment,
                fields=["status", "expired_at"],
            )
            record("assignment.reservation_expired", assignment, actor=None, building=assignment.bed.room.floor.building)
            notify_resident("reservation_expired", assignment)
            return "expired"

        if (
            local_date > assignment.check_in_deadline
            and assignment.overdue_at is None
        ):
            assignment.overdue_at = now
            cls._save_assignment(assignment, fields=["overdue_at"])
            notify_arrival("arrival_overdue", assignment)
            return "overdue"

        if 0 <= (assignment.check_in_deadline - local_date).days <= 2:
            notify_arrival("arrival_due", assignment)
        return None

    @classmethod
    @transaction.atomic
    def process_departure_reminder(cls, *, assignment_id):
        assignment = cls._get_locked_assignment(assignment_id)
        if assignment.status != Assignment.Status.CHECKED_IN or not assignment.expected_check_out:
            return
        building = assignment.bed.room.floor.building
        local_date = _campus_local_date(building.campus, timezone.now())
        remaining = (assignment.expected_check_out - local_date).days
        if remaining <= 2:
            event = "departure_due" if remaining >= 0 else "departure_overdue"
            notify_operations(event, target=assignment.pk, building=building, audience=Audience.OPERATIONS,
                              occurrence=assignment.expected_check_out)
    
    @classmethod
    def _get_extension_local_date(cls, assignment, now):
        """Return the local date while the reservation can still be extended."""
        cls._require_allocation_reservation(assignment)

        campus = assignment.bed.room.floor.building.campus
        local_date = _campus_local_date(campus, now)

        if local_date > _last_check_in_date(assignment):
            raise ConflictError(
                "The reservation's check-in deadline and grace period have passed."
            )

        return local_date

    @staticmethod
    def _save_workflow_request(request, *, update_fields=None):
        try:
            with transaction.atomic():
                request.full_clean()
                if update_fields is None:
                    request.save(force_insert=True)
                else:
                    request.save(update_fields=[*update_fields, "updated_at"])
        except DjangoValidationError as exc:
            raise ValidationError(" ".join(exc.messages)) from exc
        except IntegrityError as exc:
            raise ConflictError(
                "The request conflicts with an existing record."
            ) from exc

        return request

    @classmethod
    @transaction.atomic
    def request_extension(
        cls,
        *,
        actor,
        assignment,
        requested_check_in_deadline,
        reason="",
    ):
        """Request a later check-in deadline for the student's reservation."""
        assignment = cls._get_locked_assignment(assignment.pk)

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_request_extension(actor, assignment):
            raise PermissionDenied(
                "You can only request an extension for your own assignment."
            )

        cls._get_extension_local_date(assignment, timezone.now())

        if (
            not isinstance(requested_check_in_deadline, date)
            or isinstance(requested_check_in_deadline, datetime)
        ):
            raise ValidationError("Supply a calendar date for the requested deadline.")

        if requested_check_in_deadline <= assignment.check_in_deadline:
            raise ValidationError(
                "The requested deadline must be later than the current deadline."
            )

        if not isinstance(reason, str):
            raise ValidationError("The extension reason must be text.")

        if assignment.extensions.filter(
            status=AssignmentExtension.Status.PENDING,
        ).exists():
            raise ConflictError("This assignment already has a pending extension.")

        request = cls._save_workflow_request(
            AssignmentExtension(
                assignment=assignment,
                requested_check_in_deadline=requested_check_in_deadline,
                reason=reason.strip(),
            )
        )
        record("assignment.extension_requested", request, actor=actor, building=assignment.bed.room.floor.building, context={"assignment_id": assignment.pk})
        notify_operations("extension_review", target=assignment.pk, building=assignment.bed.room.floor.building,
                          occurrence=request.pk)
        return request

    @classmethod
    @transaction.atomic
    def decide_extension(cls, *, actor, extension, approve, decision_note=""):
        """Approve or reject a pending extension and record the decision."""
        try:
            assignment_id = AssignmentExtension.objects.values_list(
                "assignment_id",
                flat=True,
            ).get(pk=extension.pk)

            # Lock the assignment first so this decision serializes with
            # check-in, cancellation, and the no-show expiration command.
            assignment = cls._get_locked_assignment(assignment_id)
            extension = get_locked_instance(
                AssignmentExtension,
                extension.pk,
                mode="exclusive",
            )
        except AssignmentExtension.DoesNotExist as exc:
            raise NotFoundError("The extension request could not be found.") from exc

        if extension.assignment_id != assignment.pk:
            raise ConflictError(
                "The extension's assignment changed. Please retry."
            )

        extension.assignment = assignment

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_decide_extension(actor, extension):
            raise PermissionDenied(
                "You do not have permission to decide this extension."
            )

        if extension.status != AssignmentExtension.Status.PENDING:
            raise ConflictError("This extension has already been decided.")

        if not isinstance(approve, bool):
            raise ValidationError("The decision must specify approval or rejection.")

        if not isinstance(decision_note, str):
            raise ValidationError("The decision note must be text.")

        now = timezone.now()

        if approve:
            local_date = cls._get_extension_local_date(assignment, now)
            requested_deadline = extension.requested_check_in_deadline

            if requested_deadline <= assignment.check_in_deadline:
                raise ConflictError(
                    "The requested deadline is no longer later than "
                    "the assignment's current deadline."
                )

            assignment.check_in_deadline = requested_deadline
            fields = ["check_in_deadline"]

            # A deadline on or after today brings the reservation out
            # of overdue status. It can become overdue again later.
            if local_date <= requested_deadline and assignment.overdue_at is not None:
                assignment.overdue_at = None
                fields.append("overdue_at")

            cls._save_assignment(assignment, fields=fields)
            extension.status = AssignmentExtension.Status.APPROVED
        else:
            extension.status = AssignmentExtension.Status.REJECTED

        extension.decided_by = actor
        extension.decided_at = now
        extension.decision_note = decision_note.strip()
        record("assignment.extension_decided", extension, actor=actor, building=assignment.bed.room.floor.building, new={"approved": approve})
        notify_resident("extension_approved" if approve else "extension_rejected", assignment,
                        occurrence=extension.pk)

        return cls._save_workflow_request(
            extension,
            update_fields=["status", "decided_by", "decided_at", "decision_note"],
        )
        
    @classmethod
    @transaction.atomic
    def request_checkout(
        cls,
        *,
        actor,
        assignment,
        requested_checkout_date,
        reason="",
    ):
        """Submit a checkout request for the student's occupied assignment."""
        assignment = cls._get_locked_assignment(assignment.pk)

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_request_checkout(actor, assignment):
            raise PermissionDenied(
                "You can only request checkout for your own assignment."
            )

        if assignment.status != Assignment.Status.CHECKED_IN:
            raise ConflictError("Checkout requires a checked-in assignment.")

        if (
            not isinstance(requested_checkout_date, date)
            or isinstance(requested_checkout_date, datetime)
        ):
            raise ValidationError("Supply a calendar date for the requested checkout.")

        if not isinstance(reason, str):
            raise ValidationError("The checkout reason must be text.")

        if assignment.checkout_requests.filter(
            status=CheckoutRequest.Status.PENDING,
        ).exists():
            raise ConflictError("This assignment already has a pending checkout request.")

        request = cls._save_workflow_request(
            CheckoutRequest(
                assignment=assignment,
                requested_checkout_date=requested_checkout_date,
                reason=reason.strip(),
            )
        )
        record("assignment.checkout_requested", request, actor=actor, building=assignment.bed.room.floor.building, context={"assignment_id": assignment.pk})
        notify_operations("checkout_review", target=assignment.pk, building=assignment.bed.room.floor.building,
                          occurrence=request.pk)
        return request

    @classmethod
    @transaction.atomic
    def resolve_checkout_request(
        cls,
        *,
        actor,
        checkout_request,
        approve,
        departure_confirmed=False,
        decision_note="",
    ):
        """Resolve a checkout request and release the bed on approval."""
        request_id = checkout_request.pk

        try:
            assignment_id = CheckoutRequest.objects.values_list(
                "assignment_id",
                flat=True,
            ).get(pk=request_id)

            # Lock the assignment first so the decision uses fresh
            # occupancy state and shares the transfer workflow's lock order.
            assignment = cls._get_locked_assignment(assignment_id)
            checkout_request = get_locked_instance(
                CheckoutRequest,
                request_id,
                mode="exclusive",
            )
        except CheckoutRequest.DoesNotExist as exc:
            raise NotFoundError("The checkout request could not be found.") from exc

        if checkout_request.assignment_id != assignment.pk:
            raise ConflictError("The checkout request's assignment changed. Please retry.")

        checkout_request.assignment = assignment

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_resolve_checkout_request(actor, checkout_request):
            raise PermissionDenied(
                "You do not have permission to resolve this checkout request."
            )

        if checkout_request.status != CheckoutRequest.Status.PENDING:
            raise ConflictError("This checkout request has already been resolved.")

        if not isinstance(approve, bool):
            raise ValidationError("The decision must specify approval or rejection.")

        if not isinstance(decision_note, str):
            raise ValidationError("The decision note must be text.")

        now = timezone.now()
        decision_fields = ["status", "decided_by", "decided_at", "decision_note"]

        if approve:
            if not AssignmentPolicy.can_complete_checkout(actor, assignment):
                raise PermissionDenied("You do not have permission to complete checkout.")

            if assignment.status != Assignment.Status.CHECKED_IN:
                raise ConflictError("Checkout requires a checked-in assignment.")

            if departure_confirmed is not True:
                raise ValidationError("Confirm physical departure before approving checkout.")

            cls._require_no_open_transfer(assignment)

            assignment.status = Assignment.Status.CHECKED_OUT
            assignment.actual_check_out = now
            cls._save_assignment(
                assignment,
                fields=["status", "actual_check_out"],
            )

            checkout_request.status = CheckoutRequest.Status.APPROVED
            checkout_request.departure_verified_at = now
            decision_fields.append("departure_verified_at")
        else:
            checkout_request.status = CheckoutRequest.Status.REJECTED

        checkout_request.decided_by = actor
        checkout_request.decided_at = now
        checkout_request.decision_note = decision_note.strip()
        record("assignment.checkout_decided", checkout_request, actor=actor, building=assignment.bed.room.floor.building, new={"approved": approve})
        notify_resident("checkout_approved" if approve else "checkout_rejected", assignment,
                        occurrence=checkout_request.pk)

        return cls._save_workflow_request(
            checkout_request,
            update_fields=decision_fields,
        )
        
    @staticmethod
    @transaction.atomic
    def flag_eligibility_review(*, student):
        """
        Flag the student's active commitments for review.

        Call this from the authorized student service, in the same
        transaction as a change that requires eligibility reassessment.
        """
        try:
            # Serialize with assignment operations for this student.
            lock_instance(student, mode="exclusive")
        except type(student).DoesNotExist as exc:
            raise NotFoundError("The student could not be found.") from exc

        return (
            Assignment.objects.filter(
                student_id=student.pk,
                status__in=[
                    Assignment.Status.RESERVED,
                    Assignment.Status.CHECKED_IN,
                ],
            )
            .exclude(review_status=Assignment.ReviewStatus.PENDING)
            .update(
                review_status=Assignment.ReviewStatus.PENDING,
                reviewed_by=None,
                reviewed_at=None,
                updated_at=timezone.now(),
            )
        )

    @classmethod
    @transaction.atomic
    def decide_eligibility_review(cls, *, actor, assignment, approve):
        """Record the decision on an active assignment's pending review."""
        assignment = cls._get_locked_assignment(assignment.pk)

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_review_eligibility(actor, assignment):
            raise PermissionDenied(
                "You do not have permission to decide this eligibility review."
            )

        if assignment.status not in {
            Assignment.Status.RESERVED,
            Assignment.Status.CHECKED_IN,
        }:
            raise ConflictError("Eligibility review requires an active assignment.")

        if assignment.review_status != Assignment.ReviewStatus.PENDING:
            raise ConflictError("This assignment has no pending eligibility review.")

        if not isinstance(approve, bool):
            raise ValidationError("The decision must specify approval or rejection.")

        assignment.review_status = (
            Assignment.ReviewStatus.APPROVED
            if approve
            else Assignment.ReviewStatus.REJECTED
        )
        assignment.reviewed_by = actor
        assignment.reviewed_at = timezone.now()
        record("assignment.eligibility_decided", assignment, actor=actor,
               building=assignment.bed.room.floor.building, new={"approved": approve})

        return cls._save_assignment(
            assignment,
            fields=["review_status", "reviewed_by", "reviewed_at"],
        )
        
    @staticmethod
    def _require_no_open_transfer(assignment):
        """Prevent independent release while a transfer still claims a destination."""
        if TransferRequest.objects.filter(
            source_assignment_id=assignment.pk,
            status__in=TransferRequest.OPEN_STATUSES,
        ).exists():
            raise ConflictError(
                "Resolve the open transfer before releasing the assigned bed."
            )

    @classmethod
    @transaction.atomic
    def terminate_assignment(
        cls,
        *,
        actor,
        assignment,
        reason,
        departure_confirmed=False,
    ):
        """Administratively end a checked-in assignment after departure."""
        assignment = cls._get_locked_assignment(assignment.pk)

        actor = current_actor(actor, lock=True)
        if not AssignmentPolicy.can_terminate_assignment(actor, assignment):
            raise PermissionDenied(
                "You do not have permission to terminate this assignment."
            )

        if assignment.status != Assignment.Status.CHECKED_IN:
            raise ConflictError("Termination requires a checked-in assignment.")

        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("A termination reason is required.")

        if departure_confirmed is not True:
            raise ValidationError(
                "Confirm physical departure before terminating this assignment."
            )

        cls._require_no_open_transfer(assignment)

        assignment.status = Assignment.Status.TERMINATED
        assignment.terminated_by = actor
        assignment.terminated_at = timezone.now()
        assignment.termination_reason = reason.strip()
        record("assignment.ended", assignment, actor=actor, building=assignment.bed.room.floor.building)
        notify_resident("assignment_ended", assignment)

        return cls._save_assignment(
            assignment,
            fields=[
                "status",
                "terminated_by",
                "terminated_at",
                "termination_reason",
            ],
        )
