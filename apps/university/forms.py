
from django import forms

from apps.core.forms import StyledFormMixin
from apps.university.models import University


class UniversityForm(StyledFormMixin, forms.ModelForm):
    """Collect university configuration and operational status."""

    class Meta:
        model = University
        fields = (
            "code",
            "name",
            "website",
            "is_active",
        )

    def clean_code(self) -> str:
        return self.cleaned_data["code"].strip().upper()

    def clean_name(self) -> str:
        return self.cleaned_data["name"].strip()


class UniversityDetailsForm(UniversityForm):
    """
    Collect university identity and contact information.

    Operational status is deliberately excluded because activation
    and deactivation must go through dedicated service operations.
    """

    class Meta(UniversityForm.Meta):
        fields = (
            "code",
            "name",
            "website",
        )
