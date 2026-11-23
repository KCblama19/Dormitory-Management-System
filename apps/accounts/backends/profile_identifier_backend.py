"""Authenticate DMS accounts with institution-owned identifiers."""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q


class ProfileIdentifierBackend(ModelBackend):
    """Accept an email, internal username, Student ID, or Staff ID.

    Each institutional identifier is stored in its own Profiles model.
    Ambiguous matches fail closed rather than choosing a user arbitrarily.
    Claim passwords cannot be used for normal sign-in.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        identifier = str(username or kwargs.get(User.USERNAME_FIELD) or "").strip()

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
            # Avoid immediately returning for an unknown account without
            # doing password-hashing work. This reduces timing differences.
            make_password(password)
            return None

        user = matches[0]
        if not self._can_log_in(user):
            return None

        return user if user.check_password(password) else None

    def get_user(self, user_id):
        """Recheck account state when restoring an existing login session."""
        User = get_user_model()
        try:
            user = User.objects.get(pk=user_id)
        except (User.DoesNotExist, DjangoValidationError, ValueError, TypeError):
            return None

        return user if self._can_log_in(user) else None

    def _can_log_in(self, user):
        return bool(
            user.is_claimed
            and user.accountStatus == user.AccountStatus.ACTIVE
            and self.user_can_authenticate(user)
        )
