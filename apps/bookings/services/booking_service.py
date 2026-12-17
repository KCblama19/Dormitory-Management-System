from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ObjectDoesNotExist
from django.db import transaction
from django.utils import timezone

# MODELS
from apps.core.audit.services import record
from apps.accommodations.models import Bed, Floor, Room
from apps.bookings.models.booking_models import (
    BookingHold,
    BookingParticipant,
    BookingRequest,
)
from apps.bookings.models.roommates_models import RoommateGroup
from apps.profiles.student.models.student_models import Student
from apps.assignments.models import AllocationRequest, AllocationRequestMember

# SERVICES AND HELPER METHODS
from apps.assignments.services.allocation_service import (
    AllocationService,
    _lock_allocation_context,
    _require_operational_building,
    _prepare_manual_beds,
    _validate_members,
)
from apps.assignments.services.assignment_service import _campus_local_date
from apps.bookings.services.booking_period_service import require_open_booking_period

# APPLICATION EXCEPTIONS
from apps.core.exceptions import (
    ConflictError,
    NotFoundError, 
    PermissionDenied, 
    ValidationError,
)

# DB LOCKING STRATEGY
from apps.core.db.locking import get_locked_instance

# POLICIES
from apps.core.policies.actor import current_actor
from apps.core.policies.booking_policy import BookingPolicy
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.notifications.services import notify_operations, publish



