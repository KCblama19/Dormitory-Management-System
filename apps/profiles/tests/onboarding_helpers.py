"""Shared HTTP assertions for institutional onboarding integration tests."""

from django.contrib.auth import SESSION_KEY
from django.test import Client
from django.urls import reverse

from apps.accounts.models import User


class OnboardingJourneyMixin:
    """
    Exercise account activation through the actual HTTP workflow.

    This mixin is used by existing provisioning test classes. It does
    not define its own test cases or database fixtures.
    """

    PERMANENT_PASSWORD = "PermanentHousingAccount456!"

    def post_secure_form(self, client, route, data):
        """Submit a form using a real CSRF token from its GET response."""

        url = reverse(route)

        response = client.get(url)

        self.assertEqual(response.status_code, 200)

        csrf_token = str(response.context["csrf_token"])

        return client.post(
            url,
            {
                **data,
                "csrfmiddlewaretoken": csrf_token,
            },
        )

    def complete_onboarding(
        self,
        *,
        profile,
        identifier,
        temporary_password,
    ) -> Client:
        """
        Claim a newly provisioned identity and authenticate its holder.

        Use a separate anonymous browser with CSRF checks enabled.
        Never force-login the identity being tested.
        """

        account = User.objects.get(pk=profile.user_id)

        self.assertFalse(account.is_claimed)

        claimant = Client(enforce_csrf_checks=True)

        # A temporary password is not an ordinary login credential.
        response = self.post_secure_form(
            claimant,
            "accounts:login",
            {
                "identifier": identifier,
                "password": temporary_password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)

        self.assertNotIn(
            SESSION_KEY,
            claimant.session,
        )

        # Step 1: verify the institution-issued credential.
        response = self.post_secure_form(
            claimant,
            "accounts:verify-credentials",
            {
                "identifier": identifier,
                "temp_password": temporary_password,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-dob"),
            fetch_redirect_response=False,
        )

        self.assertEqual(
            claimant.session["claim_user_id"],
            str(account.pk),
        )

        self.assertFalse(
            claimant.session["claim_dob_verified"]
        )

        self.assertNotIn(SESSION_KEY, claimant.session)

        # Step 2: verify the account holder's registered identity.
        response = self.post_secure_form(
            claimant,
            "accounts:verify-dob",
            {
                "date_of_birth": (
                    account.date_of_birth.isoformat()
                ),
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:update-password"),
            fetch_redirect_response=False,
        )

        self.assertTrue(
            claimant.session["claim_dob_verified"]
        )

        # Step 3: replace the temporary credential.
        response = self.post_secure_form(
            claimant,
            "accounts:update-password",
            {
                "new_password": self.PERMANENT_PASSWORD,
                "confirm_password": self.PERMANENT_PASSWORD,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )

        account.refresh_from_db()

        self.assertTrue(account.is_claimed)
        self.assertTrue(account.is_active)

        self.assertEqual(
            account.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertTrue(
            account.check_password(self.PERMANENT_PASSWORD)
        )

        self.assertFalse(
            account.check_password(temporary_password)
        )

        # Activation does not automatically sign the account holder in.
        self.assertNotIn(SESSION_KEY, claimant.session)

        # The completed claim must not leave reusable verification state.
        for key in (
            "claim_user_id",
            "claim_verified_at",
            "claim_auth_hash",
            "claim_dob_verified",
            "claim_dob_attempts",
        ):
            self.assertNotIn(key, claimant.session)

        # The consumed temporary password must no longer authenticate.
        response = self.post_secure_form(
            claimant,
            "accounts:login",
            {
                "identifier": identifier,
                "password": temporary_password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(SESSION_KEY, claimant.session)

        # Finally, establish a real authenticated session.
        response = self.post_secure_form(
            claimant,
            "accounts:login",
            {
                "identifier": identifier,
                "password": self.PERMANENT_PASSWORD,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:dashboard"),
            fetch_redirect_response=False,
        )

        self.assertEqual(
            claimant.session[SESSION_KEY],
            str(account.pk),
        )

        account.refresh_from_db()

        self.assertIsNotNone(account.last_login)
        self.assertFalse(account.is_superuser)
        self.assertFalse(account.is_staff)

        response = claimant.get(
            reverse("accounts:dashboard"),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "accounts/dashboard.html",
        )

        self.assertContains(response, identifier)

        return claimant

    def assert_workspace_denied(self, client, *route_names):
        """Verify that navigation restrictions also exist server-side."""

        for route_name in route_names:
            with self.subTest(route=route_name):

                response = client.get(reverse(route_name))

                self.assertEqual(response.status_code, 403)