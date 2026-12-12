import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.core import signing

from django.conf import settings

from django import forms
from django.utils import timezone

from apps.core.policies import AcademicPolicy

from apps.accommodations.models import Building, Campus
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

class CampusLocalArrivalField(forms.Field):
    """
    Collect an actual arrival as a local wall-clock datetime.

    The campus is selected separately, so timezone interpretation
    must be deferred until the form has validated that campus.
    """

    widget = forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M:%S",
        attrs={
            "type": "datetime-local",
            "step": "1",
        },
    )

    def to_python(self, value) -> datetime | None:
        """Parse the local datetime without assuming a timezone."""
        if value in self.empty_values:
            return None

        if isinstance(value, datetime):
            parsed = value

        elif isinstance(value, str):
            value = value.strip()

            if not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?",
                value,
            ):
                raise forms.ValidationError(
                    "Enter both the local arrival date and time."
                )

            try:
                parsed = datetime.fromisoformat(value)

            except ValueError as exc:
                raise forms.ValidationError(
                    "Enter a valid arrival date and time."
                ) from exc

        else:
            raise forms.ValidationError(
                "Enter a valid arrival date and time."
            )

        if timezone.is_aware(parsed):
            raise forms.ValidationError(
                "Enter the campus's local time without a timezone offset."
            )

        return parsed


def localize_campus_arrival(
    value: datetime | None,
    campus: Campus,
) -> datetime | None:
    """
    Interpret a local arrival datetime in the selected campus timezone.

    Django's datetime validation handles ambiguous or nonexistent local
    times during daylight-saving transitions. The existing arrival field
    also rejects timestamps that represent future events.
    """
    if value is None:
        return None

    if not settings.USE_TZ:
        raise forms.ValidationError(
            "Campus-local arrival recording requires timezone support."
        )

    try:
        campus_timezone = ZoneInfo(campus.timezone)

    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise forms.ValidationError(
            "The selected campus has an invalid timezone configuration."
        ) from exc

    with timezone.override(campus_timezone):
        return CampusArrivalField().clean(value)
    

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


class CampusPlacementChoiceField(forms.ModelChoiceField):
    """Distinguish campuses and show their configured local timezone."""

    def label_from_instance(self, campus: Campus) -> str:
        return (
            f"{campus.name} ({campus.code})"
            f" — {campus.university.name}"
            f" — {campus.timezone}"
        )


class CampusBuildingSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        if hasattr(value, "instance"):
            option["attrs"]["data-campus"] = value.instance.campus_id
        return option


