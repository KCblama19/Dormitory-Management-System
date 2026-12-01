"""Student profile creation and self-service edits."""

from django import forms

from apps.accounts.models import User
from apps.core.forms import OperationForm, StyledFormMixin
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

        fields = (
            "bio",
        )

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

        # Reject an explicitly submitted nationality field instead
        # of silently accepting an attempted institutional correction.
        if (
            "nationality" not in self.fields
            and self.add_prefix("nationality") in self.data
        ):
            raise forms.ValidationError(
                "Nationality can only be changed by a "
                "university administrator."
            )

        return cleaned_data


class AdminEditStudentProfileForm(EditStudentProfileForm):
    """Permit authorized administrators to correct nationality."""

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
    eligibility_status = forms.ChoiceField(choices=Student.EligibilityStatus.choices)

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

    admission_status = forms.ChoiceField(
        label="Admission status",
        required=False,
        choices=[
            ("", "All admission statuses"),
            *Student.AdmissionStatus.choices,
        ],
    )

    eligibility_status = forms.ChoiceField(
        label="Housing eligibility",
        required=False,
        choices=[
            ("", "All eligibility statuses"),
            *Student.EligibilityStatus.choices,
        ],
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