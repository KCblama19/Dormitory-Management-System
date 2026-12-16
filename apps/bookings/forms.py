from django import forms
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone

# MODELS
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.models.academic_year import AcademicYear
from apps.accommodations.models import Bed, Room
from apps.bookings.models.booking_models import (
    BookingPeriod,
    RoommateGroup,
)

# FORMS
from apps.core.forms import OperationForm



class BedChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, bed):
        return f"Bed {bed.position}"


class SoloBookingForm(OperationForm):
    """Collect the room, booking period, and planned arrival date."""

    room_id = forms.ModelChoiceField(
        label="Room",
        queryset=Room.objects.none(),
    )
    period_id = forms.ModelChoiceField(
        label="Booking period",
        queryset=BookingPeriod.objects.none(),
    )
    planned_check_in = forms.DateField(
        label="Planned check-in",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, rooms, periods, beds, roster, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["room_id"].queryset = rooms
        self.fields["period_id"].queryset = periods
        self.bed_fields = {}
        for student in roster:
            name = f"bed_{student.pk}"
            label = f"Bed for {student.full_name}" if len(roster) > 1 else "Your bed"
            self.fields[name] = BedChoiceField(
                queryset=beds, label=label, empty_label="Choose a bed",
                widget=forms.Select(attrs={"class": "form-select", "data-native-select": ""}),
            )
            self.bed_fields[student.pk] = name

    @property
    def bed_choices(self):
        return [self[name] for name in self.bed_fields.values()]

    def clean(self):
        cleaned_data = super().clean()
        room = cleaned_data.get("room_id")
        period = cleaned_data.get("period_id")

        if (
            room is not None
            and period is not None
            and room.floor.building_id != period.building_id
        ):
            self.add_error(
                "period_id",
                "Select a booking period for the room's building.",
            )

        selections = {
            student_id: cleaned_data[name].pk
            for student_id, name in self.bed_fields.items() if name in cleaned_data
        }
        if len(set(selections.values())) != len(selections):
            raise forms.ValidationError("Choose a distinct bed for each roommate.")
        cleaned_data["beds_by_student"] = selections
        return cleaned_data


class BookingApprovalForm(OperationForm):
    """Collect the reservation schedule during booking approval."""

    review_token = forms.CharField(widget=forms.HiddenInput)
    schedule_review = forms.CharField(required=False, widget=forms.HiddenInput)

    check_in_deadline = forms.DateField(
        label="Check-in deadline",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    expected_check_out = forms.DateField(
        label="Expected checkout",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    grace_period_days = forms.IntegerField(
        label="Grace period in days",
        min_value=0,
        required=False,
        help_text="Leave blank to use the campus default. Enter 0 to allow no extra days.",
    )
    decision_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

class BookingReasonForm(OperationForm):
    """Collect an optional reason for rejection or withdrawal."""

    reason = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class ManualBookingProposalForm(OperationForm):
    """Collect the held bed selected by staff for a Manual allocation."""

    selected_bed_id = forms.ModelChoiceField(
        label="Held bed",
        queryset=Bed.objects.none(),
    )

    def __init__(self, *args, held_beds, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["selected_bed_id"].queryset = held_beds


class BookingAllocationConfirmationForm(OperationForm):
    """Carry the exact bed shown during allocation review."""

    expected_bed_id = forms.ModelChoiceField(
        queryset=Bed.objects.none(),
        widget=forms.HiddenInput(),
    )

    def __init__(self, *args, reviewable_beds, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["expected_bed_id"].queryset = reviewable_beds
        
class BookingPeriodForm(OperationForm):
    """Collect booking window dates in the building's campus timezone."""

    academic_year = forms.ModelChoiceField(
        label="Academic year", queryset=AcademicYear.objects.order_by("-start_date"),
    )
    name = forms.CharField(
        label="Period name",
        max_length=BookingPeriod._meta.get_field("name").max_length,
    )
    opens_at = forms.DateTimeField(
        label="Opens at",
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "step": 1},
        ),
    )
    closes_at = forms.DateTimeField(
        label="Closes at",
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "step": 1},
        ),
    )

    def __init__(self, *args, campus_zone, classification_required=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.campus_zone = campus_zone
        self.fields["academic_year"].required = classification_required

    def full_clean(self):
        # DateTimeField interprets a datetime-local value during field cleaning.
        with timezone.override(self.campus_zone):
            super().full_clean()

class GroupBookingAllocationConfirmationForm(OperationForm):
    """Carry the complete proposal displayed to the reviewer."""

    reviewed_proposal = forms.CharField(widget=forms.HiddenInput())
    signing_salt = "bookings.group-allocation-confirmation"

    def __init__(self, *args, booking_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.booking_id = str(booking_id)

    @classmethod
    def sign_proposal(cls, *, booking_id, members):
        return signing.dumps(
            {
                "booking_id": str(booking_id),
                "beds": {
                    str(member.student_id): str(member.assigned_bed_id)
                    for member in members
                },
            },
            salt=cls.signing_salt,
        )

    def clean_reviewed_proposal(self):
        invalid_message = "Reload the booking and review the proposal again."

        try:
            payload = signing.loads(
                self.cleaned_data["reviewed_proposal"],
                salt=self.signing_salt,
            )
        except signing.BadSignature as exc:
            raise forms.ValidationError(invalid_message) from exc

        if not isinstance(payload, dict) or payload.get("booking_id") != self.booking_id:
            raise forms.ValidationError(invalid_message)

        beds = payload.get("beds")
        if not isinstance(beds, dict) or not beds:
            raise forms.ValidationError(invalid_message)

        try:
            return {
                Student._meta.pk.to_python(student_id): Bed._meta.pk.to_python(bed_id)
                for student_id, bed_id in beds.items()
            }
        except (DjangoValidationError, TypeError, ValueError) as exc:
            raise forms.ValidationError(invalid_message) from exc
        
class GroupBookingForm(SoloBookingForm):
    """Apply for a room with a roommate group the student organizes."""

    group_id = forms.ModelChoiceField(
        label="Roommate group",
        queryset=RoommateGroup.objects.none(),
    )
    reviewed_roster = forms.CharField(widget=forms.HiddenInput())
    roster_signing_salt = "bookings.group-roster-review"
    field_order = ["group_id", "room_id", "period_id", "planned_check_in", "reviewed_roster"]

    def __init__(self, *args, groups, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group_id"].queryset = groups

    @classmethod
    def sign_roster(cls, group, roster):
        return signing.dumps(
            {"group": group.pk, "students": sorted(student.pk for student in roster)},
            salt=cls.roster_signing_salt,
        )

    def clean(self):
        data = super().clean()
        group = data.get("group_id")
        signed = data.get("reviewed_roster")
        if group is None or not signed:
            return data

        try:
            roster = signing.loads(signed, salt=self.roster_signing_salt)
        except signing.BadSignature as exc:
            raise forms.ValidationError("Review the roommate roster and try again.") from exc

        if roster["group"] != group.pk:
            raise forms.ValidationError("Review the roommate roster and try again.")
        if roster["students"] != sorted(self.bed_fields):
            raise forms.ValidationError("The roommate roster changed. Review the current roster again.")
        data["expected_student_ids"] = roster["students"]
        return data


class BookingInvitationResponseForm(OperationForm):
    """Collect an explicit acceptance or decline."""

    response = forms.ChoiceField(
        choices=(("accept", "Accept"), ("decline", "Decline")),
    )
    
class RoommateGroupForm(OperationForm):
    """Collect a group name and the student numbers of the other roommates."""

    name = forms.CharField(
        label="Group name",
        max_length=RoommateGroup._meta.get_field("name").max_length,
    )
    roommate_numbers = forms.CharField(
        label="Roommate student numbers",
        help_text="Enter one student number per line or separate them with commas.",
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def clean_roommate_numbers(self):
        raw = self.cleaned_data["roommate_numbers"]
        numbers = {
            value.strip()
            for value in raw.replace(",", "\n").splitlines()
            if value.strip()
        }
        if not numbers:
            raise forms.ValidationError("Enter at least one roommate's student number.")
        max_length = Student._meta.get_field("student_id").max_length
        if any(len(number) > max_length for number in numbers):
            raise forms.ValidationError(
                f"Each student number must be {max_length} characters or fewer."
            )
        return numbers
