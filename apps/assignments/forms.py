from django import forms

from apps.assignments.presentation import (
    BedChoiceField, BuildingChoiceField, StudentChoiceField, StudentMultipleChoiceField, student_label,
)
from django.forms import BaseFormSet, formset_factory
from django.core import signing

# MODELS
from apps.accommodations.models import Bed, Building, Campus
from apps.accommodations.location_forms import (
    ScopedCampusChoiceField, bind_campus_building, campus_choices_for, validate_campus_building,
)
from apps.assignments.models import AllocationRequest
from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.models.student_models import Student
from apps.profiles.models import AcademicYear


class AllocationScheduleForm(StyledFormMixin, forms.Form):
    """Collect the building and reservation schedule shared by an allocation."""

    building_id = BuildingChoiceField(queryset=Building.objects.none(), label="Building", empty_label="Select a building")
    expected_check_in = forms.DateField(
        input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}),
    )
    check_in_deadline = forms.DateField(
        input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}),
        help_text="The deadline runs through the end of the campus-local day, plus any grace days.",
    )
    expected_check_out = forms.DateField(
        input_formats=["%Y-%m-%d"],
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    grace_period_days = forms.IntegerField(
        min_value=0, required=False,
        help_text="Leave blank to use the campus default. Enter 0 to allow no extra days.",
    )
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, buildings, students=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building_id"].queryset = buildings
        for key in ("student_id", "students"):
            if key in self.fields and students is not None:
                self.fields[key].queryset = students

class AutomaticAllocationForm(AllocationScheduleForm):
    """Collect the student for an individual automatic allocation."""

    student_id = StudentChoiceField(queryset=Student.objects.none(), label="Student", empty_label="Select a student")


class GroupAllocationOptionsForm(AllocationScheduleForm):
    """Record the group's consent to partial allocation."""

    allow_partial = forms.BooleanField(
        label="The group has agreed to partial allocation",
        required=False,
    )


class AllocationStudentsForm(GroupAllocationOptionsForm):
    """Collect one or more students for a recommendation."""

    students = StudentMultipleChoiceField(
        queryset=Student.objects.none(),
    )


class AdministrativeAllocationForm(AllocationStudentsForm):
    """Collect the schedule, roster and method for an administrative operation."""

    campus = ScopedCampusChoiceField(queryset=Campus.objects.none(), empty_label="Select a campus")

    students = StudentMultipleChoiceField(
        queryset=Student.objects.none(),
        widget=forms.MultipleHiddenInput,
    )
    method = forms.ChoiceField(choices=AllocationRequest.AllocationStrategy.choices)
    floor_preference = forms.ChoiceField(required=False, choices=[
        ("", "Any floor"), ("lower", "Lower floors"), ("higher", "Higher floors"),
        ("number", "Specific floor"),
    ])
    preferred_floor = forms.IntegerField(required=False, min_value=0, max_value=32767)
    preferred_capacity = forms.IntegerField(required=False, min_value=1, max_value=32767)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["campus"].queryset = campus_choices_for(
            self.fields["building_id"].queryset, include=self.initial.get("campus") if not self.is_bound else None,
        )
        bind_campus_building(self, "building_id")
        self.fields["expected_check_in"].label = "Expected arrival"
        self.fields["check_in_deadline"].label = "Check in by"
        self.fields["expected_check_out"].label = "Expected departure"
        self.fields["grace_period_days"].label = "Grace days"

    def clean_students(self):
        students = self.cleaned_data["students"]
        if len(students) > 50:
            raise forms.ValidationError("Select up to 50 students.")
        return students

    def clean(self):
        data = super().clean()
        validate_campus_building(self, data, "building_id")
        students = data.get("students")
        if students is not None and len(students) == 1 and data.get("allow_partial"):
            self.add_error("allow_partial", "Partial allocation is available only for groups.")
        if (
            data.get("method") == AllocationRequest.AllocationStrategy.RECOMMENDED
            and data.get("floor_preference") == "number" and data.get("preferred_floor") is None
        ):
            self.add_error("preferred_floor", "Enter the preferred floor number.")
        return data


class AllocationBedMappingForm(StyledFormMixin, forms.Form):
    """Bind an exact room mapping to the reviewed roster."""

    def __init__(self, *args, students, beds, allow_partial, compatible_students, **kwargs):
        super().__init__(*args, **kwargs)
        self.allow_partial = allow_partial
        empty_label = "Leave unassigned" if allow_partial else "Select a bed"
        empty_choices = [("", empty_label)]
        choices = [*empty_choices, *((pk, f"Bed {position}") for pk, position in beds.values_list("pk", "position"))]
        for student in students:
            compatible = student.pk in compatible_students
            field = self.fields[f"bed_{student.pk}"] = BedChoiceField(
                label=student_label(student), queryset=beds if compatible else beds.none(), required=not allow_partial,
                empty_label=empty_label,
                widget=forms.Select(attrs={"class": "form-select"}),
            )
            field.choices = choices if compatible else empty_choices
            field.student = student

    def clean(self):
        data = super().clean()
        beds = [bed.pk for bed in data.values() if bed is not None]
        if len(beds) != len(set(beds)):
            raise forms.ValidationError("Select a distinct bed for each student.")
        if not beds and self.allow_partial and not self.errors:
            raise forms.ValidationError("Select at least one bed.")
        genders = {self.fields[name].student.gender_id for name, bed in data.items() if bed is not None}
        if len(genders) > 1:
            raise forms.ValidationError("Students sharing this room must have compatible genders.")
        return data

    def selection(self, students):
        return {
            student.pk: bed.pk for student in students
            if (bed := self.cleaned_data[f"bed_{student.pk}"]) is not None
        }


class AutomaticGroupAllocationForm(AllocationStudentsForm):
    """Require at least two students for automatic group allocation."""

    def clean_students(self):
        students = self.cleaned_data["students"]

        if len(students) < 2:
            raise forms.ValidationError("Select at least two students.")

        return students


class ManualAllocationRowForm(StyledFormMixin, forms.Form):
    """Record a group member and the bed staff propose for that member."""

    student = StudentChoiceField(queryset=Student.objects.none(), empty_label="Select a student")
    bed = BedChoiceField(queryset=Bed.objects.none(), required=False, empty_label="Leave unassigned")

    def __init__(self, *args, beds, students, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bed"].queryset = beds
        self.fields["student"].queryset = students


class BaseManualAllocationFormSet(BaseFormSet):
    """Validate student and bed selections across the submitted rows."""

    def clean(self):
        super().clean()

        if any(self.errors):
            return

        seen_students = set()
        seen_beds = set()

        for row in self.forms:
            if not row.cleaned_data or row.cleaned_data.get("DELETE"):
                continue

            student = row.cleaned_data["student"]
            bed = row.cleaned_data["bed"]

            if student.pk in seen_students:
                row.add_error("student", "This student is already listed.")
            seen_students.add(student.pk)

            if bed is not None:
                if bed.pk in seen_beds:
                    row.add_error("bed", "This bed has already been selected.")
                seen_beds.add(bed.pk)

        if not seen_beds:
            raise forms.ValidationError("Select at least one bed.")


ManualAllocationFormSet = formset_factory(
    ManualAllocationRowForm,
    formset=BaseManualAllocationFormSet,
    min_num=1,
    validate_min=True,
    max_num=50,
    validate_max=True,
    absolute_max=60,
    can_delete=True,
    extra=0,
)


class EarlyArrivalForm(OperationForm):
    """Record explicit approval when arrival precedes the planned date."""

    approve_early = forms.TypedChoiceField(
        choices=(("", "Select if approving early arrival"), ("true", "Approve early arrival"), ("false", "Normal check-in")),
        coerce=lambda value: value == "true",
        empty_value=False,
        required=False,
    )


class AssignmentCheckInForm(EarlyArrivalForm):
    arrival_confirmed = forms.BooleanField(
        label="The student has physically arrived at this bed",
        error_messages={"required": "Confirm the student’s physical arrival before checking in."},
    )


class ReservationCancellationForm(OperationForm):
    """Require the reason recorded by the reservation cancellation service."""

    reason = forms.CharField()


class AssignmentExtensionRequestForm(OperationForm):
    """Collect the later check-in deadline requested by the student."""

    requested_check_in_deadline = forms.DateField(
        input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}),
    )
    reason = forms.CharField(required=False)


