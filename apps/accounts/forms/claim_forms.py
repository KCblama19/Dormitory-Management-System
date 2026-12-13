"""Input validation for the institutional account-claim workflow."""

from datetime import date

from django import forms
from django.contrib.auth.password_validation import (
    password_validators_help_text_html,
    validate_password,
)
from django.utils import timezone


class VerifyUserCredentialsForm(forms.Form):
    """Collect the institution-issued ID and temporary password."""

    identifier = forms.CharField(
        label="Student or staff ID",
        max_length=10,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter your institutional ID",
                "autocomplete": "username",
                "autocapitalize": "none",
                "spellcheck": "false",
            }
        ),
    )

    temp_password = forms.CharField(
        label="Temporary password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter your temporary password",
                "autocomplete": "current-password",
            }
        ),
    )

    def clean_identifier(self) -> str:
        """Support both numeric and alphanumeric institutional IDs."""
        return self.cleaned_data["identifier"].strip()


class VerifyUserDOBForm(forms.Form):
    """Collect the date of birth used to verify institutional identity."""

    date_of_birth = forms.DateField(
        label="Date of birth",
        help_text="Use the date of birth registered with your university.",
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={
                "type": "date",
                "autocomplete": "bday",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date_of_birth"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_date_of_birth(self) -> date:
        """Reject dates of birth that are in the future."""
        dob = self.cleaned_data["date_of_birth"]

        if dob > timezone.localdate():
            raise forms.ValidationError(
                "Date of birth cannot be in the future."
            )

        return dob


class UpdateUserPasswordForm(forms.Form):
    """Collect and validate the account's permanent password."""

    new_password = forms.CharField(
        label="New password",
        strip=False,
        help_text=password_validators_help_text_html(),
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter a new password",
                "autocomplete": "new-password",
            }
        ),
    )

    confirm_password = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Re-enter your new password",
                "autocomplete": "new-password",
            }
        ),
    )

    def clean_new_password(self) -> str:
        """Apply the project's configured password validators."""
        password = self.cleaned_data["new_password"]

        validate_password(password)

        return password

    def clean(self) -> dict:
        """Ensure that both password fields contain the same value."""
        data = super().clean()

        new_password = data.get("new_password")
        confirm_password = data.get("confirm_password")

        if new_password and confirm_password:
            if new_password != confirm_password:
                self.add_error(
                    "confirm_password",
                    "Passwords do not match.",
                )

        return data
