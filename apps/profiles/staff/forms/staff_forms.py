from django import forms
from apps.accommodations.location_forms import (
    ScopedCampusChoiceField, bind_campus_building, campus_choices_for, validate_campus_building,
)
from apps.profiles.provisioning.forms import (
    InstitutionalProvisioningForm,
    ProvisioningGenderChoiceField,
)

from apps.accounts.models import User
from apps.accommodations.models import Building, Campus
from apps.accommodations.presentation import building_label, hierarchy_choice_labels
from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.staff.models.staff_models import Staff


class StaffForm(StyledFormMixin, forms.ModelForm):
    """Keep the existing Staff form available to its current callers."""

    class Meta:
        model = Staff
        fields = ("staff_id", "user", "building", "role", "status")


class StaffAccountChoiceField(forms.ModelChoiceField):
    """Display the authoritative identifier of the selected account."""

    def label_from_instance(self, account: User) -> str:
        return account.primary_identifier

class CreateStaffForm(StyledFormMixin, forms.ModelForm):
    """Collect the identity, account, and building for a new profile."""

    user = StaffAccountChoiceField(
        queryset=User.objects.filter(
            account_type=User.AccountType.STAFF,
            staff_profile__isnull=True,
        ),
    )

    class Meta:
        model = Staff
        fields = (
            "user", "staff_id", "first_name", "middle_name", "last_name", "gender", "building", "role",
        )

    def __init__(self, *args, buildings=None, **kwargs):
        super().__init__(*args, **kwargs)
        if buildings is not None:
            self.fields["building"].queryset = buildings
        hierarchy_choice_labels(self.fields["building"])


class StaffDetailsForm(StyledFormMixin, forms.ModelForm):
    """Edit personal details independently of placement and account status."""

    class Meta:
        model = Staff
        fields = ("first_name", "middle_name", "last_name", "gender")
        field_classes = {"gender": ProvisioningGenderChoiceField}


class StaffRoleForm(OperationForm):
    """Choose a role for the profile identified by the URL."""

    role = forms.ChoiceField(choices=Staff.Role.choices)


class StaffBuildingForm(OperationForm):
    """Choose a destination building for the profile identified by the URL."""

    building = forms.ModelChoiceField(queryset=Building.objects.all())

    def __init__(self, *args, buildings, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building"].queryset = buildings
        hierarchy_choice_labels(self.fields["building"])


class AssignStaffToBuildingForm(OperationForm):
    """Select a staff member and building in picker-based workflows."""

    staff = forms.ModelChoiceField(queryset=Staff.objects.active())
    building = forms.ModelChoiceField(queryset=Building.objects.all())


class ChangeStaffRoleForm(OperationForm):
    """Select a staff member and role in picker-based workflows."""

    staff = forms.ModelChoiceField(queryset=Staff.objects.active())
    role = forms.ChoiceField(choices=Staff.Role.choices)


class StaffStatusForm(OperationForm):
    """Select a staff profile for a status operation."""

    staff = forms.ModelChoiceField(queryset=Staff.objects.all())
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))


class TransferStaffForm(OperationForm):
    """Select a staff member and destination in picker-based workflows."""

    staff = forms.ModelChoiceField(queryset=Staff.objects.active())
    new_building = forms.ModelChoiceField(queryset=Building.objects.all())
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))

class StaffDirectoryBuildingChoiceField(forms.ModelChoiceField):
    """Distinguish buildings that may have similar names across campuses."""

    def label_from_instance(self, building: Building) -> str:
        return building_label(building)


class StaffDirectoryFilterForm(StyledFormMixin, forms.Form):
    """Validate directory filters within the actor's authorized scope."""

    q = forms.CharField(
        label="Search",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "type": "search",
                "placeholder": "Search by name, staff ID, email or building",
                "autocomplete": "off",
            },
        ),
    )

    role = forms.ChoiceField(
        required=False,
        choices=[("", "All roles"), *Staff.Role.choices],
    )

    building = StaffDirectoryBuildingChoiceField(
        queryset=Building.objects.none(),
        required=False,
        empty_label="All buildings",
    )

    status = forms.ChoiceField(
        label="Profile status",
        required=False,
        choices=[("", "All profile statuses"), *Staff.Status.choices],
    )

    account_status = forms.ChoiceField(
        label="Account status",
        required=False,
        choices=[
            ("", "All account statuses"),
            *User.AccountStatus.choices,
        ],
    )

    claim_status = forms.ChoiceField(
        label="Account claim status",
        required=False,
        choices=[
            ("", "All claim statuses"),
            ("claimed", "Claimed"),
            ("unclaimed", "Unclaimed"),
        ],
    )

    def __init__(self, *args, buildings, **kwargs):
        super().__init__(*args, **kwargs)

        # A submitted building ID must belong to this queryset.
        # Managers cannot select buildings outside their authority.
        self.fields["building"].queryset = buildings
        hierarchy_choice_labels(self.fields["building"])
        