class CheckoutRequestForm(OperationForm):
    """Collect the student's preferred checkout date."""

    requested_checkout_date = forms.DateField(
        input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}),
    )
    reason = forms.CharField(required=False)


class WorkflowDecisionForm(OperationForm):
    """Require an explicit approval or rejection from the reviewer."""

    approve = forms.TypedChoiceField(
        label="Decision",
        choices=(("", "Select a decision"), ("approve", "Approve"), ("reject", "Reject")),
        coerce=lambda value: value == "approve",
    )
    decision_note = forms.CharField(required=False)


class CheckoutDecisionForm(WorkflowDecisionForm):
    """Require verified physical departure before approving checkout."""

    departure_confirmed = forms.TypedChoiceField(
        choices=(("", "Select confirmation"), ("yes", "Departure confirmed"), ("no", "Not confirmed")),
        coerce=lambda value: value == "yes",
        empty_value=False,
        required=False,
    )

    def clean(self):
        cleaned_data = super().clean()

        if cleaned_data.get("approve") and not cleaned_data.get("departure_confirmed"):
            self.add_error(
                "departure_confirmed",
                "Confirm that the student has departed before approving checkout.",
            )

        return cleaned_data


class TransferDestinationField(forms.ModelChoiceField):
    def label_from_instance(self, bed):
        room = bed.room
        building = room.floor.building
        return f"{building.campus.name} · {building.name} ({building.code}) · Room {room.full_code} · Bed {bed.code}"


