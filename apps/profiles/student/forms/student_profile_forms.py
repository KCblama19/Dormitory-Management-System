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
    """Only ordinary personal details can be edited by the student."""

    class Meta:
        model = Student
        fields = ("first_name", "middle_name", "last_name", "nationality", "bio")


class ChangeStudentEligibilityForm(OperationForm):
    eligibility_status = forms.ChoiceField(choices=Student.EligibilityStatus.choices)
