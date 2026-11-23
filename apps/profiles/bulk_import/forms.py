"""Validation for one row of an institutional student or staff roster."""

from datetime import date, datetime

from django import forms

from apps.accommodations.models import Building, Campus
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.forms.campus_assignment_forms import CampusArrivalField
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student


class IdentityRowForm(forms.Form):
    """Fields needed to provision a claimable account."""

    date_of_birth = forms.DateField(input_formats=("%Y-%m-%d",))
    account_email = forms.EmailField(required=False)
    first_name = forms.CharField(max_length=50)
    middle_name = forms.CharField(max_length=50, required=False)
    last_name = forms.CharField(max_length=50)
    gender_id = forms.ModelChoiceField(queryset=Gender.objects.all())

    def clean_date_of_birth(self):
        value = self.cleaned_data["date_of_birth"]
        if value > date.today():
            raise forms.ValidationError("Date of birth cannot be in the future.")
        return value


class StudentImportRowForm(IdentityRowForm):
    """Validate one student, optionally including enrollment and campus placement."""

    student_id = forms.CharField(max_length=10)
    nationality = Student._meta.get_field("nationality").formfield()
    bio = forms.CharField(max_length=300, required=False)
    admission_status = forms.ChoiceField(
        choices=Student.AdmissionStatus.choices, required=False
    )
    eligibility_status = forms.ChoiceField(
        choices=Student.EligibilityStatus.choices, required=False
    )

    academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.active(), to_field_name="name", required=False
    )
    program_code = forms.ModelChoiceField(
        queryset=Program.objects.available_for_enrollment(),
        to_field_name="code", required=False,
    )
    enrollment_start_date = forms.DateField(required=False, input_formats=("%Y-%m-%d",))
    year_of_study = forms.IntegerField(required=False, min_value=1)
    expected_graduation_date = forms.DateField(required=False, input_formats=("%Y-%m-%d",))

    campus_id = forms.ModelChoiceField(queryset=Campus.objects.active(), required=False)
    campus_start_date = forms.DateField(required=False, input_formats=("%Y-%m-%d",))
    campus_arrival_date = CampusArrivalField(required=False)

    def clean(self):
        data = super().clean()
        program = data.get("program_code")
        campus = data.get("campus_id")
        if (program or campus) and not data.get("academic_year"):
            self.add_error("academic_year", "Academic year is required when setting an enrollment or campus.")
        if program and not data.get("enrollment_start_date"):
            self.add_error("enrollment_start_date", "Enrollment start date is required with a program.")
        if not program and any(
            data.get(name) for name in
            ("enrollment_start_date", "year_of_study", "expected_graduation_date")
        ):
            self.add_error("program_code", "Program code is required with enrollment details.")
        if campus and not data.get("campus_start_date"):
            self.add_error("campus_start_date", "Campus start date is required with a campus.")
        if not campus and any(data.get(name) for name in ("campus_start_date", "campus_arrival_date")):
            self.add_error("campus_id", "Campus ID is required with campus placement details.")
        if isinstance(self.data.get("campus_arrival_date"), datetime):
            self.add_error(
                "campus_arrival_date",
                "Enter an ISO timestamp as text so Excel cannot replace a missing clock time with midnight.",
            )
        return data


class StaffImportRowForm(IdentityRowForm):
    """Validate one building staff identity and its placement."""

    staff_id = forms.CharField(max_length=10)
    building_id = forms.ModelChoiceField(queryset=Building.objects.all())
    role = forms.ChoiceField(choices=Staff.Role.choices, required=False)
