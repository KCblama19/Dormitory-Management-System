"""Regression tests for institutional authentication restrictions."""

from datetime import date

from django.contrib.auth import authenticate
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User


class AuthenticationBackendTests(TestCase):
    """Verify account restrictions across authentication and sessions."""

    PASSWORD = "HousingTestPassword123!"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            email="backend-admin@example.com",
            password=cls.PASSWORD,
        )

        cls.unclaimed_student = User.objects.create_student(
            date_of_birth=date(2002, 6, 15),
            password=cls.PASSWORD,
        )

    def test_active_admin_can_authenticate(self) -> None:
        """An active and claimed account can authenticate normally."""
        user = authenticate(
            username=self.admin.email,
            password=self.PASSWORD,
        )

        self.assertEqual(user, self.admin)

    def test_unclaimed_account_cannot_authenticate(self) -> None:
        """Temporary passwords cannot grant ordinary login access."""
        user = authenticate(
            username=self.unclaimed_student.username,
            password=self.PASSWORD,
        )

        self.assertIsNone(user)

    def test_locked_account_cannot_authenticate(self) -> None:
        """A valid password must not bypass a locked account status."""
        self.admin.accountStatus = User.AccountStatus.LOCKED
        self.admin.save(update_fields=("accountStatus",))

        user = authenticate(
            username=self.admin.username,
            password=self.PASSWORD,
        )

        self.assertIsNone(user)

    def test_suspended_account_cannot_authenticate(self) -> None:
        """Suspended accounts cannot establish new login sessions."""
        self.admin.accountStatus = User.AccountStatus.SUSPENDED
        self.admin.save(update_fields=("accountStatus",))

        user = authenticate(
            username=self.admin.username,
            password=self.PASSWORD,
        )

        self.assertIsNone(user)

    def test_suspension_invalidates_workspace_access(self) -> None:
        """An existing session cannot bypass a subsequent suspension."""
        authenticated = self.client.login(
            username=self.admin.email,
            password=self.PASSWORD,
        )

        self.assertTrue(authenticated)

        self.admin.accountStatus = User.AccountStatus.SUSPENDED
        self.admin.save(update_fields=("accountStatus",))

        response = self.client.get(
            reverse("accounts:dashboard")
        )

        self.assertFalse(
            response.wsgi_request.user.is_authenticated
        )

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('accounts:dashboard')}",
            fetch_redirect_response=False,
        )