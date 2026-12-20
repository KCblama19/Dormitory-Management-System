
"""Domain operations for academic program management."""

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError, RestrictedError

from apps.core.audit.services import record
from apps.core.db.locking import get_locked_instance
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program


class ProgramService:
    """Manage academic programs and protect enrollment dependencies."""

    # ---------------------------------------------------------
    # AUTHORIZATION AND LOCKING
    # ---------------------------------------------------------

    @staticmethod
    def _require_permission(actor) -> None:
        if not AcademicPolicy.can_manage_academic_catalog(current_actor(actor, lock=True)):
            raise PermissionDenied(
                "You do not have permission to manage programs."
            )

    @staticmethod
    def _lock_record(model, pk, *, mode="shared"):
        """Lock and retrieve the latest version of a catalog record."""

        try:
            return get_locked_instance(
                model,
                pk,
                mode=mode,
            )

        except model.DoesNotExist as exc:
            raise NotFoundError(
                f"The selected {model._meta.verbose_name.lower()} "
                "no longer exists."
            ) from exc

    @staticmethod
    def _lock_catalog(*, degree_ids, major_ids):
        """
        Lock all catalog dependencies in a consistent order.

        Department -> Degree -> Major

        Major department relationships are checked again after
        locking because a concurrent operation may have moved a major.
        """

        degree_ids = sorted(
            pk for pk in set(degree_ids) if pk is not None
        )

        major_ids = sorted(
            pk for pk in set(major_ids) if pk is not None
        )

        parent_ids = dict(
            Major.objects.filter(pk__in=major_ids)
            .values_list("pk", "department_id")
        )

        if len(parent_ids) != len(major_ids):
            raise NotFoundError(
                "A selected major no longer exists."
            )

        departments = {
            pk: ProgramService._lock_record(Department, pk)
            for pk in sorted(set(parent_ids.values()))
        }

        degrees = {
            pk: ProgramService._lock_record(Degree, pk)
            for pk in degree_ids
        }

        majors = {
            pk: ProgramService._lock_record(Major, pk)
            for pk in major_ids
        }

        for pk, major in majors.items():
            if major.department_id != parent_ids[pk]:
                raise ConflictError(
                    "A major's department changed during this "
                    "operation. Please retry."
                )

        return departments, degrees, majors

    @staticmethod
    def _lock_program(
        program: Program,
        *,
        destination_degree_id=None,
        destination_major_id=None,
        mode="exclusive",
    ):
        """
        Lock current and proposed dependencies before the program.

        The caller's instance may have been changed by ModelForm
        validation, so current relationships are read from PostgreSQL.
        """

        try:
            current_degree_id, current_major_id = (
                Program.objects.values_list(
                    "degree_id",
                    "major_id",
                ).get(pk=program.pk)
            )

        except Program.DoesNotExist as exc:
            raise NotFoundError(
                "The requested program no longer exists."
            ) from exc

        departments, degrees, majors = ProgramService._lock_catalog(
            degree_ids={
                current_degree_id,
                destination_degree_id,
            },
            major_ids={
                current_major_id,
                destination_major_id,
            },
        )

        locked_program = ProgramService._lock_record(
            Program,
            program.pk,
            mode=mode,
        )

        if (
            locked_program.degree_id != current_degree_id
            or locked_program.major_id != current_major_id
        ):
            raise ConflictError(
                "The program's catalog relationships changed "
                "during this operation. Please retry."
            )

        return locked_program, departments, degrees, majors

    # ---------------------------------------------------------
    # VALIDATION
    # ---------------------------------------------------------

    @staticmethod
    def _require_active_catalog(
        *,
        degree,
        major,
        departments,
    ) -> None:
        """Reject unavailable catalog relationships."""

        errors = {}

        if degree is not None and not degree.is_active:
            errors["degree"] = [
                "Select an active degree.",
            ]

        if major is not None:
            department = departments[major.department_id]

            if not major.is_active or not department.is_active:
                errors["major"] = [
                    "Select an active major with an active department.",
                ]

        if errors:
            raise ValidationError(errors)

    @staticmethod
    def _validate(program: Program) -> None:
        """Reuse the existing model's academic validation rules."""

        try:
            program.full_clean()

        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

    @staticmethod
    def _save(program: Program) -> Program:
        """Validate and persist program details."""

        ProgramService._validate(program)

        try:
            with transaction.atomic():
                program.save()

        except IntegrityError as exc:
            raise ConflictError(
                "The program could not be saved because "
                "it conflicts with an existing record."
            ) from exc

        return program

    # ---------------------------------------------------------
    # CREATE
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def create(
        *,
        actor,
        code: str,
        name: str,
        program_type: str,
        instruction_language: str,
        degree: Degree | None = None,
        major: Major | None = None,
    ) -> Program:
        """Create a program using active academic catalog records."""

        ProgramService._require_permission(actor)

        degree_id = degree.pk if degree is not None else None
        major_id = major.pk if major is not None else None

        if (
            (degree is not None and degree_id is None)
            or (major is not None and major_id is None)
        ):
            raise ValidationError(
                "Select saved academic catalog records."
            )

        departments, degrees, majors = ProgramService._lock_catalog(
            degree_ids={degree_id},
            major_ids={major_id},
        )

        degree = degrees.get(degree_id)
        major = majors.get(major_id)

        ProgramService._require_active_catalog(
            degree=degree,
            major=major,
            departments=departments,
        )

        program = Program(
            code=code.strip(),
            name=name.strip(),
            program_type=program_type,
            instruction_language=instruction_language,
            degree=degree,
            major=major,
            is_active=True,
        )

        program = ProgramService._save(program)
        record("academic.catalog_created", program, actor=actor)
        return program

    # ---------------------------------------------------------
    # UPDATE
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def update(
        *,
        actor,
        program: Program,
        code: str,
        name: str,
        program_type: str,
        instruction_language: str,
        degree: Degree | None = None,
        major: Major | None = None,
    ) -> Program:
        """Edit program details without rewriting academic history."""

        ProgramService._require_permission(actor)

        degree_id = degree.pk if degree is not None else None
        major_id = major.pk if major is not None else None

        if (
            (degree is not None and degree_id is None)
            or (major is not None and major_id is None)
        ):
            raise ValidationError(
                "Select saved academic catalog records."
            )

        program, departments, degrees, majors = (
            ProgramService._lock_program(
                program,
                destination_degree_id=degree_id,
                destination_major_id=major_id,
            )
        )

        structure_changed = (
            program.program_type != program_type
            or program.instruction_language != instruction_language
            or program.degree_id != degree_id
            or program.major_id != major_id
        )

        if structure_changed:
            if program.student_enrollments.exists():
                raise ConflictError(
                    "The academic structure of a program with "
                    "enrollment history cannot be changed."
                )
            if program.student_academic_references.exists():
                raise ConflictError("A program referenced by students cannot be restructured.")

            ProgramService._require_active_catalog(
                degree=degrees.get(degree_id),
                major=majors.get(major_id),
                departments=departments,
            )

        # Name and code corrections remain permitted, including
        # for programs whose existing catalog records are inactive.
        program.code = code.strip()
        program.name = name.strip()
        program.program_type = program_type
        program.instruction_language = instruction_language
        program.degree = degrees.get(degree_id)
        program.major = majors.get(major_id)

        program = ProgramService._save(program)
        record("academic.catalog_updated", program, actor=actor)
        return program

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def set_active(
        *,
        actor,
        program: Program,
        is_active: bool,
    ) -> Program:
        """Change program availability without modifying enrollments."""

        ProgramService._require_permission(actor)

        program, departments, degrees, majors = (
            ProgramService._lock_program(program)
        )

        if is_active:
            ProgramService._require_active_catalog(
                degree=degrees.get(program.degree_id),
                major=majors.get(program.major_id),
                departments=departments,
            )

            ProgramService._validate(program)

        if program.is_active != is_active:
            program.is_active = is_active

            program.save(
                update_fields=["is_active", "updated_at"],
            )
            record("academic.catalog_status", program, actor=actor,
                   previous={"is_active": not is_active}, new={"is_active": is_active})

        return program

    # ---------------------------------------------------------
    # ENROLLMENT COORDINATION
    # ---------------------------------------------------------

    @staticmethod
    def lock_for_enrollment(program: Program) -> Program:
        """
        Lock an available program for a new enrollment relationship.

        The enrollment service must call this inside its own
        transaction so the shared locks remain held until the
        enrollment has been saved.

        Authorization remains the enrollment service's responsibility.
        """

        if not transaction.get_connection().in_atomic_block:
            raise RuntimeError(
                "Program enrollment locks require an active transaction."
            )

        program, _, _, _ = ProgramService._lock_program(
            program,
            mode="shared",
        )

        if not Program.objects.available_for_enrollment().filter(
            pk=program.pk,
        ).exists():
            raise ValidationError({
                "program": [
                    "Select an active program with active catalog records.",
                ],
            })

        return program

    # ---------------------------------------------------------
    # DELETE
    # ---------------------------------------------------------

    @staticmethod
    def deletion_block_reason(program: Program) -> str:
        """Explain why permanent deletion is not currently permitted."""

        if program.is_active:
            return "Deactivate the program before deleting it."

        if program.student_enrollments.exists():
            return (
                "A program with enrollment history "
                "cannot be deleted."
            )
        if program.student_academic_references.exists():
            return "A program referenced by students cannot be deleted."

        return ""

    @staticmethod
    @transaction.atomic
    def delete(
        *,
        actor,
        program: Program,
    ) -> None:
        """Permanently remove an inactive, unreferenced program."""

        ProgramService._require_permission(actor)

        program, _, _, _ = ProgramService._lock_program(program)

        blocked_reason = ProgramService.deletion_block_reason(
            program,
        )

        if blocked_reason:
            raise ConflictError(blocked_reason)

        try:
            record("academic.catalog_deleted", program, actor=actor)
            program.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This program is referenced by other records."
            ) from exc
