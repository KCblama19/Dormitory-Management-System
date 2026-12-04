from django import forms
from django.db.models import Q

from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.student_models import Student

from apps.core.policies import AcademicPolicy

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


class EnrollmentProgressionForm(CreateEnrollmentForm):
    """
    Register a later academic enrollment using an existing record
    as the student's academic reference.
    """

    def __init__(
        self,
        *args,
        source_enrollment: StudentEnrollment,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        self.source_enrollment = source_enrollment

        self.fields["academic_year"].queryset = (
            AcademicYear.objects.active()
            .filter(
                start_date__gt=(
                    source_enrollment.academic_year.start_date
                ),
            )
            .order_by("start_date")
        )

        self.fields["academic_year"].help_text = (
            "Select an active academic year after the source "
            "enrollment's academic year."
        )

        self.fields["year_of_study"].help_text = (
            "Enter the student's actual year of study. "
            "Progression does not automatically increment this value."
        )

        if not self.is_bound:
            self.initial["academic_year"] = (
                self.fields["academic_year"].queryset
                .values_list("pk", flat=True)
                .first()
            )

            if self.fields["program"].queryset.filter(
                pk=source_enrollment.program_id,
            ).exists():
                self.initial["program"] = (
                    source_enrollment.program_id
                )
                
                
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


class EnrollmentCorrectionForm(UpdateEnrollmentForm):
    """
    Extend the existing enrollment update form with stale-record
    protection and restrictions for closed academic records.
    """

    expected_updated_at = forms.DateTimeField(
        widget=forms.HiddenInput(),
        required=True,
    )

    def __init__(
        self,
        *args,
        enrollment: StudentEnrollment,
        **kwargs,
    ):
        super().__init__(
            *args,
            current_program_id=enrollment.program_id,
            **kwargs,
        )

        self.enrollment = enrollment

        self.initial.setdefault(
            "expected_updated_at",
            enrollment.updated_at.isoformat(),
        )

        self.fields["program"].queryset = (
            self.fields["program"].queryset.order_by(
                "name",
                "code",
            )
        )

        self.fields["year_of_study"].help_text = (
            "Correct the student's year within the program. "
            "Leave blank for language programs."
        )

        self.fields["expected_graduation_date"].help_text = (
            "Leave blank if the expected graduation date is unknown "
            "or not applicable."
        )

        status = StudentEnrollment.EnrollmentStatus

        if enrollment.enrollment_status in {
            status.COMPLETED,
            status.WITHDRAWN,
        }:
            # A closed record retains its original program, even
            # when that program is no longer available for enrollment.
            self.fields["program"].queryset = (
                Program.objects.filter(
                    pk=enrollment.program_id,
                )
            )

            self.fields["program"].help_text = (
                "The academic program cannot be changed because "
                "this enrollment is closed."
            )

        else:
            self.fields["program"].help_text = (
                "Change this only to correct an incorrectly recorded "
                "program, not to record an academic transfer."
            )
            

class EnrollmentEndForm(OperationForm):
    """Collect the effective end date for completion or withdrawal."""

    end_date = forms.DateField(
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )


class EnrollmentStatusConfirmationForm(OperationForm):
    """Require the version of the record reviewed by the administrator."""

    expected_updated_at = forms.DateTimeField(
        widget=forms.HiddenInput(),
        required=True,
    )


class PrimaryEnrollmentConfirmationForm(
    EnrollmentStatusConfirmationForm,
):
    """
    Capture the target enrollment and the current primary record
    reviewed by the administrator.
    """

    expected_primary_id = forms.IntegerField(
        min_value=0,
        required=True,
        widget=forms.HiddenInput(),
    )

    expected_primary_updated_at = forms.DateTimeField(
        required=False,
        widget=forms.HiddenInput(),
    )

    def clean(self):
        cleaned_data = super().clean()

        primary_id = cleaned_data.get("expected_primary_id")
        primary_version = cleaned_data.get(
            "expected_primary_updated_at",
        )

        if primary_id is None:
            return cleaned_data

        if primary_id > 0 and primary_version is None:
            self.add_error(
                "expected_primary_updated_at",
                "The existing primary enrollment confirmation is required.",
            )

        elif primary_id == 0 and primary_version is not None:
            self.add_error(
                "expected_primary_updated_at",
                "The primary enrollment confirmation is inconsistent.",
            )

        return cleaned_data
    

class EnrollmentClosureConfirmationForm(EnrollmentEndForm):
    """Confirm completion or withdrawal with an effective end date."""

    expected_updated_at = forms.DateTimeField(
        widget=forms.HiddenInput(),
        required=True,
    )
    

class EnrollmentActionForm(OperationForm):
    """Select an enrollment in workflows that use a separate picker."""

    student_enrollment = forms.ModelChoiceField(queryset=StudentEnrollment.objects.all())
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))


class SetPrimaryEnrollmentForm(OperationForm):
    """Select an enrollment in workflows that use a separate picker."""

    student_enrollment = forms.ModelChoiceField(queryset=StudentEnrollment.objects.all())

class EnrollmentDirectoryFilterForm(OperationForm):
    """Validate search and filtering of academic enrollment records."""

    q = forms.CharField(
        label="Search",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "type": "search",
                "placeholder": "Search by student name, ID or program",
                "autocomplete": "off",
            },
        ),
    )

    academic_year = forms.ModelChoiceField(
        label="Academic year",
        queryset=AcademicYear.objects.none(),
        required=False,
        empty_label="All academic years",
    )

    program = forms.ModelChoiceField(
        label="Program",
        queryset=Program.objects.none(),
        required=False,
        empty_label="All programs",
    )

    enrollment_status = forms.ChoiceField(
        label="Enrollment status",
        required=False,
        choices=[
            ("", "All statuses"),
            *StudentEnrollment.EnrollmentStatus.choices,
        ],
    )

    primary = forms.ChoiceField(
        label="Primary designation",
        required=False,
        choices=[
            ("", "All enrollments"),
            ("primary", "Primary"),
            ("non-primary", "Non-primary"),
        ],
    )

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)

        if AcademicPolicy.is_global_admin(actor):
            # Include inactive catalog references because they may
            # still belong to valid historical enrollment records.
            academic_years = AcademicYear.objects.all()
            programs = Program.objects.all()

        elif AcademicPolicy.is_student_account(actor):
            # Students only receive filter choices associated with
            # their own academic records.
            own_enrollments = (
                StudentEnrollment.objects.filter(
                    student__user_id=actor.pk,
                )
            )

            academic_years = AcademicYear.objects.filter(
                pk__in=own_enrollments.values("academic_year_id"),
            )

            programs = Program.objects.filter(
                pk__in=own_enrollments.values("program_id"),
            )

        else:
            academic_years = AcademicYear.objects.none()
            programs = Program.objects.none()

        self.fields["academic_year"].queryset = (
            academic_years.order_by("-start_date")
        )

        self.fields["program"].queryset = (
            programs.order_by("name", "code")
        )