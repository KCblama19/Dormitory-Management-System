"""Validation for one row of an institutional student or staff roster."""
import re

from django.utils import timezone
from datetime import date, datetime


from django import forms

from apps.accommodations.models import Building, Campus
from apps.core.models.gender_model import Gender
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.forms.campus_assignment_forms import (
    CampusArrivalField,
    localize_campus_arrival,
)
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student


class CampusImportArrivalField(forms.Field):
    """
    Parse an actual arrival timestamp supplied by a roster.

    Naive timestamps are interpreted in the selected campus timezone.
    Explicit offsets represent absolute timestamps.

    Excel datetime cells are rejected because Excel cannot reliably
    distinguish a date-only cell from a deliberate midnight timestamp.
    """

    def to_python(self, value) -> datetime | None:
        if value in self.empty_values:
            return None

        if isinstance(value, (date, datetime)):
            raise forms.ValidationError(
                "Enter an ISO timestamp as text rather than an "
                "Excel date or datetime cell."
            )

        if not isinstance(value, str):
            raise forms.ValidationError(
                "Enter a valid arrival date and time."
            )

        value = value.strip()

        # Accept a local ISO timestamp or one with an explicit
        # UTC offset. Require both the calendar date and clock time.
        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[T ]"
            r"\d{2}:\d{2}(?::\d{2})?"
            r"(?:Z|[+-]\d{2}:\d{2})?",
            value,
        ):
            raise forms.ValidationError(
                "Enter an ISO timestamp containing both a date "
                "and time, such as 2026-09-01T09:30:00."
            )

        if value.endswith("Z"):
            value = value[:-1] + "+00:00"

        try:
            return datetime.fromisoformat(value)

        except ValueError as exc:
            raise forms.ValidationError(
                "Enter a valid arrival date and time."
            ) from exc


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
    building_id = forms.ModelChoiceField(queryset=Building.objects.active(), required=False)
    campus_start_date = forms.DateField(required=False, input_formats=("%Y-%m-%d",))
    campus_arrival_date = CampusImportArrivalField(
        required=False,
    )
    
    def clean(self):
        """
        Validate dependent academic fields and resolve actual arrival
        timestamps using the selected campus configuration.
        """
        data = super().clean()

        program = data.get("program_code")
        campus = data.get("campus_id")
        building = data.get("building_id")
        if building and (campus is None or building.campus_id != campus.pk):
            self.add_error("building_id", "The authorized building must belong to the selected campus.")
        academic_year = data.get("academic_year")

        if (program or campus) and not academic_year:
            self.add_error(
                "academic_year",
                "Academic year is required when setting "
                "an enrollment or campus.",
            )

        if program and not data.get("enrollment_start_date"):
            self.add_error(
                "enrollment_start_date",
                "Enrollment start date is required with a program.",
            )

        enrollment_fields = (
            "enrollment_start_date",
            "year_of_study",
            "expected_graduation_date",
        )

        if not program and any(
            data.get(name)
            for name in enrollment_fields
        ):
            self.add_error(
                "program_code",
                "Program code is required with enrollment details.",
            )

        if campus and not data.get("campus_start_date"):
            self.add_error(
                "campus_start_date",
                "Campus start date is required with a campus.",
            )

        if not campus and any(
            data.get(name)
            for name in (
                "campus_start_date",
                "campus_arrival_date",
            )
        ):
            self.add_error(
                "campus_id",
                "Campus ID is required with campus placement details.",
            )

        arrival = data.get("campus_arrival_date")

        data["expected_campus_timezone"] = None

        if campus is not None and arrival is not None:

            try:
                if timezone.is_aware(arrival):
                    # An explicit offset already identifies an
                    # absolute instant. Validate it without changing
                    # its meaning.
                    arrival = CampusArrivalField().clean(
                        arrival,
                    )

                else:
                    # Local timestamps must use the selected campus
                    # timezone, never the project default timezone.
                    arrival = localize_campus_arrival(
                        arrival,
                        campus,
                    )

                    data["expected_campus_timezone"] = (
                        campus.timezone
                    )

            except forms.ValidationError as exc:
                self.add_error(
                    "campus_arrival_date",
                    exc,
                )

            else:
                data["campus_arrival_date"] = arrival

        return data


