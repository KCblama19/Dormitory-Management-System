import re
from datetime import date, datetime

from django import forms
from django.utils import timezone

from apps.accommodations.models import Campus
from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student


class CampusArrivalField(forms.DateTimeField):
    """Require a clock time in an actual arrival input."""

    widget = forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M:%S",
        attrs={"type": "datetime-local", "step": "1"},
    )

    def to_python(self, value) -> datetime | None:
        if isinstance(value, str) and value.strip() and not re.search(r"[T ]\d{2}:\d{2}", value):
            raise forms.ValidationError("Enter both the arrival date and the time.")
        if isinstance(value, date) and not isinstance(value, datetime):
            raise forms.ValidationError("Enter both the arrival date and the time.")

        return super().to_python(value)

    def validate(self, value: datetime | None) -> None:
        super().validate(value)
        if value is None:
            return

        now = timezone.now()
        if timezone.is_aware(value) != timezone.is_aware(now):
            raise forms.ValidationError("Use an arrival time with the project's timezone setting.")
        if value > now:
            raise forms.ValidationError("Actual arrival cannot be in the future.")


class CampusAssignmentForm(StyledFormMixin, forms.ModelForm):
    """Collect campus assignment data for existing form callers."""

    campus_arrival_date = CampusArrivalField(label="Actual campus arrival", required=False)

    class Meta:
        model = StudentAssignCampus
        fields = (
            "student",
            "campus",
            "academic_year",
            "campus_arrival_date",
            "start_date",
            "end_date",
            "status",
            "reason",
        )
        widgets = {
            "start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "reason": forms.Textarea(attrs={"rows": 3}),
        }


class AssignStudentCampusForm(OperationForm):
    """Collect the student's initial campus placement for an academic year."""

    student = forms.ModelChoiceField(queryset=Student.objects.all())
    campus = forms.ModelChoiceField(queryset=Campus.objects.active())
    academic_year = forms.ModelChoiceField(queryset=AcademicYear.objects.active())
    campus_arrival_date = CampusArrivalField(label="Actual campus arrival", required=False)
    start_date = forms.DateField(
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    reason = forms.CharField(
        max_length=255, required=False, widget=forms.Textarea(attrs={"rows": 3}),
    )


class CampusTransferDetailsForm(OperationForm):
    """Collect the destination and effective date for a campus transfer."""

    new_campus = forms.ModelChoiceField(queryset=Campus.objects.active())
    start_date = forms.DateField(
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    campus_arrival_date = CampusArrivalField(label="Actual campus arrival", required=False)
    reason = forms.CharField(
        max_length=255, required=False, widget=forms.Textarea(attrs={"rows": 3}),
    )


class TransferStudentCampusForm(CampusTransferDetailsForm):
    """Select an assignment for picker-based transfer workflows."""

    student_assignment = forms.ModelChoiceField(queryset=StudentAssignCampus.objects.active())


class CampusEndDetailsForm(OperationForm):
    """Collect the effective end date for a campus assignment."""

    end_date = forms.DateField(
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    reason = forms.CharField(
        max_length=255, required=False, widget=forms.Textarea(attrs={"rows": 3}),
    )


class EndCampusAssignmentForm(CampusEndDetailsForm):
    """Select an assignment for picker-based end workflows."""

    student_assignment = forms.ModelChoiceField(queryset=StudentAssignCampus.objects.active())


class RecordCampusArrivalForm(OperationForm):
    """Record or correct the actual arrival time of an assignment."""

    campus_arrival_date = CampusArrivalField(label="Actual campus arrival")
