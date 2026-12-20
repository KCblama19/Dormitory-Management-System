"""Regression tests for the account activation interface."""

from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from apps.accounts.forms.claim_forms import (
    UpdateUserPasswordForm,
    VerifyUserCredentialsForm,
    VerifyUserDOBForm,
)
from apps.accounts.forms.login_form import LoginForm
from apps.accounts.views.claim_views import (
    UpdatePasswordView,
    VerifyCredentialsView,
    VerifyUserDOBView,
)


class ClaimPresentationTests(SimpleTestCase):
    """Verify the presentation of each account claiming stage."""

    def setUp(self) -> None:
        self.factory = RequestFactory()

    def test_bound_auth_widgets_keep_passwords_out_of_generated_markup(self):
        submitted = "FictionalUiCredential-938!"
        for form_type, fields, autocomplete in (
            (LoginForm, ("password",), "current-password"),
            (VerifyUserCredentialsForm, ("temp_password",), "current-password"),
            (UpdateUserPasswordForm, ("new_password", "confirm_password"), "new-password"),
        ):
            form = form_type({name: submitted for name in fields})
            for name in fields:
                with self.subTest(form=form_type.__name__, field=name):
                    html = str(form[name])
                    self.assertFalse(submitted in html)
                    self.assertTrue('type="password"' in html)
                    self.assertTrue(f'autocomplete="{autocomplete}"' in html)
        for form_type in (LoginForm, VerifyUserCredentialsForm):
            self.assertIn('autocomplete="username"', str(form_type()["identifier"]))
        self.assertIn('autocomplete="bday"', str(VerifyUserDOBForm()["date_of_birth"]))

    def render_stage(self, view_class, url_name: str) -> str:
        """
        Render a claim stage using its actual form and view context.

        I test presentation independently here. Session verification
        and account activation require separate integration tests.
        """
        request = self.factory.get(reverse(url_name))
        request.user = AnonymousUser()

        view = view_class()
        view.setup(request)

        context = view.get_context_data()

        return render_to_string(
            view.template_name,
            context,
            request=request,
        )

    def test_credentials_stage(self) -> None:
        """The first stage displays the institutional credentials form."""
        html = self.render_stage(
            VerifyCredentialsView,
            "accounts:verify-credentials",
        )

        self.assertIn("Step 1 of 3", html)
        self.assertIn("Verify your credentials", html)
        self.assertIn('name="identifier"', html)
        self.assertIn('name="temp_password"', html)
        self.assertNotIn("css/legacy.css", html)

    def test_identity_stage(self) -> None:
        """The second stage displays the date-of-birth form."""
        html = self.render_stage(
            VerifyUserDOBView,
            "accounts:verify-dob",
        )

        self.assertIn("Step 2 of 3", html)
        self.assertIn("Verify your identity", html)
        self.assertIn('name="date_of_birth"', html)
        self.assertNotIn('name="temp_password"', html)

    def test_password_stage(self) -> None:
        """The final stage displays the correct activation action."""
        html = self.render_stage(
            UpdatePasswordView,
            "accounts:update-password",
        )

        self.assertIn("Step 3 of 3", html)
        self.assertIn("Set your account password", html)
        self.assertIn("Activate account", html)
        self.assertIn('name="new_password"', html)
        self.assertIn('name="confirm_password"', html)

    def test_password_fields_preserve_whitespace(self) -> None:
        """Password fields must preserve the exact submitted value."""
        password = " ExamplePassword123! "

        password_fields = (
            LoginForm().fields["password"],
            VerifyUserCredentialsForm().fields["temp_password"],
            UpdateUserPasswordForm().fields["new_password"],
            UpdateUserPasswordForm().fields["confirm_password"],
        )

        for field in password_fields:
            with self.subTest(label=field.label):
                self.assertEqual(
                    field.clean(password),
                    password,
                )
