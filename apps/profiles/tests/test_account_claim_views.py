"""Regression tests for the account-claim and multi-identifier login boundary.

Tests use in-memory templates so backend integration can be checked before
DMS frontend pages are implemented.
"""

from datetime import date
from unittest.mock import patch

from django.contrib import admin
from django.test import TestCase, override_settings
from django.urls import include, path, reverse
from django.utils import timezone

from apps.accounts.backends.auth_backends import MultiIdentifierBackend
from apps.accounts.models import User
from apps.accounts.views.claim_views import (
    UpdatePasswordView,
    VerifyCredentialsView,
    VerifyUserDOBView,
)
from apps.accounts.views.views import DashBoardView, LogInView, LogoutView


account_patterns = [
    path("claim/", VerifyCredentialsView.as_view(), name="verify-credentials"),
    path("claim/dob/", VerifyUserDOBView.as_view(), name="verify-dob"),
    path("claim/password/", UpdatePasswordView.as_view(), name="update-password"),
    path("login/", LogInView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("dashboard/", DashBoardView.as_view(), name="dashboard"),
]
urlpatterns = [path("accounts/", include((account_patterns, "accounts"), namespace="accounts"))]


@override_settings(
    ROOT_URLCONF=__name__,
    AUTHENTICATION_BACKENDS=[
        "apps.accounts.backends.auth_backends.MultiIdentifierBackend",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": False,
        "OPTIONS": {
            "loaders": [("django.template.loaders.locmem.Loader", {
                "accounts/claim_account.html": "{{ form }}",
                "accounts/login.html": "{{ form }}",
                "accounts/dashboard.html": "Dashboard",
            })],
        },
    }],
)
class AccountClaimViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
            password="Temporary-Claim-Password-573",
        )
        self.password = "New-Claimed-Password-627!"

    def _verify_credentials(self):
        # The separate ClaimService tests cover profile ID lookup; the view
        # tests focus on how each successful verification affects the session.
        with patch(
            "apps.accounts.views.claim_views.ClaimService.verify_user_credentials",
            return_value=self.user,
        ):
            response = self.client.post(reverse("accounts:verify-credentials"), {
                "identifier": "1000000001",
                "temp_password": "Temporary-Claim-Password-573",
            })
        self.assertRedirects(response, reverse("accounts:verify-dob"))
        return response

    def _verify_dob(self):
        response = self.client.post(reverse("accounts:verify-dob"), {
            "date_of_birth": "2003-04-08",
        })
        self.assertRedirects(response, reverse("accounts:update-password"))

    def test_cannot_access_password_stage_without_credentials(self):
        response = self.client.post(reverse("accounts:update-password"), {
            "new_password": self.password,
            "confirm_password": self.password,
        })
        self.assertRedirects(response, reverse("accounts:verify-credentials"))
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_claimed)

    def test_cannot_skip_date_of_birth_after_password_verification(self):
        self._verify_credentials()
        response = self.client.post(reverse("accounts:update-password"), {
            "new_password": self.password,
            "confirm_password": self.password,
        })
        self.assertRedirects(response, reverse("accounts:verify-credentials"))
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_claimed)

    def test_valid_three_stage_claim_sets_password_and_clears_session(self):
        self._verify_credentials()
        self._verify_dob()
        response = self.client.post(reverse("accounts:update-password"), {
            "new_password": self.password,
            "confirm_password": self.password,
        })
        self.assertRedirects(response, reverse("accounts:login"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_claimed)
        self.assertTrue(self.user.check_password(self.password))
        self.assertNotIn("claim_user_id", self.client.session)
        self.assertNotIn("claim_dob_verified", self.client.session)

    def test_claim_rejects_reusing_the_temporary_password(self):
        self._verify_credentials()
        self._verify_dob()
        original = "Temporary-Claim-Password-573"
        response = self.client.post(reverse("accounts:update-password"), {
            "new_password": original,
            "confirm_password": original,
        })
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_claimed)

    def test_wrong_dob_does_not_unlock_password_stage(self):
        self._verify_credentials()
        response = self.client.post(reverse("accounts:verify-dob"), {
            "date_of_birth": "2002-04-08",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.client.session["claim_dob_verified"])

    def test_expired_claim_session_is_rejected(self):
        self._verify_credentials()
        session = self.client.session
        session["claim_verified_at"] = timezone.now().timestamp() - 1000
        session["claim_dob_verified"] = True
        session.save()
        response = self.client.post(reverse("accounts:update-password"), {
            "new_password": self.password,
            "confirm_password": self.password,
        })
        self.assertRedirects(response, reverse("accounts:verify-credentials"))

    def test_five_wrong_dobs_invalidate_claim_session(self):
        self._verify_credentials()
        for _ in range(5):
            response = self.client.post(reverse("accounts:verify-dob"), {
                "date_of_birth": "2002-04-08",
            })
        self.assertRedirects(response, reverse("accounts:verify-credentials"))
        self.assertNotIn("claim_user_id", self.client.session)

    def test_unclaimed_account_cannot_use_normal_login(self):
        response = self.client.post(reverse("accounts:login"), {
            "identifier": self.user.username,
            "password": "Temporary-Claim-Password-573",
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_claimed_account_can_log_in(self):
        self.user.is_claimed = True
        self.user.save(update_fields=["is_claimed"])
        response = self.client.post(reverse("accounts:login"), {
            "identifier": self.user.username,
            "password": "Temporary-Claim-Password-573",
        })
        self.assertRedirects(response, reverse("accounts:dashboard"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_locked_existing_session_cannot_restore_user(self):
        self.user.is_claimed = True
        self.user.save(update_fields=["is_claimed"])
        backend = MultiIdentifierBackend()
        self.assertEqual(backend.get_user(self.user.pk), self.user)
        self.user.accountStatus = User.AccountStatus.LOCKED
        self.user.save(update_fields=["accountStatus"])
        self.assertIsNone(backend.get_user(self.user.pk))

    def test_logout_only_allows_post(self):
        self.user.is_claimed = True
        self.user.save(update_fields=["is_claimed"])
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)


class UserAdminConfigurationTests(TestCase):
    def test_admin_does_not_reference_removed_user_id_fields(self):
        view = admin.site._registry[User]
        displayed = set(view.list_display) | set(view.search_fields) | set(view.fields)
        self.assertNotIn("student_id", displayed)
        self.assertNotIn("staff_id", displayed)
        self.assertIn("student_identifier", view.list_display)
        self.assertIn("staff_identifier", view.list_display)
