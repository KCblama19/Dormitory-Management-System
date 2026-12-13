"""Regression tests for institutional account claiming security."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

from django.db import connections
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService
from apps.accounts.utils.credentials import generate_temporary_password
from apps.core.exceptions import ConflictError
from apps.core.models.gender_model import Gender
from apps.profiles.provisioning.credential_service import CredentialReissueService
from apps.profiles.provisioning.service import IdentityProvisioningService


class ClaimSecurityTests(TestCase):
    """Verify that claim authorization cannot outlive its proof."""

    TEMP_PASSWORD = "TemporaryClaimPassword123!"
    NEW_PASSWORD = "PermanentHousingPassword456!"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
            password=cls.TEMP_PASSWORD,
        )

        cls.admin = User.objects.create_superuser(
            email="claim-admin@example.com",
            password="AdminTestPassword123!",
        )

    def establish_claim_session(
        self,
        *,
        dob_verified: bool = False,
    ) -> None:
        """
        Seed an existing verified claim session.

        These tests isolate session safeguards. The complete
        institutional credential workflow is tested separately.
        """
        session = self.client.session

        session["claim_user_id"] = str(self.user.pk)

        session["claim_verified_at"] = (
            timezone.now().timestamp()
        )

        session["claim_auth_hash"] = (
            self.user.get_session_auth_hash()
        )

        session["claim_dob_verified"] = dob_verified
        session["claim_dob_attempts"] = 0

        session.save()

    def test_authenticated_users_cannot_access_claim_pages(self) -> None:
        """Signed-in users must leave their workspace before claiming."""
        self.client.force_login(self.admin)

        routes = (
            "accounts:verify-credentials",
            "accounts:verify-dob",
            "accounts:update-password",
        )

        for route in routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))

                self.assertRedirects(
                    response,
                    reverse("accounts:dashboard"),
                    fetch_redirect_response=False,
                )

    def test_invalid_new_credentials_clear_previous_claim(self) -> None:
        """A failed new submission cannot retain earlier authorization."""
        self.establish_claim_session(dob_verified=True)

        response = self.client.post(
            reverse("accounts:verify-credentials"),
            {
                "identifier": "",
                "temp_password": "",
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertNotIn(
            "claim_user_id",
            self.client.session,
        )

        self.assertNotIn(
            "claim_dob_verified",
            self.client.session,
        )

    def test_invalid_dob_revokes_previous_verification(self) -> None:
        """A new failed identity check invalidates earlier DOB proof."""
        self.establish_claim_session(dob_verified=True)

        response = self.client.post(
            reverse("accounts:verify-dob"),
            {
                "date_of_birth": "2000-01-01",
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            self.client.session["claim_dob_verified"]
        )

    def test_password_change_invalidates_claim_session(self) -> None:
        """Changing a temporary password invalidates existing claims."""
        self.establish_claim_session(dob_verified=True)

        self.user.set_password("ReplacementTemporaryPassword789!")
        self.user.save(update_fields=("password",))

        response = self.client.get(
            reverse("accounts:update-password")
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-credentials"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "claim_user_id",
            self.client.session,
        )

    def test_missing_auth_hash_invalidates_session(self) -> None:
        """Incomplete claim sessions must fail closed."""
        self.establish_claim_session(dob_verified=True)

        session = self.client.session
        session.pop("claim_auth_hash")
        session.save()

        response = self.client.get(
            reverse("accounts:update-password")
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-credentials"),
            fetch_redirect_response=False,
        )

    def test_activation_rejects_stale_auth_hash(self) -> None:
        """The transaction must reject outdated credential proof."""
        original_hash = self.user.get_session_auth_hash()

        self.user.set_password("ReplacementTemporaryPassword789!")
        self.user.save(update_fields=("password",))

        result = ClaimService.update_user_password(
            user=self.user,
            new_password=self.NEW_PASSWORD,
            expected_auth_hash=original_hash,
        )

        self.assertIsNone(result)

        self.user.refresh_from_db()

        self.assertFalse(self.user.is_claimed)

        self.assertTrue(
            self.user.check_password(
                "ReplacementTemporaryPassword789!"
            )
        )

    def test_authentication_pages_are_not_cached(self) -> None:
        """Authentication responses must prohibit cache storage."""
        routes = (
            "accounts:login",
            "accounts:verify-credentials",
            "accounts:verify-dob",
            "accounts:update-password",
        )

        for route in routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))

                self.assertIn(
                    "no-store",
                    response.headers.get("Cache-Control", ""),
                )


@skipUnlessDBFeature("has_select_for_update")
class ClaimReissueConcurrencyTests(TransactionTestCase):
    def test_activation_and_reissue_cannot_both_commit_against_the_same_credential(self):
        admin = User.objects.create_superuser(
            email="claim-race@example.test", password=generate_temporary_password(),
        )
        gender, _ = Gender.objects.get_or_create(code="M", defaults={"name": "Male"})
        issued = IdentityProvisioningService.provision_student(
            actor=admin, student_id="STU909", first_name="Fictional", last_name="Student",
            gender=gender, nationality="LR", date_of_birth=date(2004, 1, 1),
        )
        account = issued.account
        profile = issued.profile
        auth_hash = account.get_session_auth_hash()
        token = CredentialReissueService.confirmation_token(profile=profile, account=account)
        permanent = f"Housing-{generate_temporary_password()}4!"
        ready = Barrier(2)

        def activate():
            try:
                ready.wait(timeout=10)
                return ClaimService.update_user_password(
                    user=account, new_password=permanent, expected_auth_hash=auth_hash,
                )
            finally:
                connections.close_all()

        def reissue():
            try:
                ready.wait(timeout=10)
                return CredentialReissueService.reissue(actor=admin, profile=profile, expected_token=token)
            except ConflictError:
                return None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as workers:
            activation_future = workers.submit(activate)
            reissue_future = workers.submit(reissue)
            activation = activation_future.result(timeout=15)
            replacement = reissue_future.result(timeout=15)

        self.assertEqual(sum(result is not None for result in (activation, replacement)), 1)
        account.refresh_from_db()
        self.assertFalse(account.check_password(issued.temporary_password))
        self.assertEqual(account.is_claimed, activation is not None)
        expected = permanent if activation is not None else replacement.temporary_password
        self.assertTrue(account.check_password(expected))