class BookingService:
    """Create and manage student accommodation applications."""
    
    
    @staticmethod
    @transaction.atomic
    def submit_solo(*, actor, room_id, period_id, planned_check_in, bed_id):
        """Submit a one-student booking and hold one bed in the chosen room."""
        actor = current_actor(actor)
        if not BookingPolicy.is_student_account(actor):
            raise PermissionDenied("Only active student accounts can submit bookings.")

        if not isinstance(planned_check_in, date) or isinstance(
            planned_check_in, datetime
        ):
            raise ValidationError("Planned check-in must be a calendar date.")

        # These reads identify the rows to lock. The locked context and bed
        # selector verify the current accommodation hierarchy.
        try:
            student_id = Student.objects.values_list("pk", flat=True).get(
                user_id=actor.pk,
            )
        except Student.DoesNotExist as exc:
            raise PermissionDenied("A student profile is required to book a room.") from exc

        try:
            building_id = Room.objects.values_list(
                "floor__building_id", flat=True
            ).get(pk=room_id)
        except Room.DoesNotExist as exc:
            raise NotFoundError("The selected room was not found.") from exc

        students, university, campus, building = _lock_allocation_context(
            [student_id], building_id
        )
        student = students[0]
        actor = current_actor(actor, lock=True)
        if not BookingPolicy.is_student_account(actor) or student.user_id != actor.pk:
            raise PermissionDenied("You can only book for your own student profile.")

        _require_operational_building(university, campus, building)
        students_by_gender = _validate_members(
            students,
            campus,
            building,
            planned_check_in,
            allow_partial=False,
        )
        bed = _lock_exact_beds(
            building, room_id, {student.pk: bed_id}, students_by_gender,
        )[student.pk]

        # Check the campus date and booking cutoff after any lock wait.
        submitted_at = timezone.now()
        if planned_check_in < _campus_local_date(campus, submitted_at):
            raise ValidationError("Planned check-in cannot be in the past.")

        period = require_open_booking_period(
            period_id=period_id,
            building_id=building.pk,
            at=submitted_at,
        )

        booking = BookingRequest.objects.create(
            applicant=student,
            room_id=bed.room_id,
            period=period,
            planned_check_in=planned_check_in,
            status=BookingRequest.Status.PENDING_ADMIN_REVIEW,
            submitted_at=submitted_at,
            expires_at=_hold_expires_at(submitted_at),
        )
        participant = BookingParticipant.objects.create(
            booking=booking,
            student=student,
            selected_bed=bed,
        )
        BookingHold.objects.create(
            participant=participant,
            bed=bed,
            acquired_at=submitted_at,
        )
        record("booking.submitted", booking, actor=actor, building=building)
        publish("booking_submitted", target=booking.pk, recipients=[student.user_id])
        notify_operations("booking_review", target=booking.pk, building=building)
        return booking
    
    @staticmethod
    @transaction.atomic
    def approve_solo(
        *,
        actor,
        booking_id,
        check_in_deadline,
        expected_check_out=None,
        grace_period_days=None,
        reviewed_default=None,
        decision_notes="",
        reviewed_beds=None,
    ):
        """Approve a solo booking and convert its hold into a reservation."""
        booking, student, building = _lock_solo_booking(booking_id)
    
        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied(
                "You do not have permission to review bookings for this building."
            )
        
        if booking.roommate_group_id is not None:
            raise ConflictError("Use the group allocation workflow for this booking.")
    
        if booking.status == BookingRequest.Status.APPROVED:
            if booking.closed_at is None:
                raise ConflictError("This legacy approval requires explicit reconciliation.")
            return booking
    
        if booking.closed_at is not None and booking.status in (
            BookingRequest.Status.EXPIRED,
            BookingRequest.Status.INVALIDATED,
        ):
            return booking
    
        if (
            booking.closed_at is not None
            or booking.status != BookingRequest.Status.PENDING_ADMIN_REVIEW
        ):
            raise ConflictError("This booking is no longer pending review.")
    
        now = timezone.now()
        if booking.expires_at <= now:
            return _release_booking(
                booking,
                status=BookingRequest.Status.EXPIRED,
                reason="The booking hold expired.",
                now=now,
            )
    
        if not isinstance(decision_notes, str):
            raise ValidationError("Decision notes must be text.")
    
        campus = building.campus
        _require_operational_building(campus.university, campus, building)
    
        if booking.planned_check_in < _campus_local_date(campus, now):
            return _release_booking(
                booking,
                actor=actor,
                status=BookingRequest.Status.INVALIDATED,
                reason="The planned check-in date has passed.",
                now=now,
            )
    
        try:
            students_by_gender = _validate_members(
                [student],
                campus,
                building,
                booking.planned_check_in,
                allow_partial=False,
                booking_request_id=booking.pk,
            )
        except ValidationError as exc:
            # For a solo application this validation error is an eligibility failure.
            return _release_booking(
                booking,
                actor=actor,
                status=BookingRequest.Status.INVALIDATED,
                reason=exc.message,
                now=now,
            )
    
        try:
            hold = _get_open_solo_hold(booking, student)
        except BookingHold.DoesNotExist as exc:
            raise ConflictError("This booking no longer has an open hold.") from exc
    
        _require_reviewed_holds(booking, {student.pk: hold.bed_id}, reviewed_beds)
        gender = next(iter(students_by_gender))
        AllocationService._fulfill_locked_booking(
            actor=actor,
            booking=booking,
            students=[student],
            campus=campus,
            building=building,
            beds_by_student={student.pk: hold.bed},
            gender=gender,
            now=now,
            check_in_deadline=check_in_deadline,
            expected_check_out=expected_check_out,
            grace_period_days=grace_period_days,
            reviewed_default=reviewed_default,
        )
    
        booking.status = BookingRequest.Status.APPROVED
        booking.decided_by = actor
        booking.decided_at = now
        booking.decision_notes = decision_notes.strip()
        fields = ["status", "decided_by", "decided_at", "decision_notes"]
    
        hold.closed_at = now
        hold.closure_reason = BookingHold.ClosureReason.CONSUMED
        hold.save(update_fields=["closed_at", "closure_reason"])
    
        booking.closed_at = now
        booking.closure_reason = "Reservation created."
        fields.extend(["closed_at", "closure_reason"])
    
        booking.save(update_fields=fields)
        record("booking.approved", booking, actor=actor, building=building)
        _notify_booking(booking, "booking_approved")
        return booking    
    
    @staticmethod
    @transaction.atomic
    def withdraw_solo(*, actor, booking_id, reason=""):
        """Withdraw a pending solo application and release its hold."""
        booking, applicant, _ = _lock_solo_booking(booking_id)

        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_withdraw_booking(actor, applicant):
            raise PermissionDenied("You can only withdraw your own booking.")

        return _close_reviewable_booking(
            booking,
            actor=actor,
            status=BookingRequest.Status.CANCELLED,
            reason=reason,
        )

    @staticmethod
    @transaction.atomic
    def reject_solo(*, actor, booking_id, reason=""):
        """Record a reviewer rejection and release the hold."""
        booking, _, building = _lock_solo_booking(booking_id)

        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied(
                "You do not have permission to review bookings for this building."
            )

        return _close_reviewable_booking(
            booking,
            actor=actor,
            status=BookingRequest.Status.REJECTED,
            reason=reason,
            reviewer=actor,
        )

    @staticmethod
    @transaction.atomic
    def expire_solo(*, booking_id):
        """Expire a due solo application. Return True if this call closed it."""
        booking, _, _ = _lock_solo_booking(booking_id)
        now = timezone.now()

        if (
            booking.closed_at is not None
            or booking.status not in (
                BookingRequest.Status.PENDING_ADMIN_REVIEW,
                BookingRequest.Status.APPROVED,
                BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
            )
            or booking.expires_at > now
        ):
            return False

        _release_booking(
            booking,
            status=BookingRequest.Status.EXPIRED,
            reason="The booking hold expired.",
            now=now,
        )
        return True
    
    @staticmethod
    @transaction.atomic
    def cancel_legacy_booking(*, actor, booking_id, reason):
        booking, _, building = _lock_booking_context(booking_id)
        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied("You cannot reconcile bookings for this building.")
        if booking.participants.filter(selected_bed__isnull=False).exists():
            raise ConflictError("This booking has a reviewed bed selection.")
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError("Enter a reason for cancelling the legacy booking.")
        # Preserve the earlier approval and record the resolution separately.
        return _close_reviewable_booking(
            booking,
            actor=actor, status=BookingRequest.Status.CANCELLED, reason=reason,
        )

    @staticmethod
    @transaction.atomic
    def prepare_solo_allocation(*, actor, booking_id, selected_bed_id=None):
        """Prepare the held bed for a Recommended or Manual allocation."""
        booking, student, building = _lock_solo_booking(booking_id)

        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied(
                "You do not have permission to prepare allocations for this building."
            )
            
        if booking.roommate_group_id is not None:
            raise ConflictError("Use the group allocation workflow for this booking.")

        if (
            booking.status != BookingRequest.Status.APPROVED
            or booking.closed_at is not None
        ):
            raise ConflictError("This booking is no longer awaiting allocation.")

        if booking.expires_at <= timezone.now():
            raise ConflictError("The booking hold has expired.")

        if (
            booking.decided_at is None or booking.decided_by_id is None
            or booking.participants.filter(selected_bed__isnull=False).exists()
        ):
            raise ConflictError("Only unresolved legacy bookings with a recorded approval can be reconciled.")

        allocation = _lock_booking_allocation(booking, building)
        strategies = AllocationRequest.AllocationStrategy

        if allocation.allocation_strategy == strategies.RECOMMENDED:
            can_prepare = AllocationPolicy.can_prepare_recommended_allocation
        elif allocation.allocation_strategy == strategies.MANUAL:
            can_prepare = AllocationPolicy.can_prepare_manual_allocation
        else:
            raise ConflictError("This allocation does not require a proposal.")

        if not can_prepare(actor, building):
            raise PermissionDenied(
                "You do not have permission to prepare this allocation."
            )

        hold = _get_open_solo_hold(booking, student)

        if allocation.allocation_strategy == strategies.MANUAL:
            if selected_bed_id != hold.bed_id:
                raise ValidationError("Select the bed held for this booking.")

        member = _lock_solo_allocation_member(allocation, student) 
            
        return AllocationService._prepare_locked_solo_booking_proposal(
            allocation=allocation,
            member=member,
            bed=hold.bed,
        )
        
    @staticmethod
    @transaction.atomic
    def confirm_solo_allocation(*, actor, booking_id, expected_bed_id):
        """Confirm a reviewed proposal and close the fulfilled booking."""
        booking, student, building = _lock_solo_booking(booking_id)

        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied(
                "You do not have permission to confirm bookings for this building."
            )
            
        if booking.roommate_group_id is not None:
            raise ConflictError("Use the group allocation workflow for this booking.")
        
        if booking.closed_at is not None and booking.status in (
            BookingRequest.Status.EXPIRED,
            BookingRequest.Status.INVALIDATED,
        ):
            return booking
        
        if booking.status != BookingRequest.Status.APPROVED:
            raise ConflictError("This booking is no longer awaiting allocation.")

        if (
            booking.decided_at is None or booking.decided_by_id is None
            or booking.participants.filter(selected_bed__isnull=False).exists()
        ):
            raise ConflictError("Only unresolved legacy bookings with a recorded approval can be reconciled.")

        allocation = _lock_booking_allocation(booking, building)
        strategies = AllocationRequest.AllocationStrategy

        if allocation.allocation_strategy == strategies.RECOMMENDED:
            can_confirm = AllocationPolicy.can_confirm_recommended_allocation
        elif allocation.allocation_strategy == strategies.MANUAL:
            can_confirm = AllocationPolicy.can_confirm_manual_allocation
        else:
            raise ConflictError("This allocation does not require confirmation.")

        if not can_confirm(actor, building):
            raise PermissionDenied(
                "You do not have permission to confirm this allocation."
            )

        if booking.closed_at is not None:
            if allocation.status == AllocationRequest.Status.COMPLETED:
                return booking
            raise ConflictError("This booking has already closed.")

        now = timezone.now()
        if booking.expires_at <= now:
            return _release_booking(
                booking,
                status=BookingRequest.Status.EXPIRED,
                reason="The booking hold expired.",
                now=now,
            )

        campus = building.campus
        _require_operational_building(campus.university, campus, building)

        if booking.planned_check_in < _campus_local_date(campus, now):
            return _release_booking(
                booking,
                actor=actor,
                status=BookingRequest.Status.INVALIDATED,
                reason="The planned check-in date has passed.",
                now=now,
            )

        try:
            students_by_gender = _validate_members(
                [student],
                campus,
                building,
                booking.planned_check_in,
                allow_partial=False,
                request_id=allocation.pk,
                booking_request_id=booking.pk,
            )
        except ValidationError as exc:
            return _release_booking(
                booking,
                actor=actor,
                status=BookingRequest.Status.INVALIDATED,
                reason=exc.message,
                now=now,
            )

        member = _lock_solo_allocation_member(allocation, student)
        
        hold = _get_open_solo_hold(booking, student)

        AllocationService._confirm_locked_booking_proposal(
            actor=actor,
            booking=booking,
            allocation=allocation,
            members=[member],
            campus=campus,
            building=building,
            beds_by_student={student.pk: hold.bed},
            gender=next(iter(students_by_gender)),
            expected_beds_by_student={student.pk: expected_bed_id},
            now=now,
        )

        hold.closed_at = now
        hold.closure_reason = BookingHold.ClosureReason.CONSUMED
        hold.save(update_fields=["closed_at", "closure_reason"])

        booking.closed_at = now
        booking.closure_reason = "Reservation created."
        booking.save(update_fields=["closed_at", "closure_reason"])
        record("booking.approved", booking, actor=actor, building=building)
        _notify_booking(booking, "booking_approved")
        return booking
    
    @staticmethod
    @transaction.atomic
    def submit_group(
        *, actor, group_id, room_id, period_id, planned_check_in, expected_student_ids, beds_by_student,
    ):
        """Submit a roommate application and snapshot the students who must consent."""
        actor = current_actor(actor)
        if not BookingPolicy.is_student_account(actor):
            raise PermissionDenied("Only active student accounts can submit bookings.")

        if not isinstance(planned_check_in, date) or isinstance(
            planned_check_in, datetime
        ):
            raise ValidationError("Planned check-in must be a calendar date.")

        try:
            applicant_id = Student.objects.values_list("pk", flat=True).get(
                user_id=actor.pk,
            )
        except Student.DoesNotExist as exc:
            raise PermissionDenied("A student profile is required to book a room.") from exc

        try:
            reference = Room.objects.select_related("floor").get(pk=room_id)
        except Room.DoesNotExist as exc:
            raise NotFoundError("The selected room was not found.") from exc

        reviewed_ids = sorted(expected_student_ids)
        if applicant_id not in reviewed_ids or len(reviewed_ids) < 2:
            raise ValidationError("Review the complete roommate roster.")
        students, university, campus, building = _lock_allocation_context(
            reviewed_ids, reference.floor.building_id,
        )
        applicant = next(student for student in students if student.pk == applicant_id)
        actor = current_actor(actor, lock=True)
        if not BookingPolicy.is_student_account(actor) or applicant.user_id != actor.pk:
            raise PermissionDenied("You can only submit as your own student profile.")

        _require_operational_building(university, campus, building)
        genders = _validate_members(students, campus, building, planned_check_in, allow_partial=False)
        selected_beds = _lock_exact_beds(building, room_id, beds_by_student, genders)

        # Roster writers must lock this row before changing memberships.
        try:
            group = RoommateGroup.objects.select_for_update().get(
                pk=group_id,
                organizer_id=applicant.pk,
            )
        except RoommateGroup.DoesNotExist as exc:
            raise NotFoundError("No roommate group you organize matches this ID.") from exc

        if BookingRequest.objects.filter(
            roommate_group=group,
            closed_at__isnull=True,
        ).exists():
            raise ConflictError("This roommate group already has a live booking.")

        student_ids = list(
            group.memberships.order_by("student_id").values_list(
                "student_id", flat=True
            )
        )
        if student_ids != reviewed_ids:
            raise ConflictError("The roommate roster changed. Review the current roster and try again.")
        if applicant.pk not in student_ids or len(student_ids) < 2:
            raise ValidationError(
                "The group must include its organizer and at least one roommate."
            )

        submitted_at = timezone.now()
        if planned_check_in < _campus_local_date(campus, submitted_at):
            raise ValidationError("Planned check-in cannot be in the past.")

        period = require_open_booking_period(
            period_id=period_id,
            building_id=building.pk,
            at=submitted_at,
        )

        booking = BookingRequest.objects.create(
            applicant=applicant,
            roommate_group=group,
            room_id=room_id,
            period=period,
            planned_check_in=planned_check_in,
            status=BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
            submitted_at=submitted_at,
            expires_at=period.closes_at,
        )

        consent = BookingParticipant.ConsentStatus
        BookingParticipant.objects.bulk_create(
            [
                BookingParticipant(
                    booking=booking,
                    student_id=student_id,
                    selected_bed=selected_beds[student_id],
                    consent_status=(
                        consent.ACCEPTED if student_id == applicant.pk else consent.PENDING
                    ),
                    responded_at=submitted_at if student_id == applicant.pk else None,
                )
                for student_id in student_ids
            ]
        )
        publish("booking_invited", target=booking.pk, recipients=[
            student.user_id for student in students if student.pk != applicant.pk
        ])
        record("booking.submitted", booking, actor=actor, building=building)
        publish("booking_submitted", target=booking.pk, recipients=[applicant.user_id])
        return booking

    @staticmethod
    @transaction.atomic
    def respond_to_group_invitation(*, actor, booking_id, accept):
        """Record a roommate's response and hold every bed on final acceptance."""
        actor = current_actor(actor)
        if not BookingPolicy.is_student_account(actor):
            raise PermissionDenied("Only active students can respond to invitations.")

        if not isinstance(accept, bool):
            raise ValidationError("Choose whether to accept or decline the invitation.")

        try:
            reference = BookingRequest.objects.select_related("room__floor").get(
                pk=booking_id,
                roommate_group__isnull=False,
            )
        except BookingRequest.DoesNotExist as exc:
            raise NotFoundError("Roommate invitation not found.") from exc

        participant_refs = list(
            BookingParticipant.objects.filter(booking_id=reference.pk)
            .order_by("student_id")
            .values_list("student_id", "student__user_id")
        )
        invited_student_id = next(
            (
                student_id
                for student_id, user_id in participant_refs
                if user_id == actor.pk and student_id != reference.applicant_id
            ),
            None,
        )
        if invited_student_id is None:
            raise NotFoundError("Roommate invitation not found.")

        # Lock the roster snapshot's students in the existing allocation order.
        # In particular, the organizer lock serializes replies with withdrawal
        # and expiry, which already take that lock.
        students, university, campus, building = _lock_allocation_context(
            [student_id for student_id, _ in participant_refs],
            reference.room.floor.building_id,
        )
        student_by_id = {student.pk: student for student in students}
        student = student_by_id[invited_student_id]
        actor = current_actor(actor, lock=True)
        if not BookingPolicy.is_student_account(actor) or student.user_id != actor.pk:
            raise NotFoundError("Roommate invitation not found.")

        booking = BookingRequest.objects.get(pk=reference.pk)
        participants = {
            participant.student_id: participant
            for participant in BookingParticipant.objects.filter(booking=booking)
        }
        if participants.keys() != student_by_id.keys():
            raise ConflictError("The invitation roster changed. Reload and try again.")

        participant = participants[student.pk]
        consent = BookingParticipant.ConsentStatus
        status = BookingRequest.Status
        response = consent.ACCEPTED if accept else consent.DECLINED

        if participant.consent_status == response:
            return booking

        if (
            booking.closed_at is not None
            or booking.status != status.AWAITING_STUDENT_CONFIRMATION
            or participant.consent_status != consent.PENDING
        ):
            raise ConflictError("This invitation is no longer awaiting your response.")

        final_acceptance = accept and all(
            other.student_id == student.pk or other.consent_status == consent.ACCEPTED
            for other in participants.values()
        )

        selected_beds = {}
        selection_error = None
        if accept and booking.expires_at > timezone.now():
            if any(other.selected_bed_id is None for other in participants.values()):
                raise ConflictError("This legacy invitation needs a new booking with a reviewed bed for each roommate.")
            _require_operational_building(university, campus, building)

            # Each acceptance checks the responder's commitments. The final
            # response rechecks the entire group before requesting any beds.
            students_to_validate = students if final_acceptance else [student]
            genders = _validate_members(
                students_to_validate,
                campus,
                building,
                booking.planned_check_in,
                allow_partial=False,
                booking_request_id=booking.pk,
            )

            if final_acceptance:
                try:
                    selected_beds = _lock_exact_beds(
                        building, booking.room_id,
                        {pk: other.selected_bed_id for pk, other in participants.items()},
                        genders,
                    )
                except (ValidationError, ConflictError) as exc:
                    selection_error = exc.message
                    booking, _, _ = _lock_booking_context(booking.pk)

        # Take the workflow row lock after any room and bed locks.
        booking = get_locked_instance(BookingRequest, booking.pk, mode="exclusive")
        responded_at = timezone.now()

        if booking.expires_at <= responded_at:
            return _release_booking(
                booking,
                status=status.EXPIRED,
                reason="The roommate confirmation deadline passed.",
                now=responded_at,
            )

        if selection_error:
            return _release_booking(
                booking, status=status.INVALIDATED,
                reason=f"{selection_error} Submit a new booking for another bed selection.",
                now=responded_at,
            )

        if final_acceptance:
            if booking.planned_check_in < _campus_local_date(campus, responded_at):
                raise ValidationError("Planned check-in cannot be in the past.")

            require_open_booking_period(
                period_id=booking.period_id,
                building_id=building.pk,
                at=responded_at,
            )

        participant.consent_status = response
        participant.responded_at = responded_at
        participant.save(update_fields=["consent_status", "responded_at"])
        record("booking.consent_recorded", booking, actor=actor, building=building, new={"accepted": accept})
        publish("booking_accepted" if accept else "booking_declined", target=booking.pk,
                recipients=[booking.applicant.user_id], occurrence=participant.pk)

        if not accept:
            return _release_booking(
                booking,
                status=status.CANCELLED,
                reason="A roommate declined the invitation.",
                now=responded_at,
            )

        if final_acceptance:
            BookingHold.objects.bulk_create(
                [
                    BookingHold(
                        participant=participants[student_id],
                        bed=bed,
                        acquired_at=responded_at,
                    )
                    for student_id, bed in selected_beds.items()
                ]
            )
            booking.status = status.PENDING_ADMIN_REVIEW
            booking.expires_at = _hold_expires_at(responded_at)
            booking.save(update_fields=["status", "expires_at"])
            notify_operations("booking_review", target=booking.pk, building=building)

        return booking

    @staticmethod
    @transaction.atomic
    def approve_group(
        *,
        actor,
        booking_id,
        check_in_deadline,
        expected_check_out=None,
        grace_period_days=None,
        reviewed_default=None,
        decision_notes="",
        reviewed_beds=None,
    ):
        """Approve a roommate application and reserve the group's held beds."""
        booking, students, building = _lock_booking_context(booking_id)

        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied(
                "You do not have permission to review bookings for this building."
            )

        if booking.roommate_group_id is None:
            raise ConflictError("This booking has no roommate group.")

        status = BookingRequest.Status
        if booking.status == status.APPROVED:
            if booking.closed_at is None:
                raise ConflictError("This legacy approval requires explicit reconciliation.")
            return booking
        
        if booking.closed_at is not None and booking.status in (
            status.EXPIRED,
            status.INVALIDATED,
        ):
            return booking

        if booking.closed_at is not None or booking.status != status.PENDING_ADMIN_REVIEW:
            raise ConflictError("This group booking is no longer pending review.")

        now = timezone.now()
        if booking.expires_at <= now:
            return _release_booking(
                booking,
                status=status.EXPIRED,
                reason="The booking hold expired.",
                now=now,
            )

        if not isinstance(decision_notes, str):
            raise ValidationError("Decision notes must be text.")

        campus = building.campus
        _require_operational_building(campus.university, campus, building)

        if booking.planned_check_in < _campus_local_date(campus, now):
            return _release_booking(
                booking,
                status=status.INVALIDATED,
                reason="The planned check-in date has passed.",
                now=now,
            )

        student_ids = {student.pk for student in students}
        accepted_ids = set(
            BookingParticipant.objects.filter(
                booking=booking,
                consent_status=BookingParticipant.ConsentStatus.ACCEPTED,
            ).values_list("student_id", flat=True)
        )
        if accepted_ids != student_ids:
            raise ConflictError("Every roommate must accept before approval.")

        try:
            students_by_gender = _validate_members(
                students,
                campus,
                building,
                booking.planned_check_in,
                allow_partial=False,
                booking_request_id=booking.pk,
            )
        except ValidationError as exc:
            return _release_booking(
                booking,
                status=status.INVALIDATED,
                reason=exc.message,
                now=now,
            )

        open_holds = BookingHold.objects.filter(
            participant__booking=booking,
            closed_at__isnull=True,
        )
        holds = list(
            open_holds.select_related("participant", "bed__room__floor")
        )
        beds_by_student = {
            hold.participant.student_id: hold.bed for hold in holds
        }
        if len(holds) != len(students) or beds_by_student.keys() != student_ids:
            raise ConflictError("The group no longer has one open hold per roommate.")

        _require_reviewed_holds(
            booking, {student_id: bed.pk for student_id, bed in beds_by_student.items()}, reviewed_beds,
        )
        AllocationService._fulfill_locked_booking(
            actor=actor,
            booking=booking,
            students=students,
            campus=campus,
            building=building,
            beds_by_student=beds_by_student,
            gender=next(iter(students_by_gender)),
            now=now,
            check_in_deadline=check_in_deadline,
            expected_check_out=expected_check_out,
            grace_period_days=grace_period_days,
            reviewed_default=reviewed_default,
        )

        booking.status = status.APPROVED
        booking.decided_by = actor
        booking.decided_at = now
        booking.decision_notes = decision_notes.strip()
        fields = ["status", "decided_by", "decided_at", "decision_notes"]

        open_holds.update(
            closed_at=now,
            closure_reason=BookingHold.ClosureReason.CONSUMED,
        )
        booking.closed_at = now
        booking.closure_reason = "Group reservations created."
        fields.extend(["closed_at", "closure_reason"])

        booking.save(update_fields=fields)
        record("booking.approved", booking, actor=actor, building=building)
        _notify_booking(booking, "booking_approved")
        return booking
    
    
    @staticmethod
    @transaction.atomic
    def confirm_group_allocation(*, actor, booking_id, expected_beds_by_student):
        """Confirm every reservation in a reviewed roommate allocation."""
        booking, students, building = _lock_booking_context(booking_id)

        actor = current_actor(actor, lock=True)
        if not BookingPolicy.can_review_booking(actor, building):
            raise PermissionDenied(
                "You do not have permission to confirm bookings for this building."
            )

        if booking.roommate_group_id is None:
            raise ConflictError("This booking has no roommate group.")

        status = BookingRequest.Status
        if booking.closed_at is not None and booking.status in (
            status.EXPIRED,
            status.INVALIDATED,
        ):
            return booking

        if booking.status != status.APPROVED:
            raise ConflictError("This group booking is no longer awaiting allocation.")

        if (
            booking.decided_at is None or booking.decided_by_id is None
            or booking.participants.filter(selected_bed__isnull=False).exists()
        ):
            raise ConflictError("Only unresolved legacy bookings with a recorded approval can be reconciled.")

        allocation = _lock_booking_allocation(booking, building)
        strategies = AllocationRequest.AllocationStrategy

        if allocation.allocation_strategy == strategies.RECOMMENDED:
            can_confirm = AllocationPolicy.can_confirm_recommended_allocation
        elif allocation.allocation_strategy == strategies.MANUAL:
            can_confirm = AllocationPolicy.can_confirm_manual_allocation
        else:
            raise ConflictError("This group allocation does not require confirmation.")

        if not can_confirm(actor, building):
            raise PermissionDenied(
                "You do not have permission to confirm this allocation."
            )

        if booking.closed_at is not None:
            if allocation.status == AllocationRequest.Status.COMPLETED:
                return booking
            raise ConflictError("This group booking has already closed.")

        now = timezone.now()
        if booking.expires_at <= now:
            return _release_booking(
                booking,
                status=status.EXPIRED,
                reason="The booking hold expired.",
                now=now,
            )

        campus = building.campus
        _require_operational_building(campus.university, campus, building)

        if booking.planned_check_in < _campus_local_date(campus, now):
            return _release_booking(
                booking,
                status=status.INVALIDATED,
                reason="The planned check-in date has passed.",
                now=now,
            )

        try:
            students_by_gender = _validate_members(
                students,
                campus,
                building,
                booking.planned_check_in,
                allow_partial=False,
                request_id=allocation.pk,
                booking_request_id=booking.pk,
            )
        except ValidationError as exc:
            return _release_booking(
                booking,
                status=status.INVALIDATED,
                reason=exc.message,
                now=now,
            )

        members = list(allocation.members.select_for_update().order_by("pk"))
        open_holds = BookingHold.objects.filter(
            participant__booking=booking,
            closed_at__isnull=True,
        )
        holds = list(
            open_holds.select_related("participant", "bed__room__floor")
        )
        beds_by_student = {
            hold.participant.student_id: hold.bed for hold in holds
        }
        student_ids = {student.pk for student in students}

        if (
            len(holds) != len(students)
            or beds_by_student.keys() != student_ids
            or any(
                hold.participant.consent_status
                != BookingParticipant.ConsentStatus.ACCEPTED
                for hold in holds
            )
        ):
            raise ConflictError(
                "The group must have one open hold for every confirmed roommate."
            )

        AllocationService._confirm_locked_booking_proposal(
            actor=actor,
            booking=booking,
            allocation=allocation,
            members=members,
            campus=campus,
            building=building,
            beds_by_student=beds_by_student,
            gender=next(iter(students_by_gender)),
            expected_beds_by_student=expected_beds_by_student,
            now=now,
        )

        open_holds.update(
            closed_at=now,
            closure_reason=BookingHold.ClosureReason.CONSUMED,
        )
        booking.closed_at = now
        booking.closure_reason = "Group reservations created."
        booking.save(update_fields=["closed_at", "closure_reason"])
        record("booking.approved", booking, actor=actor, building=building)
        _notify_booking(booking, "booking_approved")
        return booking   
    
