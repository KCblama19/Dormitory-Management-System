
"""Authenticate DMS accounts using institution-owned identifiers."""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.views.decorators.debug import sensitive_variables


class AccountLoginRestricted(DjangoValidationError):
    """Valid credentials were supplied, but account access is restricted."""


class ProfileIdentifierBackend(ModelBackend):
    """
    Authenticate using an email, internal username, Student ID or Staff ID.

    Ambiguous identifiers are rejected. Administrative restrictions
    are enforced for both new authentication attempts and existing
    authenticated sessions.
    """

    @sensitive_variables()
    def authenticate(
        self,
        request,
        username=None,
        password=None,
        *,
        report_restrictions=False,
        **kwargs,
    ):
        User = get_user_model()

        identifier = str(
            username or kwargs.get(User.USERNAME_FIELD) or ""
        ).strip()

        if not identifier or not password:
            return None

        matches = list(
            User.objects.filter(
                Q(username=identifier)
                | Q(email__iexact=identifier)
                | Q(student__student_id=identifier)
                | Q(staff_profile__staff_id=identifier)
            ).distinct()[:2]
        )

        if len(matches) != 1:
            # Perform password-hashing work even when the identifier
            # does not resolve uniquely, reducing timing differences.
            make_password(password)
            return None

        user = matches[0]

        # Verify the password before revealing any information about
        # account restrictions. An incorrect password always receives
        # the same generic authentication failure.
        # Temporary credentials must not modify password state,
        # including during an unsuccessful ordinary login attempt.
        if user.is_claimed:
            password_matches = user.check_password(password)
        else:
            password_matches = check_password(
                password,
                user.password,
            )

        if not password_matches:
            return None

        restriction = self._get_login_restriction(user)

        if restriction is not None:

            # Ordinary Django authentication callers continue to
            # receive None for restricted accounts.
            #
            # The interactive login form explicitly requests detailed
            # feedback after successful credential verification.
            if report_restrictions:
                message, code = restriction

                raise AccountLoginRestricted(
                    message,
                    code=code,
                )

            return None

        return user

    def get_user(self, user_id):
        """Recheck account restrictions when restoring a login session."""

        User = get_user_model()

        try:
            user = User.objects.get(pk=user_id)

        except (
            User.DoesNotExist,
            DjangoValidationError,
            ValueError,
            TypeError,
        ):
            return None

        return user if self._can_log_in(user) else None

    def _get_login_restriction(self, user):
        """
        Return the relevant administrative authentication restriction.

        Account status takes precedence over the authentication flag,
        because locked and suspended accounts normally have is_active
        set to False as part of their lifecycle transition.
        """

        status = user.AccountStatus

        if user.accountStatus == status.LOCKED:
            return (
                "Your account is locked. Contact your university "
                "administrator to have it unlocked.",
                "account_locked",
            )

        if user.accountStatus == status.SUSPENDED:
            return (
                "Your account is suspended. Contact your university "
                "administrator for assistance.",
                "account_suspended",
            )

        if (
            user.accountStatus != status.ACTIVE
            or not self.user_can_authenticate(user)
        ):
            return (
                "Sign-in is disabled for your account. Contact your "
                "university administrator.",
                "authentication_disabled",
            )

        if not user.is_claimed:
            return (
                "Your account has not been activated. Complete account "
                "activation before signing in.",
                "account_not_claimed",
            )

        return None

    def _can_log_in(self, user) -> bool:
        """Determine whether an account may access authenticated sessions."""

        return self._get_login_restriction(user) is None
