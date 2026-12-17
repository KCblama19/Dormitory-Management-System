from datetime import date

from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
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
from apps.profiles.student.models.academic_year import AcademicYear
from django.db.models.deletion import ProtectedError, RestrictedError


class AcademicYearService:
    """Manage academic years and their administrative status changes."""

    @staticmethod
    @transaction.atomic
    def create(
        *,
        actor: AbstractBaseUser,
        name: str,
        start_date: date,
        end_date: date,
        is_active: bool = True,
        is_current: bool = False,
    ) -> AcademicYear:
        """Create an academic year and optionally make it current."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_create_academic_year(actor):
            raise PermissionDenied("You do not have permission to create academic years.")

        year = AcademicYear(
            name=(name or "").strip(),
            start_date=start_date,
            end_date=end_date,
            is_active=is_active,
        )
        AcademicYearService._save_details(year)

        if is_current:
            year = AcademicYearService._make_current(year)

        record("academic.year_create", year, actor=actor)
        return year

    @staticmethod
    @transaction.atomic
    def update(
        *,
        actor: AbstractBaseUser,
        academic_year: AcademicYear,
        name: str,
        start_date: date,
        end_date: date,
    ) -> AcademicYear:
        """Update the name and dates while preserving the current status."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_update_academic_year(actor, academic_year):
            raise PermissionDenied("You do not have permission to edit this academic year.")

        year = AcademicYearService._lock(academic_year)
        year.name = (name or "").strip()
        year.start_date = start_date
        year.end_date = end_date
        AcademicYearService._save_details(year)
        record("academic.year_update", year, actor=actor)
        return year

    @staticmethod
    @transaction.atomic
    def activate(
        *, actor: AbstractBaseUser, academic_year: AcademicYear
    ) -> AcademicYear:
        """Make an academic year available for use."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_activate_academic_year(actor, academic_year):
            raise PermissionDenied("You do not have permission to activate this academic year.")

        year = AcademicYearService._lock(academic_year)
        if not year.is_active:
            year.is_active = True
            year.save(update_fields=["is_active", "updated_at"])
            record("academic.year_activate", year, actor=actor, previous={"is_active": False}, new={"is_active": True})
        return year

    @staticmethod
    @transaction.atomic
    def deactivate(
        *, actor: AbstractBaseUser, academic_year: AcademicYear
    ) -> AcademicYear:
        """Deactivate a year after checking its current status in the database."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_deactivate_academic_year(actor, academic_year):
            raise PermissionDenied("You do not have permission to deactivate this academic year.")

        year = AcademicYearService._lock(academic_year)
        if year.is_current:
            raise ConflictError("The current academic year cannot be deactivated.")

        if year.is_active:
            year.is_active = False
            year.save(update_fields=["is_active", "updated_at"])
            record("academic.year_deactivate", year, actor=actor, previous={"is_active": True}, new={"is_active": False})
        return year

    @staticmethod
    @transaction.atomic
    def set_current(
        *, actor: AbstractBaseUser, academic_year: AcademicYear
    ) -> AcademicYear:
        """Make an active year current and clear the previous current year."""
        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_set_current_academic_year(actor, academic_year):
            raise PermissionDenied(
                "You do not have permission to change the current academic year."
            )

        academic_year = AcademicYearService._make_current(academic_year)
        record("academic.year_set_current", academic_year, actor=actor)
        return academic_year

    @staticmethod
    @transaction.atomic
    def delete(
        *,
        actor: AbstractBaseUser,
        academic_year: AcademicYear,
    ) -> None:
        """Delete an inactive academic year without academic history."""

        actor = current_actor(actor, lock=True)
        if not AcademicPolicy.can_delete_academic_year(
            actor,
            academic_year,
        ):
            raise PermissionDenied(
                "You do not have permission to delete academic years."
            )

        year = AcademicYearService._lock(academic_year)

        if year.is_current:
            raise ConflictError(
                "The current academic year cannot be deleted."
            )

        if year.is_active:
            raise ConflictError(
                "Deactivate the academic year before deleting it."
            )

        if (
            year.student_enrollments.exists()
            or year.campus_assignments.exists()
        ):
            raise ConflictError(
                "An academic year with enrollment or campus "
                "assignment records cannot be deleted."
            )
        if year.student_admission_references.exists():
            raise ConflictError("An academic year recorded as an admission cohort cannot be deleted.")

        try:
            year.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This academic year is referenced by other records."
            ) from exc
    
    @staticmethod
    def lock_for_reference(
        academic_year: AcademicYear,
        *,
        require_active: bool = False,
    ) -> AcademicYear:
        """
        Protect an academic year while another record references it.

        The caller must already own an active transaction. The shared
        lock remains held until that transaction finishes.
        """

        try:
            year = get_locked_instance(
                AcademicYear,
                academic_year.pk,
                mode="shared",
            )

        except AcademicYear.DoesNotExist as exc:
            raise ValidationError({
                "academic_year": [
                    "The selected academic year no longer exists.",
                ],
            }) from exc

        if require_active and not year.is_active:
            raise ValidationError({
                "academic_year": [
                    "Select an active academic year.",
                ],
            })

        return year
       
    @staticmethod
    def _lock(academic_year: AcademicYear) -> AcademicYear:
        """Reload the target inside the caller's transaction and lock its row."""
        try:
            return AcademicYear.objects.select_for_update().get(pk=academic_year.pk)
        except AcademicYear.DoesNotExist as exc:
            raise NotFoundError("This academic year no longer exists.") from exc

    @staticmethod
    def _save_details(year: AcademicYear) -> None:
        """Validate calendar details and report a concurrent duplicate name."""
        duplicate_name = AcademicYear.objects.filter(name__iexact=year.name).exclude(pk=year.pk)

        if duplicate_name.exists():
            raise ConflictError(f"Academic year '{year.name}' already exists.")

        try:
            year.full_clean()
            with transaction.atomic():
                if year.pk is None:
                    year.save()
                else:
                    year.save(update_fields=["name", "start_date", "end_date", "updated_at"])
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        except IntegrityError as exc:
            if duplicate_name.exists():
                raise ConflictError(f"Academic year '{year.name}' already exists.") from exc
            raise

    @staticmethod
    def _make_current(year: AcademicYear) -> AcademicYear:
        """Lock the current and target year in primary-key order before switching."""
        locked = list(AcademicYear.objects.select_for_update().filter(
            Q(is_current=True) | Q(pk=year.pk),
        ).order_by("pk"))
        year = next((candidate for candidate in locked if candidate.pk == year.pk), None)
        if year is None:
            raise NotFoundError("This academic year no longer exists.")
        if not year.is_active:
            raise ValidationError("Only an active academic year can become current.")
        if year.is_current:
            return year

        try:
            AcademicYear.objects.filter(pk__in=[
                candidate.pk for candidate in locked if candidate.is_current
            ]).update(
                is_current=False,
                updated_at=timezone.now(),
            )
            year.is_current = True
            year.save(update_fields=["is_current", "updated_at"])
        except IntegrityError as exc:
            # A concurrent switch may commit a different current year before
            # this transaction saves. The unique constraint decides the winner.
            diagnostics = getattr(exc.__cause__, "diag", None)
            if getattr(diagnostics, "constraint_name", None) == "only_one_current_academic_year":
                raise ConflictError("The current academic year changed. Please try again.") from exc
            raise
        return year
