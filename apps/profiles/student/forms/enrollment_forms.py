from django import forms
from django.db.models import Q

from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program


class EnrollmentForm(StyledFormMixin, forms.ModelForm):
    """Collect the dates, program, and initial state of an enrollment."""

    class Meta:
        model = StudentEnrollment
        fields = (
            "student",
            "program",
            "academic_year",
            "is_primary",
            "year_of_study",
            "enrollment_status",
            "start_date",
            "end_date",
            "expected_graduation_date",
        )
        widgets = {
            "start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "expected_graduation_date": forms.DateInput(
                format="%Y-%m-%d", attrs={"type": "date"}
            ),
        }


class CreateEnrollmentForm(EnrollmentForm):
    """Validate the information used to create a new enrollment."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["program"].queryset = Program.objects.available_for_enrollment()


class UpdateEnrollmentForm(OperationForm):
    """Edit program and timeline details after enrollment creation."""

    program = forms.ModelChoiceField(queryset=Program.objects.all())
    year_of_study = forms.IntegerField(min_value=1, required=False)
    start_date = forms.DateField(
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    expected_graduation_date = forms.DateField(
        required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    def __init__(self, *args, current_program_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        available = Program.objects.available_for_enrollment()
        self.fields["program"].queryset = Program.objects.filter(
            Q(pk=current_program_id) | Q(pk__in=available.values("pk"))
        )


class EnrollmentEndForm(OperationForm):
    """Collect the effective end date for completion or withdrawal."""

    end_date = forms.DateField(
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )


class EnrollmentActionForm(OperationForm):
    """Select an enrollment in workflows that use a separate picker."""

    student_enrollment = forms.ModelChoiceField(queryset=StudentEnrollment.objects.all())
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))


class SetPrimaryEnrollmentForm(OperationForm):
    """Select an enrollment in workflows that use a separate picker."""

    student_enrollment = forms.ModelChoiceField(queryset=StudentEnrollment.objects.all())
