
"""Domain operations for academic major management."""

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
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major


class MajorService:
    """Manage academic majors and their departmental relationships."""

    # ---------------------------------------------------------
    # PRIVATE HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def _require_permission(actor) -> None:
        """Enforce authorization for every major operation."""

        if not AcademicPolicy.can_manage_academic_catalog(current_actor(actor, lock=True)):
            raise PermissionDenied(
                "You do not have permission to manage majors."
            )

    @staticmethod
    def _lock_department(department_id: int) -> Department:
        """Coordinate major operations with department lifecycle changes."""

        try:
            return get_locked_instance(
                Department,
                department_id,
                mode="shared",
            )

        except Department.DoesNotExist as exc:
            raise NotFoundError(
                "The selected department no longer exists."
            ) from exc

    @staticmethod
    def _lock_major(
        major: Major,
        *,
        destination_department_id: int | None = None,
    ) -> tuple[Major, dict[int, Department]]:
        """
        Lock the affected departments before locking the major.

        Read the current parent from the database rather than trusting
        the caller's instance, which may be stale or modified by a form.
        """

        try:
            current_department_id = (
                Major.objects.values_list(
                    "department_id",
                    flat=True,
                ).get(pk=major.pk)
            )

        except Major.DoesNotExist as exc:
            raise NotFoundError(
                "The requested major no longer exists."
            ) from exc

        department_ids = {current_department_id}

        if destination_department_id is not None:
            department_ids.add(destination_department_id)

        # Deterministic ordering prevents opposite-direction moves
        # from acquiring department locks in conflicting orders.
        departments = {
            department_id: MajorService._lock_department(
                department_id,
            )
            for department_id in sorted(department_ids)
        }

        try:
            locked_major = get_locked_instance(
                Major,
                major.pk,
                mode="exclusive",
            )

        except Major.DoesNotExist as exc:
            raise NotFoundError(
                "The requested major no longer exists."
            ) from exc

        # A concurrent operation may have moved the major between
        # the initial parent lookup and acquisition of its row lock.
        if locked_major.department_id != current_department_id:
            raise ConflictError(
                "The major's department changed during this "
                "operation. Please retry."
            )

        return locked_major, departments

    @staticmethod
    def _require_active_department(
        department: Department,
    ) -> None:
        """Reject new relationships with unavailable departments."""

        if not department.is_active:
            raise ValidationError(
                "Select an active department."
            )

    @staticmethod
    def _save(major: Major) -> Major:
        """Validate and persist a major using domain exceptions."""

        try:
            major.full_clean()

            with transaction.atomic():
                major.save()

        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The major could not be saved because "
                "it conflicts with an existing record."
            ) from exc

        return major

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
        department: Department,
    ) -> Major:
        """Create an active major under an active department."""

        MajorService._require_permission(actor)

        if department is None or department.pk is None:
            raise ValidationError("Select a valid department.")

        department = MajorService._lock_department(
            department.pk,
        )

        MajorService._require_active_department(department)

        major = Major(
            code=code.strip(),
            name=name.strip(),
            department=department,
            is_active=True,
        )

        major = MajorService._save(major)
        record("academic.catalog_created", major, actor=actor)
        return major

    # ---------------------------------------------------------
    # UPDATE
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def update(
        *,
        actor,
        major: Major,
        code: str,
        name: str,
        department: Department,
    ) -> Major:
        """
        Update major details while preserving operational status.

        Department changes are allowed only when no program
        references the major.
        """

        MajorService._require_permission(actor)

        if department is None or department.pk is None:
            raise ValidationError("Select a valid department.")

        destination_id = department.pk

        major, departments = MajorService._lock_major(
            major,
            destination_department_id=destination_id,
        )

        destination = departments[destination_id]

        if major.department_id != destination_id:

            MajorService._require_active_department(destination)

            if major.programs.exists():
                raise ConflictError(
                    "A major referenced by academic programs "
                    "cannot be moved to another department."
                )

            major.department = destination

        major.code = code.strip()
        major.name = name.strip()

        major = MajorService._save(major)
        record("academic.catalog_updated", major, actor=actor)
        return major

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def set_active(
        *,
        actor,
        major: Major,
        is_active: bool,
    ) -> Major:
        """Activate or deactivate a major without modifying its programs."""

        MajorService._require_permission(actor)

        major, departments = MajorService._lock_major(major)

        if is_active:
            MajorService._require_active_department(
                departments[major.department_id],
            )

        if major.is_active != is_active:
            major.is_active = is_active

            major.save(
                update_fields=["is_active", "updated_at"],
            )
            record("academic.catalog_status", major, actor=actor,
                   previous={"is_active": not is_active}, new={"is_active": is_active})

        return major

    # ---------------------------------------------------------
    # DELETE
    # ---------------------------------------------------------

    @staticmethod
    def deletion_block_reason(major: Major) -> str:
        """Explain whether permanent removal is currently permitted."""

        if major.is_active:
            return "Deactivate the major before deleting it."

        if major.programs.exists():
            return (
                "A major referenced by academic programs "
                "cannot be deleted."
            )

        return ""

    @staticmethod
    @transaction.atomic
    def delete(
        *,
        actor,
        major: Major,
    ) -> None:
        """Permanently remove an inactive, unreferenced major."""

        MajorService._require_permission(actor)

        major, _ = MajorService._lock_major(major)

        blocked_reason = MajorService.deletion_block_reason(major)

        if blocked_reason:
            raise ConflictError(blocked_reason)

        try:
            record("academic.catalog_deleted", major, actor=actor)
            major.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This major is referenced by other records."
            ) from exc
