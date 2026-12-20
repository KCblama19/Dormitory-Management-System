"""Secure replacement of temporary institutional claim credentials."""

import json

from django.db import transaction
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

from apps.core.audit.services import record
from apps.accounts.models import User
from apps.accounts.utils.credentials import generate_temporary_password
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
)
from apps.core.policies import AccountPolicy
from apps.profiles.provisioning.service import ProvisioningResult
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student


class CredentialReissueService:
    """Replace credentials without modifying institutional account states."""

    @staticmethod
    def can_manage_credentials(
        actor: User,
        profile: Student | Staff,
    ) -> bool:
        if isinstance(profile, Student):
            return AccountPolicy.can_assist_student_claim(
                actor,
                profile,
            )

        if isinstance(profile, Staff):
            return AccountPolicy.can_assist_staff_claim(
                actor,
                profile,
            )

        return False

    @staticmethod
    def get_reissue_blocker(
        *,
        profile: Student | Staff,
        account: User,
    ) -> str | None:
        """Return the reason credential replacement is unavailable."""

        expected_type = (
            User.AccountType.STUDENT
            if isinstance(profile, Student)
            else User.AccountType.STAFF
        )

        if (
            account.pk != profile.user_id
            or account.account_type != expected_type
            or account.is_staff
            or account.is_superuser
        ):
            return "The account has an inconsistent institutional identity."

        if account.is_claimed:
            return "This account has already been claimed."

        if account.last_login is not None:
            return "This account has previous sign-in activity."

        if (
            account.accountStatus != User.AccountStatus.ACTIVE
            or not account.is_active
        ):
            return "The authentication account is currently restricted."

        if account.date_of_birth is None:
            return "The account has no registered date of birth."

        if (
            isinstance(profile, Staff)
            and profile.status != Staff.Status.ACTIVE
        ):
            return "The staff profile is not active."

        return None

    @staticmethod
    def confirmation_token(
        *,
        profile: Student | Staff,
        account: User,
    ) -> str:
        """
        Bind confirmation to the current identity and credential state.

        Use a separate HMAC namespace so the browser never receives
        the stored password hash or the actual claim-session auth hash.
        """

        state = [
            profile._meta.label_lower,
            str(profile.pk),
            str(account.pk),
            account.password,
            account.accountStatus,
            account.is_active,
            account.is_claimed,
            account.date_of_birth.isoformat()
            if account.date_of_birth
            else None,
        ]

        if isinstance(profile, Staff):
            state.extend([
                profile.status,
                profile.role,
                profile.building_id,
            ])

        return salted_hmac(
            "dms.provisioning.credential-reissue.v1",
            json.dumps(state, separators=(",", ":")),
            algorithm="sha256",
        ).hexdigest()

    @classmethod
    @sensitive_variables()
    def reissue(
        cls,
        *,
        actor: User,
        profile: Student | Staff,
        expected_token: str,
    ) -> ProvisioningResult:
        """Replace an eligible unclaimed account's temporary password."""

        if not cls.can_manage_credentials(actor, profile):
            raise PermissionDenied(
                "You do not have permission to reissue claim credentials."
            )

        model = (
            Student
            if isinstance(profile, Student)
            else Staff
        )

        with transaction.atomic():

            # Follow the established Profile -> User lock order.
            try:
                profile = model.objects.select_for_update().get(
                    pk=profile.pk,
                )

                account = User.objects.select_for_update().get(
                    pk=profile.user_id,
                )

            except (model.DoesNotExist, User.DoesNotExist) as exc:
                raise NotFoundError(
                    "The institutional identity no longer exists."
                ) from exc

            if not cls.can_manage_credentials(actor, profile):
                raise PermissionDenied(
                    "You do not have permission to reissue these credentials."
                )

            blocker = cls.get_reissue_blocker(
                profile=profile,
                account=account,
            )

            if blocker:
                raise ConflictError(blocker)

            current_token = cls.confirmation_token(
                profile=profile,
                account=account,
            )

            if not constant_time_compare(
                expected_token,
                current_token,
            ):
                raise ConflictError(
                    "The account has changed since you opened "
                    "the confirmation. Review the current profile."
                )

            password = generate_temporary_password()

            account.set_password(password)
            account.save(update_fields=["password"])

            profile.user = account

            record("user.credentials_reissued", account, actor=actor)
            return ProvisioningResult(
                account=account,
                profile=profile,
                temporary_password=password,
            )