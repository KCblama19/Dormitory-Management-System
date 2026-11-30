"""Forms for institutional academic catalog management."""

from django.db.models import Q
from django import forms

from apps.core.forms import StyledFormMixin
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major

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

class MajorDetailsForm(StyledFormMixin, forms.ModelForm):
    """Collect major details without exposing operational status."""

    class Meta:
        model = Major
        fields = (
            "code",
            "name",
            "department",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        departments = Department.objects.active()

        # Existing majors may retain their current department
        # even when that department has become inactive.
        if self.instance.pk:
            departments = Department.objects.filter(
                Q(is_active=True)
                | Q(pk=self.instance.department_id)
            )

        self.fields["department"].queryset = departments.order_by(
            "code",
            "pk",
        )

        self.fields["department"].empty_label = "Select a department"
        