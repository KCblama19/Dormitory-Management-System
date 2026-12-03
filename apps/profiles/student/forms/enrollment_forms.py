from django import forms
from django.db.models import Q

from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.student_models import Student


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
    """
    Collect academic details for a new active enrollment.

    When opened from a student profile, the student is supplied by
    the authorized view and cannot be changed through submitted data.
    """

    class Meta(EnrollmentForm.Meta):
        fields = (
            "student",
            "academic_year",
            "program",
            "year_of_study",
            "start_date",
            "expected_graduation_date",
            "is_primary",
        )

    def __init__(self, *args, student=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["student"].queryset = (
            Student.objects.order_by(
                "first_name",
                "last_name",
                "student_id",
            )
        )

        self.fields["academic_year"].queryset = (
            AcademicYear.objects.active()
            .order_by("-start_date")
        )

        self.fields["program"].queryset = (
            Program.objects.available_for_enrollment()
            .order_by("name", "code")
        )

        self.fields["student"].empty_label = "Select student"
        self.fields["academic_year"].empty_label = "Select academic year"
        self.fields["program"].empty_label = "Select academic program"

        self.fields["year_of_study"].help_text = (
            "Enter the student's year within the program. "
            "Leave blank for language programs or when not applicable."
        )

        self.fields["start_date"].help_text = (
            "The effective start date of this academic enrollment."
        )

        self.fields["expected_graduation_date"].help_text = (
            "Leave blank if the expected graduation date is unknown "
            "or not applicable."
        )

        self.fields["is_primary"].help_text = (
            "A student may have only one active primary enrollment "
            "in an academic year."
        )

        if not self.is_bound:
            current_year_id = (
                AcademicYear.objects.active()
                .current()
                .values_list("pk", flat=True)
                .first()
            )

            if current_year_id is not None:
                self.initial.setdefault(
                    "academic_year",
                    current_year_id,
                )

        if student is not None:
            self._bind_student(student)

    def _bind_student(self, student: Student) -> None:
        """
        Fix the selected student to the profile identified by the URL.

        Django ignores submitted values for disabled fields and uses
        the server-provided initial value instead.
        """
        field = self.fields["student"]

        field.queryset = Student.objects.filter(pk=student.pk)
        field.disabled = True
        field.widget = forms.HiddenInput()

        self.initial["student"] = student.pk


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
