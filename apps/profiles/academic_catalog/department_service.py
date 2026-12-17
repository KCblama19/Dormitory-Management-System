
"""Domain operations for academic department management."""

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError, RestrictedError

from apps.core.audit.services import record
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.student.models.department import Department


class DepartmentService:
    """Manage academic departments and their operational lifecycle."""

    @staticmethod
    def _require_permission(actor) -> None:
        """Enforce catalog authorization for every service operation."""

        if not AcademicPolicy.can_manage_academic_catalog(current_actor(actor, lock=True)):
            raise PermissionDenied(
                "You do not have permission to manage departments."
            )

    @staticmethod
    def _lock(department: Department) -> Department:
        """Retrieve the latest department state under an exclusive row lock."""

        try:
            return Department.objects.select_for_update().get(
                pk=department.pk,
            )

        except Department.DoesNotExist as exc:
            raise NotFoundError(
                "The requested department no longer exists."
            ) from exc

    @staticmethod
    def _save(department: Department) -> Department:
        """Validate and persist a department with domain-level errors."""

        try:
            department.full_clean()

            with transaction.atomic():
                department.save()

        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The department could not be saved because "
                "it conflicts with an existing record."
            ) from exc

        return department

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
    ) -> Department:
        """Create an active academic department."""

        DepartmentService._require_permission(actor)

        department = Department(
            code=code.strip(),
            name=name.strip(),
            is_active=True,
        )

        department = DepartmentService._save(department)
        record("academic.catalog_created", department, actor=actor)
        return department

    # ---------------------------------------------------------
    # UPDATE
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def update(
        *,
        actor,
        department: Department,
        code: str,
        name: str,
    ) -> Department:
        """Update department details without modifying its status."""

        DepartmentService._require_permission(actor)

        department = DepartmentService._lock(department)

        department.code = code.strip()
        department.name = name.strip()

        department = DepartmentService._save(department)
        record("academic.catalog_updated", department, actor=actor)
        return department

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def set_active(
        *,
        actor,
        department: Department,
        is_active: bool,
    ) -> Department:
        """
        Change department availability.

        Associated majors and programs remain unchanged. Enrollment
        availability is determined by the existing catalog queryset.
        """

        DepartmentService._require_permission(actor)

        department = DepartmentService._lock(department)

        if department.is_active != is_active:
            department.is_active = is_active

            department.save(
                update_fields=["is_active", "updated_at"],
            )
            record("academic.catalog_status", department, actor=actor,
                   previous={"is_active": not is_active}, new={"is_active": is_active})

        return department

    # ---------------------------------------------------------
    # DELETE
    # ---------------------------------------------------------

    @staticmethod
    def deletion_block_reason(department: Department) -> str:
        """
        Explain why a department cannot be permanently removed.

        An empty string indicates that no known dependency currently
        prevents deletion. The deletion operation checks again under
        a database lock.
        """

        if department.is_active:
            return "Deactivate the department before deleting it."

        if department.majors.exists():
            return (
                "A department with associated majors "
                "cannot be deleted."
            )

        return ""

    @staticmethod
    @transaction.atomic
    def delete(
        *,
        actor,
        department: Department,
    ) -> None:
        """Permanently remove an inactive, unreferenced department."""

        DepartmentService._require_permission(actor)

        department = DepartmentService._lock(department)

        blocked_reason = DepartmentService.deletion_block_reason(
            department,
        )

        if blocked_reason:
            raise ConflictError(blocked_reason)

        try:
            record("academic.catalog_deleted", department, actor=actor)
            department.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This department is referenced by other records."
            ) from exc
