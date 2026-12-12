
from django import forms

from apps.core.forms import StyledFormMixin, TimezoneSelect
from apps.core.timezones import timezone_choices
from apps.university.models import University


class UniversityForm(StyledFormMixin, forms.ModelForm):
    """Collect university configuration and operational status."""

    default_timezone = forms.ChoiceField(
        label="Default timezone",
        widget=TimezoneSelect,
        required=False,
        choices=lambda: (("", "No default"), *timezone_choices()),
        help_text="Optional starting suggestion for new campuses.",
    )

    class Meta:
        model = University
        fields = (
            "code",
            "name",
            "website",
            "default_timezone",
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
            "default_timezone",
        )

    def clean(self):
        values = super().clean()
        if self.instance.pk and self.add_prefix("default_timezone") not in self.data:
            values.pop("default_timezone", None)
        return values
