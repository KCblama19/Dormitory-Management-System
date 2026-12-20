"""Student profile creation and self-service edits."""

from django import forms
from apps.accommodations.location_forms import bind_campus_building, validate_campus_building

from apps.accommodations.models import Building, Campus
from apps.accommodations.presentation import hierarchy_choice_labels
from apps.profiles.provisioning.forms import InstitutionalProvisioningForm
from apps.accounts.models import User
from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.student.forms.campus_assignment_forms import CampusPlacementChoiceField
from apps.profiles.student.models.student_models import Student


class CreateStudentProfileForm(StyledFormMixin, forms.ModelForm):
    """Select an existing student account, then supply the profile's own ID."""

    user = forms.ModelChoiceField(queryset=User.objects.none())

    class Meta:
        model = Student
        fields = (
            "user", "student_id", "first_name", "middle_name", "last_name",
            "gender", "nationality", "admission_status", "eligibility_status", "bio",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = User.objects.filter(
            account_type=User.AccountType.STUDENT, student__isnull=True,
        )

class EditStudentProfileForm(StyledFormMixin, forms.ModelForm):
    """Allow students to edit ordinary personal profile information."""

    class Meta:
        model = Student

        fields = ("bio",)

        widgets = {
            "bio": forms.Textarea(
                attrs={
                    "rows": 4,
                    "maxlength": 300,
                    "placeholder": "Write a short introduction.",
                },
            ),
        }

    def clean(self):
        cleaned_data = super().clean()

        errors = []

        # Reject manually submitted nationality values when the
        # current form does not permit nationality corrections.
        if (
            "nationality" not in self.fields
            and self.add_prefix("nationality") in self.data
        ):
            errors.append(
                forms.ValidationError(
                    "Nationality can only be changed by a "
                    "university administrator.",
                    code="protected_nationality",
                )
            )

        # Institutional names are protected even when a student
        # manually includes these fields in a POST request.
        protected_name_fields = (
            "first_name",
            "middle_name",
            "last_name",
        )

        if any(
            field_name not in self.fields
            and self.add_prefix(field_name) in self.data
            for field_name in protected_name_fields
        ):
            errors.append(
                forms.ValidationError(
                    "Institutional names can only be changed by "
                    "a university administrator.",
                    code="protected_student_name",
                )
            )

        if errors:
            raise forms.ValidationError(errors)

        return cleaned_data
    
class AdminEditStudentProfileForm(EditStudentProfileForm):
    """Allow administrators to correct institutional names and nationality."""

    class Meta(EditStudentProfileForm.Meta):
        fields = (
            "first_name",
            "middle_name",
            "last_name",
            "nationality",
            "bio",
        )

        help_texts = {
            "nationality": (
                "Use the student's verified institutional records. "
                "Changing between domestic and international "
                "nationality classifications may require an "
                "accommodation assignment review."
            ),
        }
        
class ChangeStudentEligibilityForm(OperationForm):
    """Validate an administrative housing eligibility decision."""

    eligibility_status = forms.ChoiceField(
        label="New housing eligibility",
        choices=Student.EligibilityStatus.choices,
        help_text=(
            "Select the student's administrative accommodation "
            "eligibility status."
        ),
    )

    expected_eligibility_status = forms.ChoiceField(
        choices=Student.EligibilityStatus.choices,
        widget=forms.HiddenInput(),
    )
   
class ChangeStudentAccountStatusForm(OperationForm):
    """Validate the account state observed during confirmation."""

    expected_account_status = forms.ChoiceField(
        choices=User.AccountStatus.choices,
        widget=forms.HiddenInput(),
    )
     
class StudentDirectoryFilterForm(StyledFormMixin, forms.Form):
    """Validate administrative student directory filters."""

    q = forms.CharField(
        label="Search",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "type": "search",
                "placeholder": "Search by name, student ID or email",
                "autocomplete": "off",
            },
        ),
    )

    placement = forms.ChoiceField(required=False, choices=[
        ("", "All building placements"), ("missing", "Awaiting building placement"), ("placed", "Building authorized"),
    ])

    admission_status = forms.ChoiceField(
        label="Admission status",
        required=False,
        choices=[
            ("", "Any admission"),
            *Student.AdmissionStatus.choices,
        ],
    )

    eligibility_status = forms.ChoiceField(
        label="Housing eligibility",
        required=False,
        choices=[
            ("", "Any eligibility"),
            *Student.EligibilityStatus.choices,
        ],
    )

    account_status = forms.ChoiceField(
        label="Account status",
        required=False,
        choices=[
            ("", "Any account"),
            *User.AccountStatus.choices,
        ],
    )

    claim_status = forms.ChoiceField(
        label="Account claim status",
        required=False,
        choices=[
            ("", "Any claim status"),
            ("claimed", "Claimed"),
            ("unclaimed", "Unclaimed"),
        ],
    )
    