class CreateCampusPlacementForm(AssignStudentCampusForm):
    """
    Collect a new academic campus placement.

    Profile-scoped creation binds the student identity to the
    server-provided student rather than trusting submitted data.
    """

    campus = CampusPlacementChoiceField(
        queryset=Campus.objects.none(),
        empty_label="Select campus",
    )
    building = forms.ModelChoiceField(
        queryset=Building.objects.none(), required=False, empty_label="Campus placement only",
        widget=CampusBuildingSelect,
        help_text="Select a building to authorize housing there and enter the placement reason below.",
    )

    campus_arrival_date = CampusLocalArrivalField(
        label="Actual campus arrival",
        required=False,
        help_text=(
            "Enter the actual arrival in the selected campus's "
            "local timezone. Leave blank if it is unknown."
        ),
    )

    def __init__(self, *args, student=None, **kwargs):
        super().__init__(*args, **kwargs)
        buildings = Building.objects.active().filter(campus__is_active=True, campus__university__is_active=True)
        if self.is_bound:
            try:
                campus_id = int(self.data.get(self.add_prefix("campus")))
            except (TypeError, ValueError):
                campus_id = None
            buildings = buildings.filter(campus_id=campus_id)
        self.fields["building"].queryset = buildings.order_by("campus__name", "name", "pk")

        self.fields["student"].queryset = (
            Student.objects.order_by(
                "first_name",
                "last_name",
                "student_id",
            )
        )

        self.fields["campus"].queryset = (
            Campus.objects.active()
            .select_related("university")
            .order_by(
                "university__name",
                "name",
                "code",
            )
        )

        self.fields["academic_year"].queryset = (
            AcademicYear.objects.active()
            .order_by("-start_date")
        )

        self.fields["student"].empty_label = "Select student"

        self.fields["academic_year"].empty_label = (
            "Select academic year"
        )

        self.fields["start_date"].label = "Placement start date"

        self.fields["start_date"].help_text = (
            "The effective start date of the student's "
            "academic campus placement."
        )

        self.fields["reason"].label = "Placement reason"

        self.fields["reason"].help_text = (
            "Optional explanation for assigning the student "
            "to this campus."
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
        """Prevent changes to a profile-scoped student identity."""
        field = self.fields["student"]

        field.queryset = Student.objects.filter(
            pk=student.pk,
        )

        field.disabled = True
        field.widget = forms.HiddenInput()

        self.initial["student"] = student.pk

    def clean(self):
        """
        Interpret the arrival only after the selected campus has
        passed ModelChoiceField validation.
        """
        cleaned_data = super().clean()

        campus = cleaned_data.get("campus")
        arrival = cleaned_data.get("campus_arrival_date")

        if campus is not None and arrival is not None:
            try:
                cleaned_data["campus_arrival_date"] = (
                    localize_campus_arrival(
                        arrival,
                        campus,
                    )
                )

            except forms.ValidationError as exc:
                self.add_error(
                    "campus_arrival_date",
                    exc,
                )

        return cleaned_data
    
    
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


class CampusPlacementTransferForm(CampusTransferDetailsForm):
    """
    Collect an academic campus transfer for a fixed source placement.

    The student and academic year cannot be changed through the form.
    Destination arrival is interpreted using the selected campus's
    local timezone.
    """

    TIMEZONE_SNAPSHOT_SALT = "profiles.campus-placement-transfer"

    new_campus = CampusPlacementChoiceField(
        label="Destination campus",
        queryset=Campus.objects.none(),
        empty_label="Select destination campus",
    )

    campus_arrival_date = CampusLocalArrivalField(
        label="Actual destination arrival",
        required=False,
        help_text=(
            "Enter the actual arrival in the destination campus's "
            "local timezone. Leave blank if it is unknown."
        ),
    )

    expected_updated_at = forms.DateTimeField(
        widget=forms.HiddenInput(),
        error_messages={
            "required": (
                "The placement confirmation is missing. "
                "Reload the transfer form."
            ),
            "invalid": (
                "The placement confirmation is invalid. "
                "Reload the transfer form."
            ),
        },
    )

    destination_timezone_snapshot = forms.CharField(
        widget=forms.HiddenInput(),
        error_messages={
            "required": (
                "The destination campus confirmation is missing. "
                "Reload the transfer form."
            ),
        },
    )

    def __init__(
        self,
        *args,
        assignment: StudentAssignCampus,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        self.assignment = assignment

        # The source campus is deliberately excluded from the
        # destination choices. The service also enforces this rule.
        self.fields["new_campus"].queryset = (
            Campus.objects.active()
            .exclude(pk=assignment.campus_id)
            .select_related("university")
            .order_by(
                "university__name",
                "name",
                "code",
            )
        )

        self.fields["start_date"].label = "Transfer effective date"

        self.fields["start_date"].help_text = (
            "This date closes the original placement and "
            "starts the destination placement. It must be "
            "after the original placement start date."
        )

        self.fields["reason"].label = "Transfer reason"

        self.fields["reason"].help_text = (
            "Optional explanation for the new campus placement."
        )

        if not self.is_bound:
            self.initial["expected_updated_at"] = (
                assignment.updated_at.isoformat()
            )

            self.initial["destination_timezone_snapshot"] = (
                self._build_timezone_snapshot()
            )

    def _build_timezone_snapshot(self) -> str:
        """
        Capture the available destination timezones at form opening.

        A signed snapshot prevents silent reinterpretation of an
        arrival if campus timezone configuration changes while the
        administrator is completing the form.
        """
        campus_timezones = {
            str(pk): timezone_name
            for pk, timezone_name in (
                self.fields["new_campus"]
                .queryset
                .values_list("pk", "timezone")
            )
        }

        return signing.dumps(
            {
                "assignment_id": self.assignment.pk,
                "campus_timezones": campus_timezones,
            },
            salt=self.TIMEZONE_SNAPSHOT_SALT,
            compress=True,
        )

    def clean_start_date(self) -> date:
        """Provide an early field-level effective-date error."""
        start_date = self.cleaned_data["start_date"]

        if start_date <= self.assignment.start_date:
            raise forms.ValidationError(
                "The transfer date must be after the "
                "current placement start date."
            )

        return start_date

    def clean(self):
        cleaned_data = super().clean()

        if (
            self.assignment.status
            != StudentAssignCampus.AssignmentStatus.ACTIVE
        ):
            self.add_error(
                None,
                "Only active campus placements can be transferred. "
                "Review the student's current placement.",
            )

        if not self.assignment.academic_year.is_active:
            self.add_error(
                None,
                "A new campus placement cannot be created "
                "in an inactive academic year.",
            )

        campus = cleaned_data.get("new_campus")
        arrival = cleaned_data.get("campus_arrival_date")

        snapshot_token = cleaned_data.get(
            "destination_timezone_snapshot",
        )

        if campus is None or snapshot_token is None:
            return cleaned_data

        try:
            snapshot = signing.loads(
                snapshot_token,
                salt=self.TIMEZONE_SNAPSHOT_SALT,
            )

        except signing.BadSignature:
            self.add_error(
                "destination_timezone_snapshot",
                "The destination confirmation is invalid. "
                "Reload the transfer form.",
            )

            return cleaned_data

        if snapshot["assignment_id"] != self.assignment.pk:
            self.add_error(
                "destination_timezone_snapshot",
                "The destination confirmation belongs to "
                "another campus placement.",
            )

            return cleaned_data

        expected_timezone = (
            snapshot["campus_timezones"].get(str(campus.pk))
        )

        if expected_timezone != campus.timezone:
            self.add_error(
                "new_campus",
                "The destination campus configuration has changed. "
                "Reload the transfer form before continuing.",
            )

            return cleaned_data

        # This value is passed to the service for a second
        # verification after acquiring the destination campus lock.
        cleaned_data["expected_destination_timezone"] = (
            expected_timezone
        )

        if arrival is not None:
            try:
                cleaned_data["campus_arrival_date"] = (
                    localize_campus_arrival(
                        arrival,
                        campus,
                    )
                )

            except forms.ValidationError as exc:
                self.add_error(
                    "campus_arrival_date",
                    exc,
                )

        return cleaned_data
    
    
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


class CampusPlacementEndForm(CampusEndDetailsForm):
    """
    Confirm the closure of an existing academic campus placement.

    The placement is fixed by the authorized view. The administrator
    supplies only the effective end date and optional replacement reason.
    """

    expected_updated_at = forms.DateTimeField(
        widget=forms.HiddenInput(),
        error_messages={
            "required": (
                "The placement confirmation is missing. "
                "Reload the form before continuing."
            ),
            "invalid": (
                "The placement confirmation is invalid. "
                "Reload the form before continuing."
            ),
        },
    )

    def __init__(
        self,
        *args,
        assignment: StudentAssignCampus,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        self.assignment = assignment

        self.fields["end_date"].label = "Placement end date"

        self.fields["end_date"].help_text = (
            "The effective end date must be after "
            "the original placement start date."
        )

        self.fields["reason"].label = (
            "Replacement placement reason"
        )

        self.fields["reason"].help_text = (
            "Leave blank to retain the existing placement reason. "
            "Providing a new reason replaces the existing one."
        )

        if not self.is_bound:
            self.initial["expected_updated_at"] = (
                assignment.updated_at.isoformat()
            )

    def clean_end_date(self) -> date:
        """Validate the effective placement period."""
        end_date = self.cleaned_data["end_date"]

        if end_date <= self.assignment.start_date:
            raise forms.ValidationError(
                "The placement end date must be after "
                "the original placement start date."
            )

        return end_date

    def clean(self):
        cleaned_data = super().clean()

        if (
            self.assignment.status
            != StudentAssignCampus.AssignmentStatus.ACTIVE
        ):
            self.add_error(
                None,
                "Only active campus placements can be ended. "
                "Review the current placement information.",
            )

        return cleaned_data
    

class EndCampusAssignmentForm(CampusEndDetailsForm):
    """Select an assignment for picker-based end workflows."""

    student_assignment = forms.ModelChoiceField(queryset=StudentAssignCampus.objects.active())


class RecordCampusArrivalForm(OperationForm):
    """Record or correct the actual arrival time of an assignment."""

    campus_arrival_date = CampusArrivalField(label="Actual campus arrival")


class CampusArrivalCorrectionForm(OperationForm):
    """
    Record an arrival using the placement's campus-local timezone.

    Hidden confirmation fields identify the placement version and
    timezone originally reviewed by the administrator.
    """

    campus_arrival_date = CampusLocalArrivalField(
        label="Actual campus arrival",
    )

    expected_updated_at = forms.DateTimeField(
        widget=forms.HiddenInput(),
        error_messages={
            "required": (
                "The placement confirmation is missing. "
                "Reload the form before continuing."
            ),
            "invalid": (
                "The placement confirmation is invalid. "
                "Reload the form before continuing."
            ),
        },
    )

    expected_campus_timezone = forms.CharField(
        max_length=64,
        widget=forms.HiddenInput(),
        error_messages={
            "required": (
                "The campus timezone confirmation is missing. "
                "Reload the form before continuing."
            ),
        },
    )

    def __init__(
        self,
        *args,
        assignment: StudentAssignCampus,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        self.assignment = assignment
        self.campus = assignment.campus

        self.fields["campus_arrival_date"].help_text = (
            f"Enter the actual local arrival time in "
            f"{self.campus.timezone}. "
            "Expected or estimated arrival times are not permitted."
        )

        if not self.is_bound:
            self.initial["expected_updated_at"] = (
                assignment.updated_at.isoformat()
            )

            self.initial["expected_campus_timezone"] = (
                self.campus.timezone
            )

            self.initial["campus_arrival_date"] = (
                self._get_local_arrival()
            )

    def _get_local_arrival(self) -> str:
        """
        Render a stored arrival as a campus-local wall-clock value.

        A timezone-aware database timestamp must not be rendered
        directly into a datetime-local input.
        """
        arrival = self.assignment.campus_arrival_date

        if arrival is None:
            return ""

        if timezone.is_naive(arrival):
            return ""

        try:
            campus_timezone = ZoneInfo(
                self.campus.timezone,
            )

        except (ZoneInfoNotFoundError, ValueError, TypeError):
            # The detail page can display the stored timestamp,
            # but correction requires a valid campus timezone.
            return ""

        local_arrival = timezone.localtime(
            arrival,
            campus_timezone,
        )

        return local_arrival.strftime(
            "%Y-%m-%dT%H:%M:%S",
        )

    def clean(self):
        cleaned_data = super().clean()

        expected_timezone = cleaned_data.get(
            "expected_campus_timezone",
        )

        arrival = cleaned_data.get(
            "campus_arrival_date",
        )

        if expected_timezone is None:
            return cleaned_data

        if expected_timezone != self.campus.timezone:
            self.add_error(
                None,
                "The campus timezone has changed. Reload the "
                "form and review the local arrival time.",
            )

            return cleaned_data

        if arrival is not None:
            try:
                cleaned_data["campus_arrival_date"] = (
                    localize_campus_arrival(
                        arrival,
                        self.campus,
                    )
                )

            except forms.ValidationError as exc:
                self.add_error(
                    "campus_arrival_date",
                    exc,
                )

        return cleaned_data
    

class CampusPlacementDirectoryFilterForm(OperationForm):
    """
    Validate search and filtering of academic campus placements.

    Historical references remain selectable. Student filter choices
    are restricted to campuses and academic years represented in
    their own placement records.
    """

    q = forms.CharField(
        label="Search",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "type": "search",
                "placeholder": "Search by student name, ID or campus",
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

    campus = CampusPlacementChoiceField(
        label="Campus",
        queryset=Campus.objects.none(),
        required=False,
        empty_label="All campuses",
    )

    status = forms.ChoiceField(
        label="Placement status",
        required=False,
        choices=[
            ("", "All statuses"),
            *StudentAssignCampus.AssignmentStatus.choices,
        ],
    )

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)

        if AcademicPolicy.is_global_admin(actor):
            # Unlike creation forms, directory filters must include
            # inactive references associated with historical records.
            academic_years = AcademicYear.objects.all()
            campuses = Campus.objects.all()

        elif AcademicPolicy.is_student_account(actor):
            own_placements = (
                StudentAssignCampus.objects.filter(
                    student__user_id=actor.pk,
                )
            )

            academic_years = AcademicYear.objects.filter(
                pk__in=own_placements.values("academic_year_id"),
            )

            campuses = Campus.objects.filter(
                pk__in=own_placements.values("campus_id"),
            )

            self.fields["q"].widget.attrs["placeholder"] = (
                "Search by campus name or code"
            )

        else:
            academic_years = AcademicYear.objects.none()
            campuses = Campus.objects.none()

        self.fields["academic_year"].queryset = (
            academic_years.order_by("-start_date", "-pk")
        )

        self.fields["campus"].queryset = (
            campuses.select_related("university")
            .order_by(
                "university__name",
                "name",
                "code",
                "pk",
            )
        )
