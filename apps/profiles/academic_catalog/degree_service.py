
"""Domain operations for academic degree management."""

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import IntegrityError, transaction
from django.db.models.deletion import (
    ProtectedError,
    RestrictedError,
)

from apps.core.audit.services import record
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.student.models.degree import Degree


class DegreeService:
    """Manage academic qualifications and their operational status."""

    @staticmethod
    def _require_permission(actor) -> None:
        """Enforce authorization independently of the calling view."""

        if not AcademicPolicy.can_manage_academic_catalog(current_actor(actor, lock=True)):
            raise PermissionDenied(
                "You do not have permission to manage academic degrees."
            )

    @staticmethod
    def _lock(degree: Degree) -> Degree:
        """Reload the latest degree state under a database row lock."""

        try:
            return Degree.objects.select_for_update().get(
                pk=degree.pk,
            )

        except Degree.DoesNotExist as exc:
            raise NotFoundError(
                "The requested degree no longer exists."
            ) from exc

    @staticmethod
    def _save(degree: Degree) -> Degree:
        """Validate and persist a degree with domain-level errors."""

        try:
            degree.full_clean()

            # A savepoint lets us translate database constraint
            # errors without leaving the transaction unusable.
            with transaction.atomic():
                degree.save()

        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The degree could not be saved because "
                "it conflicts with an existing record."
            ) from exc

        return degree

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
        academic_level: str,
        duration_years: int | None = None,
    ) -> Degree:
        """Create a new active academic qualification."""

        DegreeService._require_permission(actor)

        degree = Degree(
            code=code.strip(),
            name=name.strip(),
            academic_level=academic_level,
            duration_years=duration_years,
            is_active=True,
        )

        degree = DegreeService._save(degree)
        record("academic.catalog_created", degree, actor=actor)
        return degree

    # ---------------------------------------------------------
    # UPDATE
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def update(
        *,
        actor,
        degree: Degree,
        code: str,
        name: str,
        academic_level: str,
        duration_years: int | None = None,
    ) -> Degree:
        """Update qualification details without changing status."""

        DegreeService._require_permission(actor)

        degree = DegreeService._lock(degree)

        degree.code = code.strip()
        degree.name = name.strip()
        degree.academic_level = academic_level
        degree.duration_years = duration_years

        degree = DegreeService._save(degree)
        record("academic.catalog_updated", degree, actor=actor)
        return degree

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def set_active(
        *,
        actor,
        degree: Degree,
        is_active: bool,
    ) -> Degree:
        """Activate or deactivate an existing degree."""

        DegreeService._require_permission(actor)

        degree = DegreeService._lock(degree)

        if degree.is_active != is_active:
            degree.is_active = is_active

            degree.save(
                update_fields=[
                    "is_active",
                    "updated_at",
                ],
            )
            record("academic.catalog_status", degree, actor=actor,
                   previous={"is_active": not is_active}, new={"is_active": is_active})

        return degree

    # ---------------------------------------------------------
    # DELETE
    # ---------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def delete(
        *,
        actor,
        degree: Degree,
    ) -> None:
        """Permanently remove an inactive, unreferenced degree."""

        DegreeService._require_permission(actor)

        degree = DegreeService._lock(degree)

        if degree.is_active:
            raise ConflictError(
                "Deactivate the degree before deleting it."
            )

        # Programs must retain their academic qualification,
        # including programs that are no longer active.
        if degree.programs.exists():
            raise ConflictError(
                "A degree referenced by academic programs "
                "cannot be deleted."
            )

        try:
            record("academic.catalog_deleted", degree, actor=actor)
            degree.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This degree is referenced by other records."
            ) from exc
