
"""Multi-identifier login form for the DMS authentication backend."""

from django import forms
from django.contrib.auth import authenticate

from apps.accounts.backends.profile_identifier_backend import (
    AccountLoginRestricted,
)


class LoginForm(forms.Form):
    """Authenticate an activated institutional account."""

    identifier = forms.CharField(
        label="Account identifier",
        max_length=254,
        help_text=(
            "Use your student ID, staff ID, or registered email."
        ),
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter your account identifier",
                "autocomplete": "username",
                "autocapitalize": "none",
                "spellcheck": "false",
            }
        ),
    )

    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter your password",
                "autocomplete": "current-password",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop("request", None)

        super().__init__(*args, **kwargs)

        self.user = None

    def clean_identifier(self) -> str:
        """Remove accidental whitespace from the account identifier."""

        return self.cleaned_data["identifier"].strip()

    def clean(self) -> dict:
        """
        Authenticate credentials and display relevant account feedback.

        The authentication backend only reports administrative
        restrictions after verifying the supplied password.
        """

        data = super().clean()

        if not data.get("identifier") or not data.get("password"):
            return data

        try:
            user = authenticate(
                request=self.request,
                username=data["identifier"],
                password=data["password"],
                report_restrictions=True,
            )

        except AccountLoginRestricted as exc:
            raise forms.ValidationError(
                exc.message,
                code=exc.code,
            ) from exc

        # Retain a defensive check in case another authentication
        # backend is configured in a future deployment.
        if (
            user is None
            or not user.is_claimed
            or not user.is_active
            or user.accountStatus != user.AccountStatus.ACTIVE
        ):
            raise forms.ValidationError(
                "Invalid account identifier or password.",
                code="invalid_credentials",
            )

        self.user = user

        return data