class StaffResponsibilityConfirmationForm(OperationForm):
    """Capture the responsibility state displayed before confirmation."""

    expected_role = forms.ChoiceField(
        choices=Staff.Role.choices,
        widget=forms.HiddenInput,
    )

    expected_building_id = forms.IntegerField(
        min_value=1,
        widget=forms.HiddenInput,
    )


class ConfirmedStaffRoleForm(StaffResponsibilityConfirmationForm):
    """Validate a confirmed change of operational role."""

    role = forms.ChoiceField(
        label="New operational role",
        choices=Staff.Role.choices,
    )


class ConfirmedStaffTransferForm(StaffResponsibilityConfirmationForm):
    """Validate a confirmed transfer to an available building."""

    campus = ScopedCampusChoiceField(queryset=Campus.objects.none(), empty_label="Select a campus")

    building = StaffDirectoryBuildingChoiceField(
        label="Destination building",
        queryset=Building.objects.none(),
        empty_label="Select a destination building",
    )

    def __init__(self, *args, buildings, current_campus_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building"].queryset = buildings
        hierarchy_choice_labels(self.fields["building"])
        self.fields["campus"].queryset = campus_choices_for(buildings, include=current_campus_id)
        self.initial.setdefault("campus", current_campus_id)
        bind_campus_building(self)

    def clean(self):
        data = super().clean()
        validate_campus_building(self, data)
        return data
        
class StaffLifecycleConfirmationForm(
    StaffResponsibilityConfirmationForm
):
    """Validate the complete staff state displayed before confirmation."""

    expected_profile_status = forms.ChoiceField(
        choices=Staff.Status.choices,
        widget=forms.HiddenInput,
    )

    expected_account_status = forms.ChoiceField(
        choices=User.AccountStatus.choices,
        widget=forms.HiddenInput,
    )

    expected_is_active = forms.TypedChoiceField(
        choices=[
            ("1", "Enabled"),
            ("0", "Disabled"),
        ],
        coerce=lambda value: value == "1",
        widget=forms.HiddenInput,
    )
    
class DeleteStaffIdentityForm(OperationForm):
    """Require explicit confirmation of the institutional staff ID."""

    confirmation_staff_id = forms.CharField(
        label="Confirm staff ID",
        max_length=10,
        strip=True,
        help_text=(
            "Enter the staff ID exactly as displayed "
            "to confirm permanent deletion."
        ),
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "placeholder": "Enter staff ID",
                "spellcheck": "false",
            },
        ),
    )  
  
class StaffProvisioningForm(InstitutionalProvisioningForm):
    """Collect the information needed to provision a complete staff identity."""

    staff_id = forms.CharField(
        label="Staff ID",
        max_length=10,
        help_text="Enter the exact institutional staff identifier.",
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "spellcheck": "false",
            },
        ),
    )

    campus = ScopedCampusChoiceField(queryset=Campus.objects.none(), empty_label="Select a campus")

    building = StaffDirectoryBuildingChoiceField(
        label="Assigned building",
        queryset=Building.objects.none(),
        empty_label="Select a building",
        help_text="Only authorized, active buildings are available.",
    )

    role = forms.ChoiceField(
        label="Operational role",
        choices=Staff.Role.choices,
        initial=Staff.Role.BUILDING_STAFF,
    )

    field_order = (
        "staff_id",
        "date_of_birth",
        "first_name",
        "last_name",
        "middle_name",
        "gender",
        "email",
        "campus",
        "building",
        "role",
    )

    def __init__(
        self,
        *args,
        buildings,
        allow_manager_role: bool = False,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        # The view supplies the actor's authorized building scope.
        # Inactive buildings must not receive new staff placements.
        self.fields["building"].queryset = buildings.filter(
            is_active=True,
        )
        hierarchy_choice_labels(self.fields["building"])

        self.fields["campus"].queryset = campus_choices_for(self.fields["building"].queryset)
        bind_campus_building(self)

        if not allow_manager_role:
            self.fields["role"].choices = [
                (
                    Staff.Role.BUILDING_STAFF,
                    Staff.Role.BUILDING_STAFF.label,
                ),
            ]

            self.fields["role"].help_text = (
                "Only global administrators can appoint building managers."
            )

    def clean(self):
        data = super().clean()
        validate_campus_building(self, data)
        return data