def _lock_exact_beds(building, room_id, selection, genders):
    # Roll back failed inventory locks before a caller closes the booking.
    with transaction.atomic():
        beds = _prepare_manual_beds(building, selection, genders, allow_partial=False)
        if any(bed.room_id != room_id for bed in beds.values()):
            raise ValidationError("Every selected bed must belong to the selected room.")
        return beds


def _require_reviewed_holds(booking, held_ids, reviewed_beds=None):
    participants = booking.participants.all()
    reviewed = dict(participants.values_list("student_id", "selected_bed_id"))
    if not reviewed or None in reviewed.values():
        raise ConflictError("This legacy booking requires a new bed selection or explicit rejection.")
    if participants.exclude(consent_status=BookingParticipant.ConsentStatus.ACCEPTED).exists():
        raise ConflictError("Every participant must accept the selected bed before approval.")
    if reviewed != held_ids:
        raise ConflictError("The open holds do not match the reviewed bed selection.")
    if reviewed_beds is not None and reviewed_beds != {
        str(student_id): str(bed_id) for student_id, bed_id in held_ids.items()
    }:
        raise ConflictError("The held beds changed. Reload booking details and review the current selection.")


def _lock_booking_context(booking_id):
    """Lock the applicant, accommodation path, held beds, and booking."""
    try:
        reference = BookingRequest.objects.select_related("room__floor").get(
            pk=booking_id,
        )
        floor_id = reference.room.floor_id
        building_id = reference.room.floor.building_id

        student_ids = [reference.applicant_id]
        if reference.roommate_group_id is not None:
            # Use the roster recorded at submission for this booking.
            student_ids = list(
                BookingParticipant.objects.filter(booking_id=reference.pk)
                .order_by("student_id")
                .values_list("student_id", flat=True)
            )
            if len(student_ids) < 2 or reference.applicant_id not in student_ids:
                raise ConflictError("This group booking has an invalid roster.")

        students, _, _, building = _lock_allocation_context(
            student_ids, building_id
        )
        applicant = next(
            student for student in students if student.pk == reference.applicant_id
        )
        
        floor = get_locked_instance(Floor, floor_id, mode="shared")
        room = get_locked_instance(Room, reference.room_id, mode="exclusive")

        if floor.building_id != building.pk or room.floor_id != floor.pk:
            raise ConflictError("The booking room's location changed. Please retry.")

        # Releasing a hold uses the same room and bed locks as acquiring one.
        # The bed may already be unavailable for ordinary placement.
        held_bed_ids = list(
            BookingHold.objects.filter(
                participant__booking_id=booking_id,
                closed_at__isnull=True,
            )
            .order_by("bed_id")
            .values_list("bed_id", flat=True)
        )
        for bed_id in held_bed_ids:
            bed = get_locked_instance(Bed, bed_id, mode="exclusive")
            if bed.room_id != room.pk:
                raise ConflictError("A held bed's location changed. Please retry.")

        booking = get_locked_instance(BookingRequest, booking_id, mode="exclusive")
    except ObjectDoesNotExist as exc:
        raise NotFoundError("The booking or its accommodation was not found.") from exc

    if booking.applicant_id != applicant.pk or booking.room_id != room.pk:
        raise ConflictError("The booking changed. Please retry.")

    return booking, students, building

