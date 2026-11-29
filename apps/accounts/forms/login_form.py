"""Multi-identifier login form for the DMS authentication backend."""

from django import forms
from django.contrib.auth import authenticate


class LoginForm(forms.Form):
    """Authenticate an activated institutional account."""

    identifier = forms.CharField(
        label="Account identifier",
        max_length=254,
        help_text="Use your student ID, staff ID, or registered email.",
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
        """Authenticate the account and enforce its activation state."""
        data = super().clean()

        if not data.get("identifier") or not data.get("password"):
            return data

        user = authenticate(
            request=self.request,
            username=data["identifier"],
            password=data["password"],
        )

        # An unclaimed or restricted account must not gain access,
        # even if another authentication backend accepts its password.
        if (
            user is None
            or not user.is_claimed
            or not user.is_active
            or user.accountStatus != user.AccountStatus.ACTIVE
        ):
            raise forms.ValidationError(
                "Invalid credentials or account not activated."
            )

        self.user = user

        return data