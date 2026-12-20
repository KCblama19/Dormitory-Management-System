from datetime import date, datetime

from apps.core.audit.services import record
from apps.core.db.locking import get_locked_instance
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Building, Campus
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.building_placement_service import BuildingPlacementService


class CampusAssignmentService:
    """Manage academic campus placement and actual arrival records."""

    @staticmethod
    @transaction.atomic
    def assign_student(
        *,
        actor: User,
        student: Student,
        campus: Campus,
        start_date: date,
        academic_year: AcademicYear | None = None,
        campus_arrival_date: datetime | None = None,
        reason: str = "",
        expected_campus_timezone: str | None = None,
        building: Building | None = None,
    ) -> StudentAssignCampus:
        """Create a campus placement, with arrival left blank until known."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_create_campus_assignment(actor):
            raise PermissionDenied("You do not have permission to assign students to a campus.")

        CampusAssignmentService._lock_student(student.pk)
        CampusAssignmentService._validate_arrival(campus_arrival_date)
        if academic_year is not None:
            academic_year = AcademicYearService.lock_for_reference(academic_year, require_active=True)
        campus = CampusAssignmentService._lock_available_campus(
            campus,
        )
        # A local arrival timestamp may have been interpreted before
        # the campus reference lock was acquired. Ensure that the
        # underlying timezone configuration has not changed.
        if (
            expected_campus_timezone is not None
            and campus.timezone != expected_campus_timezone
        ):
            raise ConflictError(
                "The campus timezone has changed. "
                "Validate the actual arrival information again."
            )

        assignments = StudentAssignCampus.objects.for_student(student).filter(history_decision__isnull=True)
        if assignments.filter(Q(end_date__isnull=True) | Q(end_date__gt=start_date)).exists():
            raise ConflictError("This student already has a campus assignment covering the requested period.")

        placement = CampusAssignmentService._save(
            StudentAssignCampus(
                student=student,
                campus=campus,
                academic_year=academic_year,
                start_date=start_date,
                campus_arrival_date=campus_arrival_date,
                reason=reason.strip(),
            )
        )
        if building is not None:
            BuildingPlacementService.authorize(
                actor=actor, student=student, building=building, start_date=start_date, reason=reason,
            )
        record("placement.campus_assigned", placement, actor=actor, campus=placement.campus)
        return placement

    @staticmethod
    @transaction.atomic
    def transfer_student(
        *,
        actor: User,
        student: Student,
        new_campus: Campus,
        start_date: date,
        academic_year: AcademicYear | None = None,
        campus_arrival_date: datetime | None = None,
        reason: str = "",
        expected_assignment_id: int | None = None,
        expected_updated_at: datetime | None = None,
        expected_destination_timezone: str | None = None,
    ) -> StudentAssignCampus:
        """
        Transfer a student's academic campus placement.

        The original placement is closed and a new destination
        placement is created within the same transaction.

        Existing arrival information is preserved on the original
        record and is never copied to the destination automatically.
        """
        actor = current_actor(actor)
        if not AcademicPolicy.is_global_admin(actor):
            raise PermissionDenied(
                "You do not have permission to transfer campus assignments."
            )

        # Serialize all placement operations for this student.
        CampusAssignmentService._lock_student(student.pk)

        # Lock the authoritative active campus placements.
        # Never select an arbitrary record when legacy history
        # contains multiple unresolved placements.
        candidates = list(
            StudentAssignCampus.objects
            .for_student(student)
            .filter(history_decision__isnull=True)
            .active()
            .select_for_update(of=("self",))
            .order_by("pk")[:2]
        )

        if not candidates:
            raise ConflictError(
                "This student no longer has an active "
                "campus placement."
            )

        if len(candidates) > 1:
            raise ConflictError(
                "The student has conflicting campus placements. "
                "Resolve the institutional history before transferring."
            )

        current = candidates[0]

        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_transfer_campus_assignment(
            actor,
            current,
        ):
            raise PermissionDenied(
                "You do not have permission to transfer "
                "this campus assignment."
            )

        # Prevent an outdated operation from transferring a newer
        # placement created after the administrator opened the form.
        if (
            expected_assignment_id is not None
            and current.pk != expected_assignment_id
        ):
            raise ConflictError(
                "This campus assignment has changed. "
                "Open the current assignment."
            )

        CampusAssignmentService._check_expected_version(
            current,
            expected_updated_at,
        )

        if current.campus_id == new_campus.pk:
            raise ConflictError(
                "This student is already assigned "
                "to the destination campus."
            )

        if start_date is None or start_date <= current.start_date:
            raise ValidationError({
                "start_date": [
                    "The transfer date must be after "
                    "the current assignment start date.",
                ],
            })

        CampusAssignmentService._validate_arrival(
            campus_arrival_date,
        )

        if academic_year is not None:
            academic_year = AcademicYearService.lock_for_reference(academic_year, require_active=True)

        new_campus = (
            CampusAssignmentService._lock_available_campus(
                new_campus,
                field_name="new_campus",
            )
        )

        if (
            expected_destination_timezone is not None
            and new_campus.timezone != expected_destination_timezone
        ):
            raise ConflictError(
                "The destination campus timezone has changed. "
                "Reload the transfer form and review the "
                "destination arrival information."
            )
            
        # Close the source before creating the destination so the
        # conditional uniqueness constraint remains satisfied.
        current.status = (
            StudentAssignCampus.AssignmentStatus.TRANSFERRED
        )

        current.end_date = start_date
        CampusAssignmentService._check_building_end(current, start_date)

        CampusAssignmentService._save(
            current,
            ("status", "end_date"),
        )

        destination = StudentAssignCampus(
            student=student,
            campus=new_campus,
            academic_year=academic_year,
            start_date=start_date,
            campus_arrival_date=campus_arrival_date,
            reason=reason.strip(),
        )

        destination = CampusAssignmentService._save(destination)
        record("placement.campus_transferred", destination, actor=actor, campus=destination.campus)
        return destination
    
    
    @staticmethod
    @transaction.atomic
    def end_assignment(
        *,
        actor: User,
        assignment: StudentAssignCampus,
        end_date: date,
        reason: str | None = None,
        expected_updated_at: datetime | None = None,
    ) -> StudentAssignCampus:
        """
        Close an active academic campus placement.

        Ending a placement preserves its institutional history and
        actual arrival information. It does not modify enrollment,
        admission, eligibility or accommodation assignments.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_end_campus_assignment(
            actor,
            assignment,
        ):
            raise PermissionDenied(
                "You do not have permission to end "
                "this campus assignment."
            )

        # Reload the placement after acquiring the student and
        # placement locks to avoid acting on stale information.
        assignment = CampusAssignmentService._lock_assignment(
            assignment,
        )

        CampusAssignmentService._check_expected_version(
            assignment,
            expected_updated_at,
        )

        if (
            assignment.status
            != StudentAssignCampus.AssignmentStatus.ACTIVE
        ):
            raise ConflictError(
                "Only active campus assignments can be ended."
            )

        if end_date is None or end_date <= assignment.start_date:
            raise ValidationError({
                "end_date": [
                    "Assignment end date must be after "
                    "the assignment start date.",
                ],
            })

        assignment.status = (
            StudentAssignCampus.AssignmentStatus.ENDED
        )

        assignment.end_date = end_date
        CampusAssignmentService._check_building_end(assignment, end_date)

        # Retain the original reason unless the caller explicitly
        # supplies a replacement.
        if reason is not None:
            assignment.reason = reason.strip()

        assignment = CampusAssignmentService._save(
            assignment,
            ("status", "end_date", "reason"),
        )
        record("placement.campus_ended", assignment, actor=actor, campus=assignment.campus)
        return assignment
        
    @staticmethod
    @transaction.atomic
    def record_arrival(
        *,
        actor: User,
        assignment: StudentAssignCampus,
        campus_arrival_date: datetime,
        expected_updated_at: datetime | None = None,
        expected_campus_timezone: str | None = None,
    ) -> StudentAssignCampus:
        """
        Record or correct an actual academic campus arrival.

        Web callers provide the placement version and campus timezone
        reviewed by the administrator. Direct service callers retain
        compatibility with the original operation signature.

        Historical placements remain eligible for arrival corrections.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_record_campus_arrival(
            actor,
            assignment,
        ):
            raise PermissionDenied(
                "You do not have permission to record this campus arrival."
            )

        if campus_arrival_date is None:
            raise ValidationError({
                "campus_arrival_date": [
                    "Enter the actual arrival date and time.",
                ],
            })

        CampusAssignmentService._validate_arrival(
            campus_arrival_date,
        )

        assignment = CampusAssignmentService._lock_assignment(
            assignment,
        )

        CampusAssignmentService._check_expected_version(
            assignment,
            expected_updated_at,
        )

        if expected_campus_timezone is not None:
            # An arrival input is interpreted in the campus timezone.
            # Protect that configuration until the correction commits.
            # Inactive campuses remain valid historical references.
            campus = get_locked_instance(
                Campus,
                assignment.campus_id,
                mode="shared",
            )

            if campus.timezone != expected_campus_timezone:
                raise ConflictError(
                    "The campus timezone has changed. "
                    "Reload the placement and review the local "
                    "arrival time before continuing."
                )

        if assignment.campus_arrival_date == campus_arrival_date:
            # Avoid rewriting an unchanged arrival or its version.
            return assignment

        assignment.campus_arrival_date = campus_arrival_date

        assignment = CampusAssignmentService._save(
            assignment,
            ("campus_arrival_date",),
        )
        record("placement.campus_arrival", assignment, actor=actor, campus=assignment.campus)
        return assignment
        
        
    @staticmethod
    def _validate_arrival(value: datetime | None) -> None:
        """Accept an actual timestamp in the project's timezone configuration."""
        if value is None:
            return
        if not isinstance(value, datetime):
            raise ValidationError({"campus_arrival_date": ["Enter both the arrival date and time."]})

        now = timezone.now()
        if timezone.is_aware(value) != timezone.is_aware(now):
            raise ValidationError(
                {"campus_arrival_date": ["Use an arrival time with the project's timezone setting."]}
            )
        if value > now:
            raise ValidationError({"campus_arrival_date": ["Actual arrival cannot be in the future."]})
        
    @staticmethod
    def _lock_available_campus(
        campus: Campus,
        *,
        field_name: str = "campus",
    ) -> Campus:
        """
        Protect an available campus while a placement references it.

        The shared row lock prevents concurrent campus deactivation
        until the placement transaction completes, while allowing
        unrelated students to use the same campus concurrently.
        """
        try:
            campus = get_locked_instance(
                Campus,
                campus.pk,
                mode="shared",
            )

        except Campus.DoesNotExist as exc:
            raise ValidationError({
                field_name: [
                    "The selected campus no longer exists.",
                ],
            }) from exc

        if not campus.is_active:
            raise ValidationError({
                field_name: [
                    "Select an active campus.",
                ],
            })

        return campus
    

    @staticmethod
    def _check_expected_version(
        assignment: StudentAssignCampus,
        expected_updated_at: datetime | None,
    ) -> None:
        """
        Reject an operation based on an outdated placement version.

        The caller must have already reloaded the placement while
        holding its exclusive row lock.
        """
        if (
            expected_updated_at is not None
            and assignment.updated_at != expected_updated_at
        ):
            raise ConflictError(
                "This campus placement has changed since you "
                "opened the form. Reload the record and review "
                "its current information before continuing."
            )
            
    
    @staticmethod
    def _lock_student(student_id: int) -> None:
        """Serialize campus assignment changes for a student."""
        try:
            Student.objects.select_for_update().only("pk").get(pk=student_id)
        except Student.DoesNotExist as exc:
            raise NotFoundError("This student no longer exists.") from exc

    @staticmethod
    def _check_building_end(
        assignment: StudentAssignCampus,
        day: date,
    ) -> None:
        """
        Prevent a campus placement from ending while a building
        authorization extends beyond the proposed termination date.

        The administrator must explicitly resolve the building
        placement first. This operation never releases a bed or
        modifies a physical accommodation assignment.
        """
        from apps.assignments.services.commitment_queries import placement_commitments

        if any(records.exists() for records in placement_commitments(assignment.student).values()):
            raise ConflictError(
                "Resolve the open housing records on the student's building placements page, "
                "or use a coordinated transfer from the occupied assignment."
            )

        conflicting_placements = (
            assignment.building_placements
            .filter(
                Q(end_date__isnull=True)
                | Q(end_date__gt=day)
            )
        )

        if conflicting_placements.exists():
            raise ConflictError(
                "A building authorization extends beyond the "
                "proposed campus end date. End or change the "
                "building placement before continuing."
            )

    @staticmethod
    def _lock_assignment(assignment: StudentAssignCampus) -> StudentAssignCampus:
        """Lock the student before locking and reloading the campus assignment."""
        CampusAssignmentService._lock_student(assignment.student_id)
        try:
            locked = StudentAssignCampus.objects.select_for_update().get(
                pk=assignment.pk, student_id=assignment.student_id
            )
            if locked.history_decision_id:
                raise ConflictError("This annual record has been reviewed. Open its continuous source to make changes.")
            return locked
        except StudentAssignCampus.DoesNotExist as exc:
            raise NotFoundError("This campus assignment no longer exists.") from exc

    @staticmethod
    def _save(
        assignment: StudentAssignCampus, fields: tuple[str, ...] = ()
    ) -> StudentAssignCampus:
        """
        Validate and persist a campus placement.

        Translate concurrent interval conflicts into a domain error
        without concealing unrelated database integrity failures.
        """
        try:
            assignment.full_clean()
            assignment.save(update_fields=(*fields, "updated_at") if fields else None)
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        except IntegrityError as exc:
            diagnostics = getattr(exc.__cause__, "diag", None)

            if getattr(diagnostics, "constraint_name", None) == (
                "no_overlapping_campus_assignment"
            ):
                raise ConflictError(
                    "The requested campus placement overlaps "
                    "an existing institutional placement."
                ) from exc

            raise

        return assignment
