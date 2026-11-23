"""Editable contact information for an already-provisioned account."""

from django import forms
from django.utils import timezone

from apps.accounts.models import User


class UserAdminForm(forms.ModelForm):
    """Edit contact details without changing roles or account lifecycle.

    Student and staff provisioning goes through the onboarding services.
    Account status changes must use their corresponding domain services.
    """

    class Meta:
        model = User
        fields = ("email", "phone_number", "date_of_birth")
        widgets = {
            "date_of_birth": forms.DateInput(attrs={"type": "date"}),
        }

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get("date_of_birth")
        if dob and dob > timezone.localdate():
            raise forms.ValidationError("Date of birth cannot be in the future.")
        return dob
