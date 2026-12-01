from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.core.policies import StaffPolicy
from apps.profiles.staff.models.staff_models import Staff


class StaffService:
    """Create staff profiles and manage their responsibilities and account access."""

    @staticmethod
    @transaction.atomic
    def create_staff(
        *,
        actor: User,
        user: User,
        staff_id: str,
        first_name: str,
        middle_name: str,
        last_name: str,
        gender: Gender,
        building: Building,
        role: str = Staff.Role.BUILDING_STAFF,
    ) -> Staff:
        """Link a complete staff profile to an already-provisioned staff account."""
        if not StaffPolicy.can_create_staff(actor, building):
            raise PermissionDenied("You do not have permission to create staff in this building.")

        user = StaffService._lock_staff_account(user.pk)
        staff_id = staff_id.strip()

        StaffService._check_duplicate_profile(user, staff_id)
        staff = Staff(
            user=user,
            staff_id=staff_id,
            first_name=first_name.strip(),
            middle_name=middle_name.strip(),
            last_name=last_name.strip(),
            gender=gender,
            building=building,
            role=role,
        )

        try:
            with transaction.atomic():
                return StaffService._save(staff)
        except IntegrityError:
            StaffService._check_duplicate_profile(user, staff_id)
            raise

    @staticmethod
    @transaction.atomic
    def update_staff(
        *,
        actor: User,
        staff: Staff,
        first_name: str,
        middle_name: str,
        last_name: str,
        gender: Gender,
    ) -> Staff:
        """
        Correct authorized institutional personal information.

        Identity corrections must not modify building placement,
        operational roles, authentication accounts, or profile status.
        """

        # Reject unauthorized callers before acquiring a database lock.
        if not StaffPolicy.can_correct_staff_identity(actor, staff):
            raise PermissionDenied(
                "You do not have permission to correct this staff identity."
            )

        staff = StaffService._lock_staff_for_management(
            actor=actor,
            staff=staff,
        )

        # Recheck authorization against the freshly locked profile.
        # The target's role or building may have changed since retrieval.
        if not StaffPolicy.can_correct_staff_identity(actor, staff):
            raise PermissionDenied(
                "You do not have permission to correct this staff identity."
            )

        staff.first_name = first_name.strip()
        staff.middle_name = middle_name.strip()
        staff.last_name = last_name.strip()
        staff.gender = gender

        return StaffService._save(
            staff,
            (
                "first_name",
                "middle_name",
                "last_name",
                "gender",
            ),
        )
        
    @staticmethod
    @transaction.atomic
    def assign_staff_to_building(
        *,
        actor: User,
        staff: Staff,
        building: Building,
        role: str | None = None,
    ) -> Staff:
        """Assign the staff member within the actor's permitted building scope."""
        staff = StaffService._lock_staff_for_management(
    actor=actor,
    staff=staff,
)
        if not (
            StaffPolicy.can_assign_staff_to_building(actor, building)
            and StaffPolicy.can_transfer_staff(actor, staff, building)
        ):
            raise PermissionDenied("You do not have permission to make this building assignment.")

        return StaffService._set_placement(actor, staff, building, role)

    @staticmethod
    @transaction.atomic
    def transfer_staff(
        *,
        actor: User,
        staff: Staff,
        new_building: Building,
        new_role: str | None = None,
    ) -> Staff:
        """Transfer a profile to a permitted destination building."""
        staff = StaffService._lock_staff_for_management(
    actor=actor,
    staff=staff,
)
        if not StaffPolicy.can_transfer_staff(actor, staff, new_building):
            raise PermissionDenied("You do not have permission to make this staff transfer.")

        return StaffService._set_placement(actor, staff, new_building, new_role)

    @staticmethod
    @transaction.atomic
    def change_role(*, actor: User, staff: Staff, role: str) -> Staff:
        """Set a staff member's operational role."""
        staff = StaffService._lock_staff_for_management(
    actor=actor,
    staff=staff,
)
        if not StaffPolicy.can_change_staff_role(actor, staff):
            raise PermissionDenied("You do not have permission to change this staff role.")

        staff.role = role
        return StaffService._save(staff, ("role",))

    @staticmethod
    @transaction.atomic
    def activate_staff(*, actor: User, staff: Staff) -> Staff:
        """Set the profile and the linked account to active."""
        staff = StaffService._lock_staff_for_management(
    actor=actor,
    staff=staff,
)
        if not StaffPolicy.can_activate_staff(actor, staff):
            raise PermissionDenied("You do not have permission to activate this staff profile.")

        return StaffService._set_status(
            staff,
            profile_status=Staff.Status.ACTIVE,
            account_status=User.AccountStatus.ACTIVE,
        )

    @staticmethod
    @transaction.atomic
    def deactivate_staff(*, actor: User, staff: Staff) -> Staff:
        """Set the profile to inactive and lock the linked account."""
        staff = StaffService._lock_staff_for_management(
    actor=actor,
    staff=staff,
)
        if not StaffPolicy.can_deactivate_staff(actor, staff):
            raise PermissionDenied("You do not have permission to deactivate this staff profile.")

        return StaffService._set_status(
            staff,
            profile_status=Staff.Status.INACTIVE,
            account_status=User.AccountStatus.LOCKED,
        )

    @staticmethod
    def _lock_staff(staff: Staff) -> Staff:
        """Reload the profile before checking policies or applying a change."""
        try:
            return Staff.objects.select_for_update().get(pk=staff.pk)
        except Staff.DoesNotExist as exc:
            raise NotFoundError("This staff profile no longer exists.") from exc
        
    @staticmethod
    def _lock_staff_for_management(
        *,
        actor: User,
        staff: Staff,
    ) -> Staff:
        """
        Reject actors without staff management authority before locking.

        The concrete operation must still check its target-specific
        permissions against the freshly loaded staff profile.
        """

        if not StaffPolicy.can_view_staff(actor):
            raise PermissionDenied(
                "You do not have permission to manage staff profiles."
            )

        return StaffService._lock_staff(staff)
    
    @staticmethod
    def _lock_staff_account(user_id: UUID) -> User:
        """Lock the linked account and check that it is a staff account."""
        try:
            user = User.objects.select_for_update().get(pk=user_id)
        except User.DoesNotExist as exc:
            raise NotFoundError("This staff account no longer exists.") from exc

        if user.account_type != User.AccountType.STAFF:
            raise ValidationError("The linked account must have account type STAFF.")
        return user

    @staticmethod
    def _check_duplicate_profile(user: User, staff_id: str) -> None:
        """Report which unique staff identifier is already in use."""
        if Staff.objects.filter(user=user).exists():
            raise ConflictError("This account already has a staff profile.")
        if Staff.objects.filter(staff_id=staff_id).exists():
            raise ConflictError(f"Staff ID '{staff_id}' already exists.")

    @staticmethod
    def _set_placement(
        actor: User, staff: Staff, building: Building, role: str | None
    ) -> Staff:
        """Save the building and any authorized role change."""
        if (
            role is not None
            and role != staff.role
            and not StaffPolicy.can_change_staff_role(actor, staff)
        ):
            raise PermissionDenied("You do not have permission to change this staff role.")

        staff.building = building
        if role is not None:
            staff.role = role
        return StaffService._save(staff, ("building", "role"))

    @staticmethod
    def _set_status(
        staff: Staff,
        *,
        profile_status: Staff.Status,
        account_status: User.AccountStatus,
    ) -> Staff:
        """Save profile and account states in the caller's transaction."""
        user = StaffService._lock_staff_account(staff.user_id)
        staff.status = profile_status
        StaffService._save(staff, ("status",))

        user.accountStatus = account_status
        user.is_active = account_status == User.AccountStatus.ACTIVE

        try:
            user.save(update_fields=("accountStatus", "is_active"))
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        staff.user = user
        return staff

    @staticmethod
    def _save(staff: Staff, fields: tuple[str, ...] = ()) -> Staff:
        """Validate a profile and convert a manager-slot race into a conflict."""
        try:
            if (
                staff.role == Staff.Role.BUILDING_MANAGER
                and staff.status == Staff.Status.ACTIVE
                and Staff.objects.for_building(staff.building_id)
                .managers()
                .filter(status=Staff.Status.ACTIVE)
                .exclude(pk=staff.pk)
                .exists()
            ):
                raise ConflictError("This building already has an active manager.")

            staff.full_clean()
            staff.save(update_fields=(*fields, "updated_at") if fields else None)
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        except IntegrityError as exc:
            diagnostics = getattr(exc.__cause__, "diag", None)
            if getattr(diagnostics, "constraint_name", None) == "unique_active_building_manager":
                raise ConflictError("This building already has an active manager.") from exc
            raise

        return staff
