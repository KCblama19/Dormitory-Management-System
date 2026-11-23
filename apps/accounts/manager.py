"""Create authentication accounts; Student/Staff IDs are stored in Profiles."""

from django.contrib.auth.models import BaseUserManager
from django.utils.translation import gettext_lazy as _

from apps.accounts.utils.identity import generate_internal_username


class UserManager(BaseUserManager):
    """Provision login identities without creating domain profile records."""

    def create_user(self, username=None, password=None, **extra_fields):
        username = username or generate_internal_username()
        if extra_fields.get("email"):
            extra_fields["email"] = self.normalize_email(extra_fields["email"])
        extra_fields.setdefault("accountStatus", self.model.AccountStatus.ACTIVE)

        user = self.model(username=username, **extra_fields)
        if password is None:
            user.set_unusable_password()
        else:
            user.set_password(password)
        user.save(using=self._db)
        return user

    def _create_claim_account(self, *, role, email=None, password=None, **extra_fields):
        if not extra_fields.get("date_of_birth"):
            raise ValueError(_("Date of birth is required for claiming."))
        if extra_fields.pop("account_type", role) != role:
            raise ValueError(_("Account type does not match the provisioning method."))
        if any(extra_fields.get(field) for field in ("is_staff", "is_superuser", "is_claimed")):
            raise ValueError(_("Claimable accounts cannot acquire admin permissions or skip claiming."))

        extra_fields.update(
            account_type=role,
            is_active=True,
            is_staff=False,  # Django admin flag, not the building-staff role.
            is_superuser=False,
            is_claimed=False,
            accountStatus=self.model.AccountStatus.ACTIVE,
        )
        return self.create_user(
            username=generate_internal_username(role),
            password=password,
            email=email or None,
            **extra_fields,
        )

    def create_student(self, *, email=None, password=None, **extra_fields):
        """Create a student login; StudentService owns the institutional ID."""
        return self._create_claim_account(
            role=self.model.AccountType.STUDENT,
            email=email,
            password=password,
            **extra_fields,
        )

    def create_staff(self, *, email=None, password=None, **extra_fields):
        """Create a staff login; StaffService owns the institutional ID."""
        return self._create_claim_account(
            role=self.model.AccountType.STAFF,
            email=email,
            password=password,
            **extra_fields,
        )

    def create_superuser(self, username=None, password=None, email=None, **extra_fields):
        """Create a global administrator with an email-based identity."""
        if not email:
            raise ValueError(_("Administrator email is required."))
        if not password:
            raise ValueError(_("Administrator password is required."))
        if extra_fields.get("is_staff") is False or extra_fields.get("is_superuser") is False:
            raise ValueError(_("Administrators require Django staff and superuser flags."))
        extra_fields.update(
            account_type=self.model.AccountType.ADMIN,
            accountStatus=self.model.AccountStatus.ACTIVE,
            is_active=True,
            is_staff=True,
            is_superuser=True,
            is_claimed=True,
        )
        return self.create_user(
            username=username or generate_internal_username(self.model.AccountType.ADMIN),
            email=email,
            password=password,
            **extra_fields,
        )
