from django import forms

from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.models.academic_year import AcademicYear


class AcademicYearForm(StyledFormMixin, forms.ModelForm):
    """Edit academic year data, including flags for existing callers."""

    class Meta:
        model = AcademicYear
        fields = ("name", "start_date", "end_date", "is_current", "is_active")
        widgets = {
            "start_date": forms.DateInput(
                format="%Y-%m-%d", attrs={"type": "date"}
            ),
            "end_date": forms.DateInput(
                format="%Y-%m-%d", attrs={"type": "date"}
            ),
        }


class AcademicYearDetailsForm(AcademicYearForm):
    """Collect the name and dates for the academic year management pages."""

    class Meta(AcademicYearForm.Meta):
        fields = ("name", "start_date", "end_date")


class SetAcademicYearCurrentForm(OperationForm):
    """Select an active academic year in workflows that use a picker."""

    academic_year = forms.ModelChoiceField(queryset=AcademicYear.objects.active())
