from datetime import date, datetime

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.enrollment import EnrollmentProgramChange, EnrollmentProgression, StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.student.services.academic_reference_service import supersede_program_reference
from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)


class EnrollmentService:
    """Manage enrollment records and enforce academic permissions on writes."""

    @staticmethod
    @transaction.atomic
    def create_enrollment(
        *,
        actor: User,
        student: Student,
        program: Program,
        academic_year: AcademicYear,
        start_date: date,
        end_date: date | None = None,
        expected_graduation_date: date | None = None,
        year_of_study: int | None = None,
        is_primary: bool = True,
        enrollment_status: str = StudentEnrollment.EnrollmentStatus.ACTIVE,
        require_active_year: bool = False,
    ) -> StudentEnrollment:
        """
        Create an academic enrollment for an existing student.

        Ordinary enrollment workflows may require an active academic
        year. Historical record operations retain the ability to
        reference an inactive year.

        The student and academic references remain locked until the
        enrollment is persisted.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_create_enrollment(actor):
            raise PermissionDenied(
                "You do not have permission to create enrollments."
            )

        EnrollmentService._lock_student(student.pk)

        academic_year = AcademicYearService.lock_for_reference(
            academic_year,
            require_active=require_active_year,
        )

        program = EnrollmentService._check_program_available(program)

        if (
            is_primary
            and enrollment_status
            == StudentEnrollment.EnrollmentStatus.ACTIVE
            and StudentEnrollment.objects
            .for_student(student)
            .filter(history_decision__isnull=True)
            .primary_active()
            .exists()
        ):
            raise ConflictError(
                "The student already has a primary active "
                "enrollment. Review the existing program first."
            )

        enrollment = StudentEnrollment(
            student=student,
            program=program,
            academic_year=academic_year,
            start_date=start_date,
            end_date=end_date,
            expected_graduation_date=expected_graduation_date,
            year_of_study=year_of_study,
            is_primary=is_primary,
            enrollment_status=enrollment_status,
        )

        enrollment = EnrollmentService._save(enrollment)
        if enrollment.is_primary and enrollment.enrollment_status == StudentEnrollment.EnrollmentStatus.ACTIVE:
            supersede_program_reference(actor=actor, student=student)
        return enrollment
    
    
    @staticmethod
    @transaction.atomic
    def create_progression(
        *,
        actor: User,
        source_enrollment: StudentEnrollment,
        program: Program,
        academic_year: AcademicYear,
        start_date: date,
        expected_graduation_date: date | None = None,
        year_of_study: int | None = None,
        is_primary: bool = True,
    ) -> StudentEnrollment:
        """
        Record academic progression while retaining the original program start and intake.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_create_enrollment(actor):
            raise PermissionDenied(
                "You do not have permission to create academic enrollments."
            )

        source = EnrollmentService._lock_enrollment(
            source_enrollment,
        )

        # Historical source years may be inactive, while the
        # destination year must be available for new enrollments.
        source_year = AcademicYearService.lock_for_reference(
            source.academic_year,
        )

        target_year = AcademicYearService.lock_for_reference(
            academic_year,
            require_active=True,
        )

        if target_year.start_date <= source_year.start_date:
            raise ValidationError({
                "academic_year": [
                    "Select an academic year after the source enrollment's "
                    "academic year.",
                ],
            })

        if start_date <= source.start_date:
            raise ValidationError({
                "start_date": [
                    "The new enrollment must start after the "
                    "source enrollment's start date.",
                ],
            })

        if source.enrollment_status == StudentEnrollment.EnrollmentStatus.COMPLETED:
            if source.end_date is None or start_date < source.end_date:
                raise ValidationError("The next program must start after the previous program ends.")
            return EnrollmentService.create_enrollment(
                actor=actor, student=source.student, program=program, academic_year=target_year,
                start_date=start_date, expected_graduation_date=expected_graduation_date,
                year_of_study=year_of_study, is_primary=is_primary, require_active_year=True,
            )
        if source.enrollment_status != StudentEnrollment.EnrollmentStatus.ACTIVE:
            raise ConflictError("Progression requires an active enrollment.")
        if start_date > timezone.localdate():
            raise ValidationError("Record progression when its effective date is reached.")
        if source.progressions.filter(effective_date__gte=start_date).exists():
            raise ConflictError("A progression is already recorded on or after this date.")
        if source.program_id == program.pk:
            EnrollmentService._check_program_available(program)
            if is_primary != source.is_primary:
                raise ValidationError("Use the primary enrollment decision to change primary designation.")
            EnrollmentProgression.objects.create(
                enrollment=source, academic_year=target_year, effective_date=start_date,
                previous_year_of_study=source.year_of_study, year_of_study=year_of_study, recorded_by=actor,
            )
            source.year_of_study = year_of_study
            if expected_graduation_date is not None:
                source.expected_graduation_date = expected_graduation_date
            return EnrollmentService._save(source, ("year_of_study", "expected_graduation_date"))
        raise ValidationError("Close the previous program with its actual outcome before creating the new enrollment.")
        
    @staticmethod
    @transaction.atomic
    def update_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        program: Program,
        start_date: date,
        expected_graduation_date: date | None,
        year_of_study: int | None,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """
        Correct academic information without changing enrollment ownership,
        academic year, lifecycle status or primary designation.

        Closed enrollments permit limited corrections, but their
        associated academic program must remain unchanged.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_update_enrollment(actor, enrollment):
            raise PermissionDenied(
                "You do not have permission to edit this enrollment."
            )

        enrollment = EnrollmentService._lock_enrollment(enrollment)

        # Check the version after acquiring the lock so a concurrent
        # correction cannot be silently overwritten by an older form.
        if (
            expected_updated_at is not None
            and enrollment.updated_at != expected_updated_at
        ):
            raise ConflictError(
                "This enrollment has changed since you opened the form. "
                "Reload the page and review the latest record before continuing."
            )

        status = StudentEnrollment.EnrollmentStatus

        if enrollment.program_id != program.pk:
            if enrollment.enrollment_status in {
                status.COMPLETED,
                status.WITHDRAWN,
            }:
                raise ValidationError({
                    "program": [
                        "The academic program of a closed enrollment "
                        "cannot be changed."
                    ],
                })

            # An unchanged historical program does not need to remain
            # available for new enrollments. A replacement program does.
            program = EnrollmentService._check_program_available(program)
            EnrollmentProgramChange.objects.create(
                enrollment=enrollment, previous_program_id=enrollment.program_id, program=program, recorded_by=actor,
            )
            enrollment.program = program

        enrollment.start_date = start_date
        enrollment.expected_graduation_date = expected_graduation_date
        enrollment.year_of_study = year_of_study

        return EnrollmentService._save(
            enrollment,
            (
                "program",
                "start_date",
                "expected_graduation_date",
                "year_of_study",
            ),
        )
        
    @staticmethod
    @transaction.atomic
    def activate_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """
        Resume a suspended or deferred enrollment.

        Resumption requires available academic references and does
        not automatically restore the previous primary designation.
        """
        enrollment = EnrollmentService._lock_for_status_change(
            actor,
            enrollment,
            expected_updated_at=expected_updated_at,
        )

        status = StudentEnrollment.EnrollmentStatus

        if enrollment.enrollment_status == status.ACTIVE:
            raise ConflictError("Enrollment is already active.")

        if enrollment.enrollment_status not in {
            status.SUSPENDED,
            status.DEFERRED,
        }:
            raise ConflictError(
                "Only suspended or deferred enrollments "
                "can be resumed."
            )

        if enrollment.end_date is not None:
            raise ConflictError(
                "An enrollment with a recorded end date "
                "cannot be resumed."
            )

        # Protect academic references against concurrent
        # deactivation until the enrollment change is committed.
        AcademicYearService.lock_for_reference(
            enrollment.academic_year,
        )

        EnrollmentService._check_program_available(
            enrollment.program,
        )

        enrollment.enrollment_status = status.ACTIVE
        enrollment.is_primary = False

        return EnrollmentService._save(
            enrollment,
            ("enrollment_status", "is_primary"),
        )
        
        
    @staticmethod
    @transaction.atomic
    def complete_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        end_date: date,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """Close an active enrollment following academic completion."""
        enrollment = EnrollmentService._lock_for_status_change(
            actor,
            enrollment,
            expected_updated_at=expected_updated_at,
        )

        if (
            enrollment.enrollment_status
            != StudentEnrollment.EnrollmentStatus.ACTIVE
        ):
            raise ConflictError(
                "Only active enrollments can be completed."
            )

        return EnrollmentService._close(
            enrollment,
            StudentEnrollment.EnrollmentStatus.COMPLETED,
            end_date,
        )
        
        
    @staticmethod
    @transaction.atomic
    def withdraw_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        end_date: date,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """Close an active, suspended or deferred enrollment."""
        enrollment = EnrollmentService._lock_for_status_change(
            actor,
            enrollment,
            expected_updated_at=expected_updated_at,
        )

        status = StudentEnrollment.EnrollmentStatus

        if enrollment.enrollment_status not in {
            status.ACTIVE,
            status.SUSPENDED,
            status.DEFERRED,
        }:
            raise ConflictError(
                "Only open enrollments can be withdrawn."
            )

        return EnrollmentService._close(
            enrollment,
            status.WITHDRAWN,
            end_date,
        )
        
        
    @staticmethod
    @transaction.atomic
    def suspend_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """Suspend active study and release the primary designation."""
        return EnrollmentService._pause(
            actor,
            enrollment,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
            expected_updated_at=expected_updated_at,
        )

    @staticmethod
    @transaction.atomic
    def defer_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """Defer active study without closing the academic record."""
        return EnrollmentService._pause(
            actor,
            enrollment,
            StudentEnrollment.EnrollmentStatus.DEFERRED,
            expected_updated_at=expected_updated_at,
        )
        
        
    @staticmethod
    @transaction.atomic
    def set_primary_enrollment(
        *,
        actor: User,
        enrollment: StudentEnrollment,
        expected_updated_at: datetime | None = None,
        expected_primary_id: int | None = None,
        expected_primary_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """
        Designate an active enrollment as primary for its academic year.

        Confirm both the target enrollment and the primary enrollment
        that the administrator expects to replace.

        An expected_primary_id of zero explicitly means that the
        administrator reviewed a record with no existing primary.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_set_primary_enrollment(
            actor,
            enrollment,
        ):
            raise PermissionDenied(
                "You do not have permission to set the primary enrollment."
            )

        # All enrollment mutations for a student acquire the student
        # lock before locking individual enrollment records.
        enrollment = EnrollmentService._lock_enrollment(enrollment)

        if (
            enrollment.enrollment_status
            != StudentEnrollment.EnrollmentStatus.ACTIVE
        ):
            raise ValidationError(
                "Only active enrollments can be primary."
            )

        current_primary = (
            StudentEnrollment.objects
            .for_student(enrollment.student_id)
            .filter(history_decision__isnull=True)
            .primary_active()
            .select_for_update(of=("self",))
            .first()
        )

        confirmation_supplied = any(
            value is not None
            for value in (
                expected_updated_at,
                expected_primary_id,
                expected_primary_updated_at,
            )
        )

        if confirmation_supplied:
            if (
                expected_updated_at is None
                or expected_primary_id is None
            ):
                raise ValidationError(
                    "A complete primary enrollment confirmation is required."
                )

            if enrollment.updated_at != expected_updated_at:
                raise ConflictError(
                    "The selected enrollment has changed. "
                    "Review its current information before continuing."
                )

            current_primary_id = (
                current_primary.pk if current_primary else 0
            )

            current_primary_version = (
                current_primary.updated_at
                if current_primary
                else None
            )

            if (
                current_primary_id != expected_primary_id
                or current_primary_version
                != expected_primary_updated_at
            ):
                raise ConflictError(
                    "The primary enrollment has changed since "
                    "you opened the confirmation. Review the "
                    "current primary enrollment before continuing."
                )

        if enrollment.is_primary:
            supersede_program_reference(actor=actor, student=enrollment.student)
            return enrollment

        # Release the old primary designation before promoting the
        # target, preserving the conditional unique constraint.
        if current_primary is not None:
            current_primary.is_primary = False

            current_primary.save(
                update_fields=["is_primary", "updated_at"],
            )

        enrollment.is_primary = True

        enrollment = EnrollmentService._save(
            enrollment,
            ("is_primary",),
        )
        supersede_program_reference(actor=actor, student=enrollment.student)
        return enrollment
        
        
    @staticmethod
    def _check_program_available(program: Program) -> Program:
        """Lock the academic catalog until enrollment is persisted."""

        try:
            return ProgramService.lock_for_enrollment(program)

        except NotFoundError as exc:
            raise ValidationError({
                "program": [
                    "The selected program is no longer available.",
                ],
            }) from exc
            
    @staticmethod
    def _lock_student(student_id: int) -> None:
        """Serialize enrollment writes for one student's records."""
        try:
            Student.objects.select_for_update().only("pk").get(pk=student_id)
        except Student.DoesNotExist as exc:
            raise NotFoundError("The student no longer exists.") from exc

    @staticmethod
    def _lock_enrollment(enrollment: StudentEnrollment) -> StudentEnrollment:
        """Lock the student first, then reload and lock the enrollment being changed."""
        EnrollmentService._lock_student(enrollment.student_id)
        try:
            locked = StudentEnrollment.objects.select_for_update().get(
                pk=enrollment.pk, student_id=enrollment.student_id
            )
            if locked.history_decision_id:
                raise ConflictError("This annual record has been reviewed. Open its continuous source to make changes.")
            return locked
        except StudentEnrollment.DoesNotExist as exc:
            raise NotFoundError("The enrollment no longer exists.") from exc

    @staticmethod
    def _lock_for_status_change(
        actor: User,
        enrollment: StudentEnrollment,
        *,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """
        Authorize a lifecycle operation and reload the target under lock.

        The expected version protects an administrator from acting on
        a record that changed after the confirmation dialog was opened.
        """
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_change_enrollment_status(
            actor,
            enrollment,
        ):
            raise PermissionDenied(
                "You do not have permission to change "
                "this enrollment's status."
            )

        enrollment = EnrollmentService._lock_enrollment(enrollment)

        if (
            expected_updated_at is not None
            and enrollment.updated_at != expected_updated_at
        ):
            raise ConflictError(
                "This enrollment has changed since you opened "
                "the confirmation. Review the current record "
                "before continuing."
            )

        return enrollment
    
    
    @staticmethod
    def _pause(
        actor: User,
        enrollment: StudentEnrollment,
        status: StudentEnrollment.EnrollmentStatus,
        *,
        expected_updated_at: datetime | None = None,
    ) -> StudentEnrollment:
        """Temporarily remove an enrollment from active study."""
        enrollment = EnrollmentService._lock_for_status_change(
            actor,
            enrollment,
            expected_updated_at=expected_updated_at,
        )

        if (
            enrollment.enrollment_status
            != StudentEnrollment.EnrollmentStatus.ACTIVE
        ):
            raise ConflictError(
                "Only active enrollments can be suspended or deferred."
            )

        enrollment.enrollment_status = status
        enrollment.is_primary = False

        return EnrollmentService._save(
            enrollment,
            ("enrollment_status", "is_primary"),
        )
        
        
    @staticmethod
    def _close(
        enrollment: StudentEnrollment,
        status: StudentEnrollment.EnrollmentStatus,
        end_date: date,
    ) -> StudentEnrollment:
        """Record the end of academic study without deleting its history."""
        if end_date is None:
            raise ValidationError({
                "end_date": [
                    "An actual enrollment end date is required.",
                ],
            })

        if end_date <= enrollment.start_date:
            raise ValidationError({
                "end_date": [
                    "Enrollment end date must be after "
                    "the enrollment start date.",
                ],
            })

        enrollment.enrollment_status = status
        enrollment.end_date = end_date
        enrollment.is_primary = False

        return EnrollmentService._save(
            enrollment,
            (
                "enrollment_status",
                "end_date",
                "is_primary",
            ),
        )
        
        
    @staticmethod
    def _save(
        enrollment: StudentEnrollment, fields: tuple[str, ...] = ()
    ) -> StudentEnrollment:
        """Validate the complete record before writing the changed fields."""
        try:
            enrollment.full_clean()
            enrollment.save(update_fields=(*fields, "updated_at") if fields else None)
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        except IntegrityError as exc:
            diagnostics = getattr(exc.__cause__, "diag", None)

            if getattr(diagnostics, "constraint_name", None) == (
                "one_continuous_primary_enrollment"
            ):
                raise ConflictError(
                    "The student already has an active primary "
                    "enrollment. Review the existing program first."
                ) from exc

            raise

        return enrollment
