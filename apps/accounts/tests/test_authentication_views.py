"""Regression tests for login redirects and logout behavior."""

from django.contrib.auth import SESSION_KEY
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User


class AuthenticationViewTests(TestCase):
    """Verify authentication navigation and session termination."""

    PASSWORD = "HousingTestPassword123!"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            email="auth-admin@example.com",
            password=cls.PASSWORD,
        )

    def setUp(self) -> None:
        self.login_url = reverse("accounts:login")
        self.logout_url = reverse("accounts:logout")
        self.dashboard_url = reverse("accounts:dashboard")
        self.destination = reverse("profiles:academic-year-list")

    def login_data(self, **extra_fields) -> dict:
        """Prepare valid login credentials for the test account."""
        return {
            "identifier": self.admin.email,
            "password": self.PASSWORD,
            **extra_fields,
        }

    def test_login_redirects_to_dashboard_by_default(self) -> None:
        """A normal login opens the default workspace."""
        response = self.client.post(
            self.login_url,
            self.login_data(),
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
            fetch_redirect_response=False,
        )

        self.assertEqual(
            self.client.session[SESSION_KEY],
            str(self.admin.pk),
        )

    def test_login_preserves_safe_destination(self) -> None:
        """A valid destination is respected after authentication."""
        response = self.client.post(
            self.login_url,
            self.login_data(next=self.destination),
        )

        self.assertRedirects(
            response,
            self.destination,
            fetch_redirect_response=False,
        )

    def test_login_accepts_safe_query_parameter(self) -> None:
        """The redirect destination can originate from the query string."""
        response = self.client.post(
            f"{self.login_url}?next={self.destination}",
            self.login_data(),
        )

        self.assertRedirects(
            response,
            self.destination,
            fetch_redirect_response=False,
        )

    def test_login_rejects_unsafe_destinations(self) -> None:
        """An attacker-supplied external URL cannot control redirection."""
        destinations = (
            "https://malicious.example/",
            "//malicious.example/",
            "javascript:alert(1)",
        )

        for destination in destinations:
            with self.subTest(destination=destination):
                self.client.logout()

                response = self.client.post(
                    self.login_url,
                    self.login_data(next=destination),
                )

                self.assertRedirects(
                    response,
                    self.dashboard_url,
                    fetch_redirect_response=False,
                )

    def test_https_login_rejects_insecure_redirect(self) -> None:
        """An HTTPS login must not redirect to an insecure HTTP URL."""
        response = self.client.post(
            self.login_url,
            self.login_data(next="http://testserver/"),
            secure=True,
        )

        self.assertRedirects(
            response,
            self.dashboard_url,
            fetch_redirect_response=False,
        )

    def test_invalid_login_preserves_destination(self) -> None:
        """Authentication errors must not discard a valid destination."""
        response = self.client.post(
            self.login_url,
            self.login_data(
                password="IncorrectPassword",
                next=self.destination,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["next"],
            self.destination,
        )

        self.assertContains(
            response,
            f'name="next" value="{self.destination}"',
        )

        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_authenticated_user_cannot_reopen_login(self) -> None:
        """An authenticated user is returned to their workspace."""
        self.client.force_login(self.admin)

        response = self.client.get(self.login_url)

        self.assertRedirects(
            response,
            self.dashboard_url,
            fetch_redirect_response=False,
        )

    def test_logout_get_does_not_terminate_session(self) -> None:
        """GET requests must not perform logout."""
        self.client.force_login(self.admin)

        response = self.client.get(self.logout_url)

        self.assertEqual(response.status_code, 405)
        self.assertIn(SESSION_KEY, self.client.session)

    def test_logout_post_terminates_session(self) -> None:
        """A successful logout removes authenticated session state."""
        self.client.force_login(self.admin)

        response = self.client.post(self.logout_url)

        self.assertRedirects(
            response,
            self.login_url,
            fetch_redirect_response=False,
        )

        self.assertNotIn(SESSION_KEY, self.client.session)

        response = self.client.get(self.dashboard_url)

        self.assertRedirects(
            response,
            f"{self.login_url}?next={self.dashboard_url}",
            fetch_redirect_response=False,
        )

    def test_logout_requires_csrf_token(self) -> None:
        """An external site cannot force logout without CSRF proof."""
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        response = client.post(self.logout_url)

        self.assertEqual(response.status_code, 403)
        self.assertIn(SESSION_KEY, client.session)
        

    def test_valid_credentials_receive_relevant_restriction_message(self):
        """Correct credentials should receive meaningful account feedback."""

        status = User.AccountStatus

        cases = (
            (status.LOCKED, False, True, "account_locked"),
            (status.SUSPENDED, False, True, "account_suspended"),
            (status.ACTIVE, False, True, "authentication_disabled"),
            (status.ACTIVE, True, False, "account_not_claimed"),
        )

        for account_status, is_active, is_claimed, expected_code in cases:

            with self.subTest(code=expected_code):

                User.objects.filter(pk=self.admin.pk).update(
                    accountStatus=account_status,
                    is_active=is_active,
                    is_claimed=is_claimed,
                )

                response = self.client.post(
                    self.login_url,
                    self.login_data(),
                )

                self.assertEqual(response.status_code, 200)

                errors = (
                    response.context["form"]
                    .non_field_errors()
                    .as_data()
                )

                self.assertEqual(errors[0].code, expected_code)

                self.assertNotIn(
                    SESSION_KEY,
                    self.client.session,
                )

    def test_incorrect_password_does_not_disclose_account_status(self):
        """Account restrictions must not be exposed to unauthorized users."""

        for status in User.AccountStatus.values:

            with self.subTest(status=status):

                User.objects.filter(pk=self.admin.pk).update(
                    accountStatus=status,
                    is_active=status == User.AccountStatus.ACTIVE,
                )

                response = self.client.post(
                    self.login_url,
                    self.login_data(
                        password="IncorrectPassword123!",
                    ),
                )

                self.assertEqual(response.status_code, 200)

                errors = (
                    response.context["form"]
                    .non_field_errors()
                    .as_data()
                )

                self.assertEqual(
                    errors[0].code,
                    "invalid_credentials",
                )

                self.assertContains(
                    response,
                    "Invalid account identifier or password.",
                )

                self.assertNotIn(
                    SESSION_KEY,
                    self.client.session,
                )

    def test_unknown_identifier_receives_generic_credentials_error(self):

        response = self.client.post(
            self.login_url,
            self.login_data(
                identifier="unknown-account@example.com",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Invalid account identifier or password.",
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session,
        )
