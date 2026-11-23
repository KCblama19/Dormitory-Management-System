"""Resolve claimable accounts through Student or Staff profiles."""

from datetime import date

from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from apps.accounts.models import User
from apps.core.exceptions import PermissionDenied
from apps.core.policies import AccountPolicy
from apps.profiles.student.models.student_models import Student
from apps.profiles.staff.models.staff_models import Staff


class ClaimService:
    """Account claiming requires separately verified credentials and date of birth."""

    @staticmethod
    def authorize_admin_assistance(*, actor, student):
        if not AccountPolicy.can_assist_student_claim(actor, student):
            raise PermissionDenied("You cannot assist this student's account claim.")

    @staticmethod
    def find_claim_user(identifier: str) -> User | None:
        """Avoid silently selecting one user if student/staff IDs overlap."""
        identifier = str(identifier or "").strip()
        if not identifier:
            return None
        student = Student.objects.with_user().filter(student_id=identifier).first()
        staff = Staff.objects.with_user().filter(staff_id=identifier).first()
        if (student is None) == (staff is None):
            return None  # Unknown or ambiguous identifier.
        return student.user if student is not None else staff.user

    @staticmethod
    def verify_user_credentials(*, identifier: str, temp_password: str) -> User | None:
        user = ClaimService.find_claim_user(identifier)
        if not user or user.is_claimed or not user.is_active:
            return None
        if user.accountStatus != User.AccountStatus.ACTIVE:
            return None
        return user if user.check_password(temp_password) else None

    @staticmethod
    def verify_user_DOB(*, user: User, date_of_birth: date) -> bool:
        return bool(
            user and not user.is_claimed and user.is_active
            and user.accountStatus == User.AccountStatus.ACTIVE
            and date_of_birth is not None and user.date_of_birth == date_of_birth
        )

    @staticmethod
    @transaction.atomic
    def update_user_password(user: User, new_password: str) -> User | None:
        """Finalize a verified claim; calling view must enforce verified session state."""
        if user is None or not new_password:
            return None
        user = User.objects.select_for_update().filter(pk=user.pk).first()
        if user is None or user.is_claimed or not user.is_active:
            return None
        if user.accountStatus != User.AccountStatus.ACTIVE:
            return None
        if user.check_password(new_password):
            from django.core.exceptions import ValidationError as DjangoValidationError
            raise DjangoValidationError(
                "Choose a password different from the temporary claim password."
            )
        validate_password(new_password, user=user)
        user.set_password(new_password)
        user.is_claimed = True
        user.save(update_fields=("password", "is_claimed"))
        return user
