"""Forms for institutional academic catalog management."""

from django import forms

from apps.core.forms import StyledFormMixin
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department

class DegreeDetailsForm(StyledFormMixin, forms.ModelForm):
    """
    Collect academic degree configuration independently
    of its operational status.

    Activation, deactivation, and deletion are handled
    separately through the domain service.
    """

    class Meta:
        model = Degree

        fields = (
            "code",
            "name",
            "academic_level",
            "duration_years",
        )

class DepartmentDetailsForm(StyledFormMixin, forms.ModelForm):
    """Collect department details independently of operational status."""

    class Meta:
        model = Department
        fields = (
            "code",
            "name",
        )
