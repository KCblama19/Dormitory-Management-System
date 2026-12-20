from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError as DjangoValidationError

# MODELS
from apps.core.audit.services import record
from apps.university.models import University

# DATABASE LOCKING
from apps.core.db.locking import get_locked_instance

# POLICIES
from apps.core.policies import AccommodationPolicy

# APPLICATION EXCEPTIONS
from apps.core.exceptions import (
    PermissionDenied,
    ValidationError,
    ConflictError,
    NotFoundError,
)
from django.db.models.deletion import ProtectedError, RestrictedError


class UniversityService:
    """
    Handles university creation and operational state changes.

    University is the top-level resource in the accommodation hierarchy.
    Its exclusive lock coordinates operations on dependent campuses.
    """

    # =========================================================
    # PRIVATE HELPERS
    # =========================================================

    @staticmethod
    def _get_locked_university(university, mode="exclusive"):
        """Retrieve the latest University record under the requested lock."""
        try:
            return get_locked_instance(
                University,
                university.pk,
                mode=mode,
            )
        except University.DoesNotExist as exc:
            raise NotFoundError(
                "The requested university could not be found."
            ) from exc

    @staticmethod
    def _save_university(university):
        """Validate and persist a University, translating database errors."""
        try:
            with transaction.atomic():
                university.full_clean()
                university.save()

        except DjangoValidationError as exc:
            messages = (
                "; ".join(
                    f"{field}: {', '.join(errors)}"
                    for field, errors in exc.message_dict.items()
                )
                if hasattr(exc, "message_dict")
                else "; ".join(exc.messages)
            )
            raise ValidationError(messages) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The university could not be saved because its "
                "code or name conflicts with an existing record."
            ) from exc

        return university

    # =========================================================
    # CREATE
    # =========================================================

    @staticmethod
    @transaction.atomic
    def create_university(
        *,
        actor,
        code: str,
        name: str,
        website: str = "",
        is_active=True,
        default_timezone: str = "",
    ) -> University:
        if not AccommodationPolicy.can_create_university(actor):
            raise PermissionDenied(
                "Only administrators can create universities."
            )

        code = code.strip()
        name = name.strip()
        website = website.strip()

        if not code:
            raise ValidationError(
                "University should have a code."
            )

        if not name:
            raise ValidationError(
                "University should have a name."
            )

        university = University(
            code=code,
            name=name,
            website=website,
            is_active=is_active,
            default_timezone=default_timezone,
        )

        university = UniversityService._save_university(university)
        record("institution.university_create", university, actor=actor)
        return university

    # =========================================================
    # UPDATE
    # =========================================================

    @staticmethod
    @transaction.atomic
    def update_university(
        *,
        actor,
        university: University,
        code: str,
        name: str,
        website: str = "",
        default_timezone: str | None = None,
    ) -> University:
        """Update university details without changing operational status."""

        if not AccommodationPolicy.can_update_university(
            actor,
            university,
        ):
            raise PermissionDenied(
                "You do not have permission to update this university."
            )

        # Reload the latest record so concurrent status operations
        # cannot be overwritten by an outdated university instance.
        university = UniversityService._get_locked_university(
            university,
            mode="exclusive",
        )

        university.code = code.strip()
        university.name = name.strip()
        university.website = website.strip()
        if default_timezone is not None:
            university.default_timezone = default_timezone

        university = UniversityService._save_university(university)
        record("institution.university_update", university, actor=actor)
        return university
    
    # =========================================================
    # ACTIVATE
    # =========================================================

    @staticmethod
    @transaction.atomic
    def activate_university(
        *,
        actor,
        university: University,
    ) -> University:
        university = UniversityService._get_locked_university(
            university,
            mode="exclusive",
        )

        if not AccommodationPolicy.can_activate_university(
            actor,
            university,
        ):
            raise PermissionDenied(
                "You do not have permission to activate this university."
            )

        if university.is_active:
            raise ValidationError(
                "This university is already active."
            )

        university.is_active = True

        university = UniversityService._save_university(university)
        record("institution.university_activate", university, actor=actor)
        return university

    # =========================================================
    # DEACTIVATE
    # =========================================================

    @staticmethod
    @transaction.atomic
    def deactivate_university(
        *,
        actor,
        university: University,
    ) -> University:
        university = UniversityService._get_locked_university(
            university,
            mode="exclusive",
        )

        if not AccommodationPolicy.can_deactivate_university(
            actor,
            university,
        ):
            raise PermissionDenied(
                "You do not have permission to deactivate this university."
            )

        if not university.is_active:
            raise ValidationError(
                "This university is already inactive."
            )

        # Campus creation and activation acquire a shared University lock.
        # This exclusive lock prevents either operation from passing its
        # parent-state check while University deactivation is in progress.
        if university.campuses.active().exists():
            raise ValidationError(
                "University cannot be deactivated while it "
                "has active campuses."
            )

        university.is_active = False

        university = UniversityService._save_university(university)
        record("institution.university_deactivate", university, actor=actor)
        return university
    
    # =========================================================
    # DELETE
    # =========================================================

    @staticmethod
    @transaction.atomic
    def delete_university(
        *,
        actor,
        university: University,
    ) -> None:
        """Permanently remove an inactive, unreferenced university."""

        if not AccommodationPolicy.can_delete_university(
            actor,
            university,
        ):
            raise PermissionDenied(
                "You do not have permission to delete this university."
            )

        # Acquire an exclusive lock to coordinate deletion
        # with campus creation and university status changes.
        university = UniversityService._get_locked_university(
            university,
            mode="exclusive",
        )

        if university.is_active:
            raise ConflictError(
                "Deactivate the university before deleting it."
            )

        # Preserve all dependent campuses, regardless of their status.
        if university.campuses.exists():
            raise ConflictError(
                "A university with associated campuses cannot be deleted."
            )

        try:
            university.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This university is referenced by other records."
            ) from exc
