"""Input validation for the existing account-claim wizard."""

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone


class VerifyUserCredentialsForm(forms.Form):
    identifier = forms.CharField(label="Student or staff ID", max_length=10)
    temp_password = forms.CharField(
        label="Temporary password", widget=forms.PasswordInput,
    )

    def clean_identifier(self):
        """Both numeric student IDs and alphanumeric staff IDs are valid."""
        return self.cleaned_data["identifier"].strip()


class VerifyUserDOBForm(forms.Form):
    date_of_birth = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}), label="Date of birth",
    )

    def clean_date_of_birth(self):
        dob = self.cleaned_data["date_of_birth"]
        if dob > timezone.localdate():
            raise forms.ValidationError("Date of birth cannot be in the future.")
        return dob


class UpdateUserPasswordForm(forms.Form):
    new_password = forms.CharField(widget=forms.PasswordInput, label="New password")
    confirm_password = forms.CharField(widget=forms.PasswordInput, label="Confirm password")

    def clean_new_password(self):
        password = self.cleaned_data["new_password"]
        validate_password(password)
        return password

    def clean(self):
        data = super().clean()
        if data.get("new_password") and data.get("confirm_password"):
            if data["new_password"] != data["confirm_password"]:
                self.add_error("confirm_password", "Passwords do not match.")
        return data