class TransferRequestForm(OperationForm):
    """Collect a destination bed, a reason, and the preferred move date."""

    destination_bed = TransferDestinationField(
        queryset=Bed.objects.none(),
        empty_label="Choose a compatible bed",
        error_messages={"invalid_choice": "Choose a destination bed that is still available and compatible."},
    )
    reason = forms.CharField()
    requested_move_date = forms.DateField(
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}),
        required=False,
    )

    authorize_placement = forms.BooleanField(
        label="Authorize the required institutional placement change at physical completion",
        required=False,
        help_text="For a move outside the authorized building, enter the institutional reason above.",
    )
    placement_academic_year = forms.ModelChoiceField(
        label="Destination campus academic year",
        queryset=AcademicYear.objects.filter(is_active=True).order_by("-start_date", "pk"),
        required=False,
        help_text="Optional classification when the move creates a new campus placement.",
    )

    def __init__(self, *args, destination_beds, require_move_date=False, can_authorize=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["destination_bed"].queryset = destination_beds
        self.fields["requested_move_date"].required = require_move_date
        if not can_authorize:
            del self.fields["authorize_placement"]
            del self.fields["placement_academic_year"]


class TransferDecisionForm(OperationForm):
    """Require an approved move date when the reviewer accepts the transfer."""

    approve = forms.TypedChoiceField(
        label="Decision",
        choices=(("", "Select a decision"), ("approve", "Approve"), ("reject", "Reject")),
        coerce=lambda value: value == "approve",
    )
    approved_move_date = forms.DateField(
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}),
        required=False,
    )

    def clean(self):
        cleaned_data = super().clean()

        if cleaned_data.get("approve") and not cleaned_data.get("approved_move_date"):
            self.add_error("approved_move_date", "Enter the approved move date.")

        return cleaned_data


