"""Resolve claimable accounts through Student or Staff profiles."""

from datetime import date

from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from apps.core.audit.services import record
from apps.notifications.services import publish

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.crypto import constant_time_compare
from django.contrib.auth.hashers import check_password, make_password
from django.views.decorators.debug import sensitive_variables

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
    @sensitive_variables()
    def verify_user_credentials(
        *,
        identifier: str,
        temp_password: str,
    ) -> User | None:
        """
        Verify a temporary credential without modifying its stored hash.

        Claim verification must remain read-only. The final activation
        operation replaces the password under a database row lock.
        """

        user = ClaimService.find_claim_user(identifier)

        if (
            user is None
            or user.is_claimed
            or not user.is_active
            or user.accountStatus != User.AccountStatus.ACTIVE
        ):
            make_password(temp_password)
            return None

        # Calling the standalone hasher without a setter prevents
        # automatic password-hash upgrades during verification.
        if not check_password(temp_password, user.password):
            return None

        return user
    
    @staticmethod
    def verify_user_DOB(*, user: User, date_of_birth: date) -> bool:
        return bool(
            user and not user.is_claimed and user.is_active
            and user.accountStatus == User.AccountStatus.ACTIVE
            and date_of_birth is not None and user.date_of_birth == date_of_birth
        )

    @staticmethod
    @sensitive_variables()
    @transaction.atomic
    def update_user_password(
        user: User,
        new_password: str,
        *,
        expected_auth_hash: str,
    ) -> User | None:
        """
        Activate an account after successful credential and DOB verification.

        The calling view must establish the verified claim session.
        I recheck the account and its password state under a database
        row lock before committing the new password.
        """
        if user is None or not new_password or not expected_auth_hash:
            return None

        user = (
            User.objects.select_for_update()
            .filter(pk=user.pk)
            .first()
        )

        if user is None or user.is_claimed or not user.is_active:
            return None

        if user.accountStatus != User.AccountStatus.ACTIVE:
            return None

        # The temporary password may have changed after the view
        # validated the claim session but before this row was locked.
        if not constant_time_compare(
            expected_auth_hash,
            user.get_session_auth_hash(),
        ):
            return None

        if user.check_password(new_password):
            raise DjangoValidationError(
                "Choose a password different from the temporary claim password."
            )

        validate_password(new_password, user=user)

        user.set_password(new_password)
        user.is_claimed = True

        user.save(
            update_fields=("password", "is_claimed"),
        )
        record("user.activated", user, actor=user)
        publish("activated", recipients=[user.pk], occurrence=user.pk)

        return user
