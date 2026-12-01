from .base import BasePolicy


class StaffPolicy(BasePolicy):
    """
    Authorization rules for Staff records.

    Global Admin:
        - create staff
        - manage all staff
        - assign staff to buildings
        - change roles
        - transfer staff

    Building Manager:
        - create staff for their building
        - manage staff assigned to their building
        - change staff role within their authority
        - transfer staff only within the boundaries allowed by
          the service/policy

    Building Staff:
        - does NOT manage staff records
    """

    @classmethod
    def can_view_staff(cls, actor, staff=None):
        if cls.is_global_admin(actor):
            return True

        if staff is None:
            return cls.is_building_manager(actor)

        building = getattr(staff, "building", None)

        return cls.manages_building(actor, building)

    @classmethod
    def can_create_staff(cls, actor, building):
        """
        Manager can create staff assigned to their own building.
        Admin can create anywhere.
        """
        if cls.is_global_admin(actor):
            return True

        return cls.manages_building(actor, building)

    @classmethod
    def can_update_staff(cls, actor, staff):
        if cls.is_global_admin(actor):
            return True

        return cls.manages_building(
            actor,
            getattr(staff, "building", None),
        )

    @classmethod
    def can_assign_staff_to_building(cls, actor, building):
        if cls.is_global_admin(actor):
            return True

        return cls.manages_building(actor, building)

    @classmethod
    def can_change_staff_role(cls, actor, staff):
        if cls.is_global_admin(actor):
            return True

        if not cls.manages_building(
            actor,
            getattr(staff, "building", None),
        ):
            return False

        return cls.is_building_manager(actor)

    @classmethod
    def can_manage_staff_status(cls, actor, staff) -> bool:
        """
        Authorize administrative changes to staff access.

        Managers may manage ordinary staff in their own building.
        Only global administrators may restrict or restore a manager.
        """

        if staff is None:
            return False

        if cls.is_global_admin(actor):
            return True

        return (
            cls.is_building_manager(actor)
            and staff.user_id != actor.pk
            and staff.role == "BUILDING_STAFF"
            and cls.manages_building(actor, staff.building)
        )

    @classmethod
    def can_activate_staff(cls, actor, staff) -> bool:
        return cls.can_manage_staff_status(actor, staff)

    @classmethod
    def can_deactivate_staff(cls, actor, staff) -> bool:
        return cls.can_manage_staff_status(actor, staff)

    @classmethod
    def can_suspend_staff(cls, actor, staff) -> bool:
        return cls.can_manage_staff_status(actor, staff)

    @classmethod
    def can_restore_staff(cls, actor, staff) -> bool:
        return cls.can_manage_staff_status(actor, staff)
    
    @classmethod
    def can_transfer_staff(cls, actor, staff, new_building):
        """
        Global Admin can transfer staff anywhere.

        A Building Manager cannot move staff into a building they do
        not manage.
        """
        if cls.is_global_admin(actor):
            return True

        if not cls.is_building_manager(actor):
            return False

        current_building = getattr(staff, "building", None)

        return (
            current_building is not None
            and new_building is not None
            and current_building.pk
            == cls.managed_building(actor).pk
            and new_building.pk
            == cls.managed_building(actor).pk
        )
    
    @classmethod
    def can_view_own_staff_profile(cls, actor, staff) -> bool:
        """
        Allow staff members to inspect their own institutional profile.

        Self-profile access does not grant staff management authority
        or permission to inspect another staff member's records.
        """

        return (
            cls.is_staff_account(actor)
            and staff is not None
            and staff.user_id == actor.pk
        )

    @classmethod
    def can_correct_staff_identity(cls, actor, staff) -> bool:
        """
        Authorize corrections to institutional staff information.

        Global administrators may correct any staff identity.
        Building managers may correct ordinary staff identities
        within their own building, but not their own identity
        or another manager's identity.
        """

        if staff is None:
            return False

        if cls.is_global_admin(actor):
            return True

        return (
            cls.is_building_manager(actor)
            and staff.user_id != actor.pk
            and staff.role == "BUILDING_STAFF"
            and cls.manages_building(actor, staff.building)
        )

    @classmethod
    def can_change_staff_role(cls, actor, staff) -> bool:
        """Only global administrators may grant or revoke staff authority."""

        return staff is not None and cls.is_global_admin(actor)

    @classmethod
    def can_assign_staff_to_building(cls, actor, building) -> bool:
        """Existing staff placement is controlled centrally."""

        return building is not None and cls.is_global_admin(actor)

    @classmethod
    def can_transfer_staff(cls, actor, staff, new_building) -> bool:
        """Only global administrators may change building responsibility."""

        return (
            staff is not None
            and new_building is not None
            and cls.is_global_admin(actor)
        )
        
    @classmethod
    def can_create_staff_with_role(cls, actor, building, role) -> bool:
        """Prevent delegated staff creation from granting manager authority."""

        if not cls.can_create_staff(actor, building):
            return False

        if role == "BUILDING_MANAGER":
            return cls.is_global_admin(actor)

        return role == "BUILDING_STAFF" 

    @classmethod
    def can_delete_staff(cls, actor, staff) -> bool:
        """
        Reserve permanent staff identity removal for global admins.

        Lifecycle status and dependency validation belong to the
        deletion service rather than the authorization policy.
        """

        return (
            staff is not None
            and cls.is_global_admin(actor)
            and staff.user_id != actor.pk
        )