def _lock_solo_booking(booking_id):
    booking, students, building = _lock_booking_context(booking_id)
    applicant = next(
        student for student in students if student.pk == booking.applicant_id
    )
    return booking, applicant, building

def _close_reviewable_booking(booking, *, status, reason, actor, reviewer=None):
    """Apply a withdrawal or rejection, giving a due expiry precedence."""
    if booking.closed_at is not None and booking.status == status:
        return booking

    allowed_statuses = (BookingRequest.Status.PENDING_ADMIN_REVIEW,)
    if status == BookingRequest.Status.CANCELLED:
        allowed_statuses += (
            BookingRequest.Status.APPROVED,
            BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
        )

    if booking.closed_at is not None or booking.status not in allowed_statuses:
        raise ConflictError("This booking is no longer open for this action.")
    now = timezone.now()
    if booking.expires_at <= now:
        return _release_booking(
            booking,
            status=BookingRequest.Status.EXPIRED,
            reason="The booking hold expired.",
            now=now,
        )

    if not isinstance(reason, str):
        raise ValidationError("The reason must be text.")

    return _release_booking(
        booking,
        status=status,
        reason=reason.strip(),
        now=now,
        reviewer=reviewer,
        actor=actor,
    )

def _release_booking(booking, *, status, reason, now, reviewer=None, actor=None):
    """Close the request and release its open holds under the caller's locks."""
    if booking.status == BookingRequest.Status.APPROVED:
        # The caller already holds the student, inventory, and booking locks.
        allocation = _lock_booking_allocation(
            booking,
            booking.room.floor.building,
        )
        members = list(
            allocation.members.select_for_update().order_by("pk")
        )
        AllocationService._cancel_locked_booking_allocation(
            allocation=allocation,
            members=members,
            reason=reason,
            now=now,
        )
    
    BookingHold.objects.filter(
        participant__booking_id=booking.pk,
        closed_at__isnull=True,
    ).update(
        closed_at=now,
        closure_reason=BookingHold.ClosureReason.RELEASED,
    )

    booking.status = status
    booking.closed_at = now
    booking.closure_reason = reason
    fields = ["status", "closed_at", "closure_reason"]

    if reviewer is not None:
        booking.decided_by = reviewer
        booking.decided_at = now
        booking.decision_notes = reason
        fields.extend(["decided_by", "decided_at", "decision_notes"])

    booking.save(update_fields=fields)
    event = {
        BookingRequest.Status.CANCELLED: "booking_cancelled",
        BookingRequest.Status.REJECTED: "booking_rejected",
        BookingRequest.Status.EXPIRED: "booking_expired",
        BookingRequest.Status.INVALIDATED: "booking_invalidated",
    }[status]
    record(
        event.replace("booking_", "booking.", 1),
        booking,
        actor=actor or reviewer,
        building=booking.room.floor.building,
        context={"reason_recorded": bool(reason)},
    )
    _notify_booking(booking, event)
    return booking


