"""Authentication identities. Institutional identifiers belong to Profiles."""

import uuid
from django.db.models.functions import Upper

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.crypto import salted_hmac

from apps.accounts.manager import UserManager


class User(AbstractUser):
    """A login account provisioned by the university, not by public signup."""

    class AccountType(models.TextChoices):
        STUDENT = "STUDENT", _("Student")
        STAFF = "STAFF", _("Staff")
        ADMIN = "ADMIN", _("Administrator")

    class AccountStatus(models.TextChoices):
        ACTIVE = "ACTIVE", _("Active")
        LOCKED = "LOCKED", _("Locked")
        SUSPENDED = "SUSPENDED", _("Suspended")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = models.CharField(max_length=150, unique=True, blank=True, null=True)
    email = models.EmailField(_("email address"), unique=True, null=True, blank=True)
    phone_number = models.CharField(_("phone number"), max_length=20, unique=True, null=True, blank=True)
    account_type = models.CharField(max_length=20, choices=AccountType.choices)
    accountStatus = models.CharField(
        max_length=20, choices=AccountStatus.choices, default=AccountStatus.ACTIVE
    )
    is_claimed = models.BooleanField(default=False)
    session_version = models.PositiveBigIntegerField(default=0, editable=False)
    date_of_birth = models.DateField(null=True, blank=True)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["email", "date_of_birth"]
    objects = UserManager()
    
    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                Upper("email"),
                name="unique_user_email_case_insensitive",
            ),
        ]

    def clean(self) -> None:
        """Normalize optional email addresses and validate account identity."""
        super().clean()

        # Django's email normalization converts missing emails to empty
        # strings. I restore None so multiple institutional accounts
        # can exist without violating the unique email constraint.
        self.email = self.email or None

        # Administrators authenticate using an email-based identity.
        if self.account_type == self.AccountType.ADMIN and not self.email:
            raise ValidationError({
                "email": _("An administrator must have an email address.")
            })

    def __str__(self):
        return f"{self.get_account_type_display()}: {self.primary_identifier}"

    def _get_session_auth_hash(self, secret=None):
        # Keep existing sessions valid until a lifecycle transition revokes them.
        if self.session_version == 0:
            return super()._get_session_auth_hash(secret=secret)
        return salted_hmac(
            "apps.accounts.User.session_auth_hash",
            f"{self.password}:{self.session_version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    @property
    def is_student(self):
        return self.account_type == self.AccountType.STUDENT

    @property
    def is_staff_member(self):
        return self.account_type == self.AccountType.STAFF

    @property
    def is_admin_user(self):
        return self.account_type == self.AccountType.ADMIN

    @property
    def primary_identifier(self):
        """Read institutional IDs from their authoritative profile records."""
        if self.is_student:
            student = getattr(self, "student", None)
            if student is not None:
                return student.student_id
        elif self.is_staff_member:
            staff = getattr(self, "staff_profile", None)
            if staff is not None:
                return staff.staff_id
        return self.email or self.username or str(self.pk)

    def save(self, *args, **kwargs):
        # Keep role and email validation for writes outside ModelForms too.
        self.full_clean()
        return super().save(*args, **kwargs)


class AuthThrottleBucket(models.Model):
    """A short-lived authentication budget keyed by a server-side HMAC."""

    key = models.CharField(max_length=64, primary_key=True)
    hits = models.PositiveIntegerField()
    expires_at = models.DateTimeField(db_index=True)
