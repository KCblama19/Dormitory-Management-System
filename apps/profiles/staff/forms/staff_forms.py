from django import forms

from apps.accounts.models import User
from apps.accommodations.models import Building
from apps.core.forms import OperationForm, StyledFormMixin
from apps.profiles.staff.models.staff_models import Staff


class StaffForm(StyledFormMixin, forms.ModelForm):
    """Keep the existing Staff form available to its current callers."""

    class Meta:
        model = Staff
        fields = ("staff_id", "user", "building", "role", "status")


class StaffAccountChoiceField(forms.ModelChoiceField):
    """Display an identifier for the selected staff account."""

    def label_from_instance(self, account: User) -> str:
        return str(account.staff_id or account.email or account.username or account.pk)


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


class StaffDetailsForm(StyledFormMixin, forms.ModelForm):
    """Edit personal details independently of placement and account status."""

    class Meta:
        model = Staff
        fields = ("first_name", "middle_name", "last_name", "gender")


class StaffRoleForm(OperationForm):
    """Choose a role for the profile identified by the URL."""

    role = forms.ChoiceField(choices=Staff.Role.choices)


class StaffBuildingForm(OperationForm):
    """Choose a destination building for the profile identified by the URL."""

    building = forms.ModelChoiceField(queryset=Building.objects.all())

    def __init__(self, *args, buildings, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["building"].queryset = buildings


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