def _notify_booking(booking, event):
    recipients = {booking.applicant.user_id}
    recipients.update(BookingParticipant.objects.filter(booking=booking).values_list("student__user_id", flat=True))
    publish(event, target=booking.pk, recipients=recipients)


def _lock_booking_allocation(booking, building):
    """Lock the linked allocation after the booking and its inventory."""
    try:
        return AllocationRequest.objects.select_for_update().get(
            booking_request_id=booking.pk,
            building_id=building.pk,
            source=AllocationRequest.Source.BOOKING,
        )
    except AllocationRequest.DoesNotExist as exc:
        raise ConflictError("This booking has no linked allocation in this building.") from exc

def _get_open_solo_hold(booking, student):
    """Return the current hold for this booking's student."""
    try:
        return BookingHold.objects.select_related("bed__room__floor").get(
            participant__booking_id=booking.pk,
            participant__student_id=student.pk,
            closed_at__isnull=True,
        )
    except BookingHold.DoesNotExist as exc:
        raise ConflictError("This booking no longer has an open hold.") from exc 
    
def _lock_solo_allocation_member(allocation, student):
    """Lock the applicant's member after locking the parent allocation."""
    try:
        return AllocationRequestMember.objects.select_for_update().get(
            allocation_request_id=allocation.pk,
            student_id=student.pk,
        )
    except AllocationRequestMember.DoesNotExist as exc:
        raise ConflictError(
            "The allocation has no member for this booking."
        ) from exc 
        
def _hold_expires_at(now):
    """Return the expiry for a new booking hold."""
    hold_duration = getattr(settings, "BOOKING_HOLD_DURATION", timedelta(hours=48))
    if not isinstance(hold_duration, timedelta) or hold_duration <= timedelta(0):
        raise ImproperlyConfigured(
            "BOOKING_HOLD_DURATION must be a positive timedelta."
        )
    return now + hold_duration