class TransferCompletionForm(EarlyArrivalForm):
    """Record that the student has physically completed the move."""

    move_confirmed = forms.TypedChoiceField(
        label="Physical move",
        choices=(("", "Select confirmation"), ("yes", "The student has moved"),),
        coerce=lambda value: value == "yes",
    )


class TransferCancellationRequestForm(OperationForm):
    """Collect the student's reason for asking to cancel the transfer."""

    reason = forms.CharField()


class TransferCancellationForm(OperationForm):
    """Allow staff to add a reason when carrying out a cancellation."""

    reason = forms.CharField(required=False)


class AssignmentEligibilityDecisionForm(OperationForm):
    """Collect the manager's decision on a pending eligibility review."""

    approve = forms.TypedChoiceField(
        label="Eligibility decision",
        choices=(("", "Select a decision"), ("approve", "Approve"), ("reject", "Reject")),
        coerce=lambda value: value == "approve",
    )


class AssignmentTerminationForm(OperationForm):
    """Record why the stay is ending and confirm the student has departed."""

    reason = forms.CharField(label="Reason for termination", widget=forms.Textarea)
    departure_confirmed = forms.TypedChoiceField(
        label="Physical departure",
        choices=(("", "Select confirmation"), ("yes", "The student has physically departed"),),
        coerce=lambda value: value == "yes",
    )
    
class AllocationProposalApprovalForm(forms.Form):
    """Carry the exact bed selections shown on the approval page."""

    snapshot = forms.CharField(widget=forms.HiddenInput)
    snapshot_salt = "assignments.allocation-proposal-approval"

    def __init__(self, *args, allocation_request, **kwargs):
        super().__init__(*args, **kwargs)
        self.allocation_request = allocation_request

    @classmethod
    def make_snapshot(cls, allocation_request, members):
        """Sign the reviewed selections and bind them to this request."""
        return signing.dumps(
            {
                "request_id": str(allocation_request.pk),
                "selections": [
                    [str(member.student_id), str(member.assigned_bed_id)]
                    for member in members
                ],
            },
            salt=cls.snapshot_salt,
        )

    def clean_snapshot(self):
        try:
            payload = signing.loads(
                self.cleaned_data["snapshot"],
                salt=self.snapshot_salt,
            )
        except signing.BadSignature as exc:
            raise forms.ValidationError(
                "The approval form is invalid. Reload the proposal and review it again."
            ) from exc

        if payload["request_id"] != str(self.allocation_request.pk):
            raise forms.ValidationError(
                "This approval form belongs to another allocation request."
            )

        if not payload["selections"]:
            raise forms.ValidationError("There are no proposed beds to approve.")

        # The service compares the reviewed IDs with the saved IDs, so use
        # the actual model field types when reading the signed selections.
        return {
            Student._meta.pk.to_python(student_id): Bed._meta.pk.to_python(bed_id)
            for student_id, bed_id in payload["selections"]
        }


class ManualAllocationRevisionForm(StyledFormMixin, forms.Form):
    """Let staff replace bed choices for the request's unfinished members."""

    def __init__(self, *args, members, beds, **kwargs):
        super().__init__(*args, **kwargs)
        self.members = members

        # The server supplies the members. The submitted form only chooses
        # a bed for each of those members.
        for member in members:
            self.fields[f"bed_{member.pk}"] = BedChoiceField(
                label=student_label(member.student),
                empty_label="Leave unassigned",
                queryset=beds,
                initial=member.assigned_bed_id,
                required=False,
                widget=forms.Select(attrs={"class": "form-select"}),
            )

    def selected_beds_by_student(self):
        """Return the replacement mapping expected by AllocationService."""
        selections = {}

        for member in self.members:
            bed = self.cleaned_data[f"bed_{member.pk}"]
            if bed is not None:
                selections[member.student_id] = bed.pk

        return selections
    
class AllocationResolutionForm(StyledFormMixin, forms.Form):
    """Collect an optional reason for closing an unfinished allocation."""

    reason = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