class DeleteStudentIdentityForm(OperationForm):
    """Require explicit confirmation of permanent identity removal."""

    confirmation_student_id = forms.CharField(
        label="Confirm student ID",
        max_length=10,
        strip=True,
        help_text="Enter the student's institutional ID to confirm deletion.",
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "placeholder": "Enter student ID",
            },
        ),
    )  
    
INITIAL_BUILDING_DESIGNATION_REASON = "Initial building designation"


class StudentProvisioningForm(InstitutionalProvisioningForm):
    """Collect everything required to provision a new student identity."""

    student_id = forms.CharField(
        label="Student ID",
        max_length=10,
        help_text="Enter the exact institutional ID, including leading zeros.",
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "spellcheck": "false",
            },
        ),
    )

    nationality = Student._meta.get_field(
        "nationality",
    ).formfield()

    admission_status = forms.ChoiceField(
        label="Admission status",
        choices=Student.AdmissionStatus.choices,
        initial=Student.AdmissionStatus.ACCEPTED,
    )

    eligibility_status = forms.ChoiceField(
        label="Housing eligibility",
        choices=Student.EligibilityStatus.choices,
        initial=Student.EligibilityStatus.ELIGIBLE,
    )

    campus = CampusPlacementChoiceField(
        queryset=Campus.objects.active().filter(university__is_active=True)
        .select_related("university").order_by("university__name", "name", "code"),
        required=False,
        empty_label="No campus placement",
    )
    building = forms.ModelChoiceField(
        queryset=Building.objects.active().filter(campus__is_active=True, campus__university__is_active=True)
        .select_related("campus").order_by("campus__name", "name", "pk"),
        required=False,
        label="Designated building",
        empty_label="No designated building",
    )
    placement_start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    placement_reason = forms.CharField(
        required=False,
        max_length=255,
        initial=INITIAL_BUILDING_DESIGNATION_REASON,
        help_text="Record the reason for the initial building designation.",
    )

    bio = forms.CharField(
        label="Student biography",
        required=False,
        max_length=300,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Optional student introduction.",
            },
        ),
    )

    field_order = (
        "student_id",
        "date_of_birth",
        "first_name",
        "last_name",
        "middle_name",
        "gender",
        "nationality",
        "email",
        "admission_status",
        "eligibility_status",
        "campus",
        "building",
        "placement_start_date",
        "placement_reason",
        "bio",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hierarchy_choice_labels(self.fields["building"])
        bind_campus_building(self)

    def clean(self):
        data = super().clean()
        campus = data.get("campus")
        building = data.get("building")
        start = data.get("placement_start_date")
        reason = data.get("placement_reason")
        if not building and reason == INITIAL_BUILDING_DESIGNATION_REASON:
            reason = data["placement_reason"] = ""
        if campus and not start:
            self.add_error("placement_start_date", "Enter the placement start date.")
        if not campus and (building or start or reason):
            self.add_error("campus", "Select the campus for this placement.")
        validate_campus_building(self, data)
        if building and not reason:
            self.add_error("placement_reason", "Enter the reason for the building designation.")
        return data
