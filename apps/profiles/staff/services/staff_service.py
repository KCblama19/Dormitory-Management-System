from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from apps.core.db.locking import get_locked_instance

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
        if role not in Staff.Role.values:
            raise ValidationError(
                {"role": ["Select a valid staff role."]}
            )

        if not StaffPolicy.can_create_staff_with_role(
            actor,
            building,
            role,
        ):
            raise PermissionDenied(
                "You do not have permission to create staff "
                "with this role in the selected building."
            )

        user = StaffService._lock_staff_account(user.pk)
        building = StaffService._get_active_building(building)

        staff_id = staff_id.strip()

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
    def assign_staff_to_building(
        *,
        actor: User,
        staff: Staff,
        building: Building,
        role: str | None = None,
        expected_role: str | None = None,
        expected_building_id: int | None = None,
    ) -> Staff:
        """
        Preserve the existing placement service interface.

        Every staff profile already has a building, so assigning an
        existing profile follows the same rules as transferring it.
        """

        if not StaffPolicy.can_assign_staff_to_building(
            actor,
            building,
        ):
            raise PermissionDenied(
                "You do not have permission to assign staff to buildings."
            )

        return StaffService.transfer_staff(
            actor=actor,
            staff=staff,
            new_building=building,
            new_role=role,
            expected_role=expected_role,
            expected_building_id=expected_building_id,
        )
        
    @staticmethod
    @transaction.atomic
    def transfer_staff(
        *,
        actor: User,
        staff: Staff,
        new_building: Building,
        new_role: str | None = None,
        expected_role: str | None = None,
        expected_building_id: int | None = None,
    ) -> Staff:
        """
        Transfer staff responsibility while preserving identity and status.

        The existing role is retained unless an authorized internal
        caller explicitly requests a different role.
        """

        if not StaffPolicy.can_transfer_staff(
            actor,
            staff,
            new_building,
        ):
            raise PermissionDenied(
                "You do not have permission to transfer staff."
            )

        staff = StaffService._lock_staff_for_management(
            actor=actor,
            staff=staff,
        )

        StaffService._check_expected_responsibility(
            staff,
            expected_role=expected_role,
            expected_building_id=expected_building_id,
        )

        return StaffService._set_placement(
            actor,
            staff,
            new_building,
            new_role,
        )
        
    @staticmethod
    @transaction.atomic
    def change_role(
        *,
        actor: User,
        staff: Staff,
        role: str,
        expected_role: str | None = None,
        expected_building_id: int | None = None,
    ) -> Staff:
        """Change operational authority without modifying account access."""

        if not StaffPolicy.can_change_staff_role(actor, staff):
            raise PermissionDenied(
                "You do not have permission to change staff roles."
            )

        if role not in Staff.Role.values:
            raise ValidationError(
                {"role": ["Select a valid staff role."]}
            )

        staff = StaffService._lock_staff_for_management(
            actor=actor,
            staff=staff,
        )

        StaffService._check_expected_responsibility(
            staff,
            expected_role=expected_role,
            expected_building_id=expected_building_id,
        )

        if staff.role == role:
            return staff

        # Appointing a manager requires an active building. Demotion
        # remains available even when the building is inactive.
        if role == Staff.Role.BUILDING_MANAGER:
            StaffService._get_active_building(staff.building)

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
        actor: User,
        staff: Staff,
        building: Building,
        role: str | None,
    ) -> Staff:
        """Apply a validated building placement and optional role change."""

        target_role = staff.role if role is None else role

        if target_role not in Staff.Role.values:
            raise ValidationError(
                {"role": ["Select a valid staff role."]}
            )

        if (
            target_role != staff.role
            and not StaffPolicy.can_change_staff_role(actor, staff)
        ):
            raise PermissionDenied(
                "You do not have permission to change this staff role."
            )

        building_changed = staff.building_id != building.pk
        role_changed = staff.role != target_role

        if not building_changed and not role_changed:
            return staff

        if building_changed or target_role == Staff.Role.BUILDING_MANAGER:
            building = StaffService._get_active_building(building)

        staff.building = building
        staff.role = target_role

        return StaffService._save(
            staff,
            ("building", "role"),
        )
        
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

    @staticmethod
    def _get_active_building(building: Building) -> Building:
        """
        Reload and protect a destination building during a staff operation.

        The shared lock prevents concurrent building deactivation while
        allowing compatible operations to use the same building.
        """

        try:
            building = get_locked_instance(
                Building,
                building.pk,
                mode="shared",
            )

        except Building.DoesNotExist as exc:
            raise NotFoundError(
                "The selected building no longer exists."
            ) from exc

        if not building.is_active:
            raise ConflictError(
                "The selected building is inactive."
            )

        return building

    @staticmethod
    def _check_expected_responsibility(
        staff: Staff,
        *,
        expected_role: str | None = None,
        expected_building_id: int | None = None,
    ) -> None:
        """
        Reject operations based on an outdated responsibility snapshot.

        Interactive forms provide both expected values. Internal callers
        may omit them when no prior confirmation is involved.
        """

        if (
            expected_role is not None
            and staff.role != expected_role
        ):
            raise ConflictError(
                "The staff member's role has changed since you opened "
                "the confirmation. Review the current responsibility."
            )

        if (
            expected_building_id is not None
            and staff.building_id != expected_building_id
        ):
            raise ConflictError(
                "The assigned building has changed since you opened "
                "the confirmation. Review the current responsibility."
            )