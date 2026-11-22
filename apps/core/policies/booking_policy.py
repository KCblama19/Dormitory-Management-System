from apps.core.policies.base import BasePolicy


class BookingPolicy(BasePolicy):
    """Authorization rules for booking operations."""

    @classmethod
    def can_manage_periods(cls, actor, building):
        """Authorize configuration of booking periods for this building."""
        return cls.manages_building(actor, building)
    
    @classmethod
    def can_review_booking(cls, actor, building):
        """Authorize a final booking decision for this building."""
        return cls.manages_building(actor, building)

    @classmethod
    def can_withdraw_booking(cls, actor, applicant):
        """Authorize a student to withdraw their own application."""
        return cls.is_student_account(actor) and applicant.user_id == actor.pk