from uuid import UUID
from dataclasses import dataclass
from django.contrib.admin.models import LogEntry
from django.db.models import Q
from django.db.models.deletion import ProtectedError, RestrictedError

from apps.core.audit.services import record
from apps.core.db.identity_references import get_identity_references
from apps.core.db.identity_locks import lock_institutional_identifier

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from apps.core.db.locking import get_locked_instance

from apps.accounts.models import User
from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender
from apps.core.policies import StaffPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.staff.models.staff_models import Staff



@dataclass(frozen=True)
class StaffStatusSnapshot:
    """Record the state shown to an actor before a lifecycle decision."""

    expected_profile_status: str
    expected_account_status: str
    expected_is_active: bool
    expected_role: str
    expected_building_id: int

    @classmethod
    def from_staff(
        cls,
        staff: Staff,
        account: User,
    ) -> "StaffStatusSnapshot":
        return cls(
            expected_profile_status=staff.status,
            expected_account_status=account.accountStatus,
            expected_is_active=account.is_active,
            expected_role=staff.role,
            expected_building_id=staff.building_id,
        )
        
class StaffService:
    """Create staff profiles and manage their responsibilities and account access."""
    
    ACCOUNT_STATE_BY_PROFILE = {
        Staff.Status.ACTIVE: (
            User.AccountStatus.ACTIVE,
            True,
        ),
        Staff.Status.INACTIVE: (
            User.AccountStatus.LOCKED,
            False,
        ),
        Staff.Status.SUSPENDED: (
            User.AccountStatus.SUSPENDED,
            False,
        ),
    }

    STATUS_TRANSITIONS = {
        "activate": (
            frozenset({Staff.Status.INACTIVE}),
            Staff.Status.ACTIVE,
        ),
        "deactivate": (
            frozenset({Staff.Status.ACTIVE}),
            Staff.Status.INACTIVE,
        ),
        "suspend": (
            frozenset({
                Staff.Status.ACTIVE,
                Staff.Status.INACTIVE,
            }),
            Staff.Status.SUSPENDED,
        ),
        "restore": (
            frozenset({Staff.Status.SUSPENDED}),
            Staff.Status.ACTIVE,
        ),
    }
    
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

        actor, _ = StaffService._lock_management_context(
            actor=actor,
        )

        if not StaffPolicy.can_create_staff_with_role(
            actor,
            building,
            role,
        ):
            raise PermissionDenied(
                "Your staff creation authority has changed."
            )

        staff_id = str(staff_id).strip()

        lock_institutional_identifier(staff_id)

        # Reject an already assigned account before acquiring its lock.
        StaffService._check_duplicate_profile(user, staff_id)

        user = StaffService._lock_staff_account(user.pk)
        building = StaffService._get_active_building(building)

        # Repeat the uniqueness checks after locking because another
        # provisioning transaction may have completed in the meantime.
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
                staff = StaffService._save(staff)
                record("staff.provisioned", staff, actor=actor, building=staff.building)
                return staff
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

        actor, staff = StaffService._lock_management_context(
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

        staff = StaffService._save(
            staff,
            (
                "first_name",
                "middle_name",
                "last_name",
                "gender",
            ),
        )
        record("staff.profile_updated", staff, actor=actor, building=staff.building)
        return staff
        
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

        actor = current_actor(actor, lock=True)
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

        staff = StaffService._set_placement(
            actor,
            staff,
            new_building,
            new_role,
        )
        record("staff.placement_changed", staff, actor=actor, building=staff.building, new={"staff_role": staff.role, "building_id": staff.building_id})
        return staff
        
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

        actor = current_actor(actor, lock=True)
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

        staff = StaffService._save(staff, ("role",))
        record("staff.role_changed", staff, actor=actor, building=staff.building, new={"staff_role": staff.role})
        return staff
    
    @staticmethod
    def activate_staff(
        *,
        actor: User,
        staff: Staff,
        expected_state: StaffStatusSnapshot | None = None,
    ) -> Staff:
        return StaffService._transition_status(
            actor=actor,
            staff=staff,
            action="activate",
            expected_state=expected_state,
        )

    @staticmethod
    def deactivate_staff(
        *,
        actor: User,
        staff: Staff,
        expected_state: StaffStatusSnapshot | None = None,
    ) -> Staff:
        return StaffService._transition_status(
            actor=actor,
            staff=staff,
            action="deactivate",
            expected_state=expected_state,
        )

    @staticmethod
    def suspend_staff(
        *,
        actor: User,
        staff: Staff,
        expected_state: StaffStatusSnapshot | None = None,
    ) -> Staff:
        return StaffService._transition_status(
            actor=actor,
            staff=staff,
            action="suspend",
            expected_state=expected_state,
        )

    @staticmethod
    def restore_staff(
        *,
        actor: User,
        staff: Staff,
        expected_state: StaffStatusSnapshot | None = None,
    ) -> Staff:
        return StaffService._transition_status(
            actor=actor,
            staff=staff,
            action="restore",
            expected_state=expected_state,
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
    def _lock_management_context(
        *,
        actor: User,
        staff: Staff | None = None,
    ) -> tuple[User, Staff | None]:
        """
        Reload delegated management authority under database locks.

        Manager and target profiles are locked in primary-key order
        to reduce deadlock risk when multiple profiles are involved.

        The caller must already be inside transaction.atomic().
        """

        if not StaffPolicy.can_view_staff(actor):
            raise PermissionDenied(
                "You do not have permission to manage staff profiles."
            )

        # Global administrators do not have a building staff profile.
        # Preserve the existing administrator locking path.
        if StaffPolicy.is_global_admin(actor):
            actor = current_actor(actor, lock=True)
            if not StaffPolicy.is_global_admin(actor):
                raise PermissionDenied("Your staff management authority has changed.")
            target = (
                StaffService._lock_staff_for_management(
                    actor=actor,
                    staff=staff,
                )
                if staff is not None
                else None
            )

            return actor, target

        actor_profile_id = (
            Staff.objects.filter(user_id=actor.pk)
            .values_list("pk", flat=True)
            .first()
        )

        if actor_profile_id is None:
            raise PermissionDenied(
                "Your staff management authority is no longer available."
            )

        profile_ids = {actor_profile_id}

        if staff is not None:
            profile_ids.add(staff.pk)

        # Lock both profiles in a consistent order. Do not use the
        # actor's previously cached reverse one-to-one relationship.
        locked_profiles = {
            profile.pk: profile
            for profile in (
                Staff.objects.select_for_update()
                .filter(pk__in=profile_ids)
                .order_by("pk")
            )
        }

        actor_profile = locked_profiles.get(actor_profile_id)

        if (
            actor_profile is None
            or actor_profile.user_id != actor.pk
        ):
            raise PermissionDenied(
                "Your staff management authority is no longer available."
            )

        fresh_actor = (
            User.objects.select_for_update()
            .filter(pk=actor.pk)
            .first()
        )

        if fresh_actor is None:
            raise PermissionDenied(
                "Your authentication account no longer exists."
            )

        # Populate the relationship using the freshly locked profile.
        # Subsequent policy checks must use this account instance.
        fresh_actor.staff_profile = actor_profile

        if not StaffPolicy.is_building_manager(fresh_actor):
            raise PermissionDenied(
                "Your staff management authority has changed."
            )

        target = None

        if staff is not None:
            target = locked_profiles.get(staff.pk)

            if target is None:
                raise NotFoundError(
                    "This staff profile no longer exists."
                )

        return fresh_actor, target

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
        
        from apps.profiles.student.models.student_models import Student

        if Student.objects.filter(student_id=staff_id).exists():
            raise ConflictError(
                "This institutional ID is already assigned "
                "to a student."
            )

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
        user: User,
        profile_status: Staff.Status,
        account_status: User.AccountStatus,
    ) -> Staff:
        """
        Persist both lifecycle states inside the caller's transaction.

        The staff profile and linked account must already be locked
        and validated by the transition service.
        """

        staff.status = profile_status

        StaffService._save(
            staff,
            ("status",),
        )

        user.accountStatus = account_status
        user.is_active = (
            account_status == User.AccountStatus.ACTIVE
        )
        if not user.is_active:
            user.session_version += 1

        try:
            user.save(
                update_fields=("accountStatus", "is_active", "session_version"),
            )

        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc

        # Keep the returned profile's related account synchronized.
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
            
    @classmethod
    def status_is_consistent(
        cls,
        staff: Staff,
        account: User,
    ) -> bool:
        """Verify that the profile and account form a valid lifecycle state."""

        if (
            account.pk != staff.user_id
            or account.account_type != User.AccountType.STAFF
            or account.is_superuser
            or account.is_staff
        ):
            return False

        expected = cls.ACCOUNT_STATE_BY_PROFILE.get(staff.status)

        return expected == (
            account.accountStatus,
            account.is_active,
        )

    @classmethod
    def can_transition_status(
        cls,
        *,
        staff: Staff,
        account: User,
        action: str,
    ) -> bool:
        """
        Determine whether an operation is valid for the current state.

        This checks state compatibility, not actor authorization.
        """

        transition = cls.STATUS_TRANSITIONS.get(action)

        if transition is None:
            return False

        if not cls.status_is_consistent(staff, account):
            return False

        allowed_sources, _ = transition

        return staff.status in allowed_sources


    @classmethod
    @transaction.atomic
    def _transition_status(
        cls,
        *,
        actor: User,
        staff: Staff,
        action: str,
        expected_state: StaffStatusSnapshot | None = None,
    ) -> Staff:
        """
        Coordinate staff profile and account lifecycle transitions.

        Reload both records under locks before validating the requested
        operation. A failed transition must leave both records unchanged.
        """

        transition = cls.STATUS_TRANSITIONS.get(action)

        if transition is None:
            raise ValidationError("Unknown staff lifecycle operation.")

        # Reject actors without management authority, then reload
        # the staff profile before applying target-specific policies.
        actor, staff = cls._lock_management_context(
            actor=actor,
            staff=staff,
        )

        policies = {
            "activate": StaffPolicy.can_activate_staff,
            "deactivate": StaffPolicy.can_deactivate_staff,
            "suspend": StaffPolicy.can_suspend_staff,
            "restore": StaffPolicy.can_restore_staff,
        }

        if not policies[action](actor, staff):
            raise PermissionDenied(
                "You do not have permission to perform "
                "this staff lifecycle operation."
            )

        account = cls._lock_staff_account(staff.user_id)

        if expected_state is not None:
            current_state = StaffStatusSnapshot.from_staff(
                staff,
                account,
            )

            if current_state != expected_state:
                raise ConflictError(
                    "The staff member's status or responsibility "
                    "has changed since you opened the confirmation. "
                    "Review the current profile."
                )

        if not cls.status_is_consistent(staff, account):
            raise ConflictError(
                "The staff profile and authentication account "
                "have inconsistent lifecycle states. "
                "Administrative review is required."
            )

        if not cls.can_transition_status(
            staff=staff,
            account=account,
            action=action,
        ):
            raise ConflictError(
                "This operation is not available for "
                "the current staff status."
            )

        _, target_status = transition

        # An inactive building must not regain operational staff
        # authority through activation or restoration.
        if target_status == Staff.Status.ACTIVE:
            cls._get_active_building(staff.building)

        account_status, _ = cls.ACCOUNT_STATE_BY_PROFILE[
            target_status
        ]

        staff = cls._set_status(
            staff,
            user=account,
            profile_status=target_status,
            account_status=account_status,
        )
        record("staff.status_changed", staff, actor=actor, building=staff.building, new={"account_status": account_status})
        return staff


    @staticmethod
    def get_deletion_blockers(
        *,
        staff: Staff,
        account: User,
    ) -> list[str]:
        """
        Explain why a staff identity cannot be permanently removed.

        The detail page uses these results for presentation. The
        deletion service repeats the checks under database locks.
        """

        if account.pk != staff.user_id:
            return [
                "The supplied account does not belong "
                "to this staff profile."
            ]

        blockers = []

        if account.account_type != User.AccountType.STAFF:
            blockers.append(
                "The linked account is not a staff account."
            )

        if account.is_superuser or account.is_staff:
            blockers.append(
                "The linked account has administrative privileges."
            )

        if staff.status == Staff.Status.SUSPENDED:
            blockers.append(
                "A suspended staff identity cannot be deleted."
            )

        elif staff.status != Staff.Status.INACTIVE:
            blockers.append(
                "Deactivate the staff profile before "
                "deleting the identity."
            )

        if (
            account.accountStatus != User.AccountStatus.LOCKED
            or account.is_active
        ):
            blockers.append(
                "The authentication account must be locked "
                "and disabled before deletion."
            )

        if account.is_claimed:
            blockers.append(
                "An account that has been claimed cannot be deleted."
            )

        if account.last_login is not None:
            blockers.append(
                "An account with previous sign-in activity "
                "cannot be deleted."
            )

        # Most established identities fail these inexpensive checks.
        # Avoid scanning every dependency table unnecessarily.
        if blockers:
            return blockers

        staff_references = get_identity_references(staff)

        account_references = get_identity_references(
            account,
            exclude_fields=(
                Staff._meta.get_field("user"),
            ),
        )

        if staff_references:
            blockers.append(
                "The staff profile has related records: "
                + ", ".join(staff_references)
                + "."
            )

        if account_references:
            blockers.append(
                "The authentication account has related records: "
                + ", ".join(account_references)
                + "."
            )

        # Django admin identifies audit targets through content type
        # and object ID rather than a direct target foreign key.
        has_audit_history = LogEntry.objects.filter(
            Q(
                content_type__app_label=Staff._meta.app_label,
                content_type__model=Staff._meta.model_name,
                object_id=str(staff.pk),
            )
            | Q(
                content_type__app_label=User._meta.app_label,
                content_type__model=User._meta.model_name,
                object_id=str(account.pk),
            )
        ).exists()

        if has_audit_history:
            blockers.append(
                "The staff identity has administrative audit history."
            )

        return blockers


    @staticmethod
    def delete_staff(
        *,
        actor: User,
        staff: Staff,
        confirmation_staff_id: str,
    ) -> None:
        """
        Permanently remove an unused staff profile and linked account.

        Never erase institutional or accommodation history as a
        side effect of deleting a provisioned identity.
        """

        if not StaffPolicy.can_delete_staff(actor, staff):
            raise PermissionDenied(
                "You do not have permission to delete staff identities."
            )

        try:
            with transaction.atomic():

                # Use the same Staff -> User lock order as the
                # coordinated staff lifecycle operations.
                staff = StaffService._lock_staff(staff)

                try:
                    account = User.objects.select_for_update().get(
                        pk=staff.user_id,
                    )

                except User.DoesNotExist as exc:
                    raise NotFoundError(
                        "The associated staff account no longer exists."
                    ) from exc

                actor = current_actor(actor, lock=True)
                if not StaffPolicy.can_delete_staff(actor, staff):
                    raise PermissionDenied(
                        "You do not have permission "
                        "to delete this staff identity."
                    )

                if confirmation_staff_id.strip() != staff.staff_id:
                    raise ValidationError(
                        "Enter the correct staff ID "
                        "to confirm deletion."
                    )

                blockers = StaffService.get_deletion_blockers(
                    staff=staff,
                    account=account,
                )

                if blockers:
                    raise ConflictError(" ".join(blockers))

                # Staff.user uses PROTECT. Remove the unused profile
                # first, then its now-unreferenced authentication account.
                staff.delete()
                account.delete()

        except (ProtectedError, RestrictedError) as exc:
            raise ConflictError(
                "This staff identity is referenced by other "
                "records and cannot be deleted."
            ) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The staff identity could not be deleted because "
                "its database relationships have changed."
            ) from exc


