"""Shared form fields for individual institutional provisioning."""

from datetime import date

from django import forms

from apps.core.forms import OperationForm
from apps.core.models.gender_model import Gender


class ProvisioningGenderChoiceField(forms.ModelChoiceField):
    """Display the institutional gender name rather than its model ID."""

    def label_from_instance(self, gender: Gender) -> str:
        return gender.name


class InstitutionalProvisioningForm(OperationForm):
    """Collect information shared by student and staff identities."""

    first_name = forms.CharField(
        max_length=50,
        label="First name",
    )

    middle_name = forms.CharField(
        max_length=50,
        required=False,
        label="Middle name",
    )

    last_name = forms.CharField(
        max_length=50,
        label="Last name",
    )

    gender = ProvisioningGenderChoiceField(
        queryset=Gender.objects.none(),
        empty_label="Select gender",
    )

    date_of_birth = forms.DateField(
        label="Date of birth",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
        help_text="Required for account identity verification.",
    )

    email = forms.EmailField(
        required=False,
        max_length=254,
        label="Email address",
        help_text="Optional institutional contact information.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["gender"].queryset = (
            Gender.objects.filter(is_active=True)
            .order_by("name")
        )

        self.fields["date_of_birth"].widget.attrs["max"] = (
            date.today().isoformat()
        )

    def clean_date_of_birth(self) -> date:
        """Reject future dates regardless of browser-side validation."""

        value = self.cleaned_data["date_of_birth"]

        if value > date.today():
            raise forms.ValidationError(
                "Date of birth cannot be in the future."
            )

        return value
    
class CredentialReissueForm(OperationForm):
    """Confirm replacement of the currently issued credential."""

    expected_token = forms.RegexField(
        regex=r"\A[0-9a-f]{64}\Z",
        max_length=64,
        widget=forms.HiddenInput,
    )