class StudentAcademicImportRowForm(forms.Form):
    """
    Validate academic record additions for an existing student.

    Unlike StudentImportRowForm, this form does not require personal
    identity or account-provisioning information.

    It only validates academic enrollment and campus placement data.
    """

    academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.active(),
        to_field_name="name",
        required=False,
    )

    program_code = forms.ModelChoiceField(
        queryset=Program.objects.available_for_enrollment(),
        to_field_name="code",
        required=False,
    )

    enrollment_start_date = forms.DateField(
        required=False,
        input_formats=("%Y-%m-%d",),
    )

    year_of_study = forms.IntegerField(
        required=False,
        min_value=1,
    )

    expected_graduation_date = forms.DateField(
        required=False,
        input_formats=("%Y-%m-%d",),
    )

    campus_id = forms.ModelChoiceField(
        queryset=Campus.objects.active(),
        required=False,
    )

    building_id = forms.ModelChoiceField(queryset=Building.objects.active(), required=False)
    campus_start_date = forms.DateField(
        required=False,
        input_formats=("%Y-%m-%d",),
    )

    campus_arrival_date = CampusImportArrivalField(
        required=False,
    )

    def clean(self):
        """
        Validate dependent enrollment and campus placement fields.

        Naive arrival timestamps are interpreted in the selected
        campus timezone. Explicit UTC offsets retain their meaning.
        """

        data = super().clean()

        program = data.get("program_code")
        campus = data.get("campus_id")
        building = data.get("building_id")
        if building and (campus is None or building.campus_id != campus.pk):
            self.add_error("building_id", "The authorized building must belong to the selected campus.")
        academic_year = data.get("academic_year")

        if not program and not campus:
            self.add_error(
                "__all__",
                "Provide an enrollment or campus placement "
                "to import.",
            )

        if (program or campus) and not academic_year:
            self.add_error(
                "academic_year",
                "Academic year is required when creating "
                "an enrollment or campus placement.",
            )

        if program and not data.get("enrollment_start_date"):
            self.add_error(
                "enrollment_start_date",
                "Enrollment start date is required with a program.",
            )

        enrollment_fields = (
            "enrollment_start_date",
            "year_of_study",
            "expected_graduation_date",
        )

        if not program and any(
            data.get(name)
            for name in enrollment_fields
        ):
            self.add_error(
                "program_code",
                "Program code is required with enrollment details.",
            )

        if campus and not data.get("campus_start_date"):
            self.add_error(
                "campus_start_date",
                "Campus placement start date is required.",
            )

        if not campus and any(
            data.get(name)
            for name in (
                "campus_start_date",
                "campus_arrival_date",
            )
        ):
            self.add_error(
                "campus_id",
                "Campus is required with campus placement details.",
            )

        arrival = data.get("campus_arrival_date")

        data["expected_campus_timezone"] = None

        if campus is not None and arrival is not None:

            try:
                if timezone.is_aware(arrival):

                    # An explicit UTC offset already identifies
                    # an absolute instant. Preserve its meaning.
                    arrival = CampusArrivalField().clean(
                        arrival,
                    )

                else:

                    # Interpret local timestamps using the selected
                    # campus timezone, not the project timezone.
                    arrival = localize_campus_arrival(
                        arrival,
                        campus,
                    )

                    data["expected_campus_timezone"] = (
                        campus.timezone
                    )

            except forms.ValidationError as exc:
                self.add_error(
                    "campus_arrival_date",
                    exc,
                )

            else:
                data["campus_arrival_date"] = arrival

        return data


class StaffImportRowForm(IdentityRowForm):
    """Validate one building staff identity and its placement."""

    staff_id = forms.CharField(max_length=10)
    building_id = forms.ModelChoiceField(queryset=Building.objects.all())
    role = forms.ChoiceField(choices=Staff.Role.choices, required=False)
