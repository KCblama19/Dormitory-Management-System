from django import forms

from apps.accounts.models import User
from apps.core.forms import OperationForm
from apps.profiles.student.forms.student_forms import StudentForm
from apps.profiles.student.models.student_models import Student


class StudentAccountChoiceField(forms.ModelChoiceField):
    """Show the institutional identifier for a provisioned student account."""

    def label_from_instance(self, account: User) -> str:
        return f"{account.student_id} ({account.username or account.pk})"


class CreateStudentProfileForm(StudentForm):
    """Create a profile linked to an existing student account."""

    user = StudentAccountChoiceField(
        label="Student account",
        queryset=User.objects.filter(
            account_type=User.AccountType.STUDENT,
            student_id__isnull=False,
            student__isnull=True,
        ).exclude(student_id=""),
    )

    class Meta(StudentForm.Meta):
        fields = ("user", *StudentForm.Meta.fields)

    def clean_user(self) -> User:
        account = self.cleaned_data["user"]
        student_id = (account.student_id or "").strip()
        max_length = Student._meta.get_field("student_id").max_length

        if not student_id or len(student_id) > max_length:
            raise forms.ValidationError(
                f"The account must have a student ID of 1 to {max_length} characters."
            )

        return account


class EditStudentProfileForm(StudentForm):
    """Collect personal details that can be edited on the profile page."""

    class Meta(StudentForm.Meta):
        fields = ("first_name", "middle_name", "last_name", "nationality", "bio")


class ChangeStudentEligibilityForm(OperationForm):
    """Choose the housing eligibility status for the student in the URL."""

    eligibility_status = forms.ChoiceField(choices=Student.EligibilityStatus.choices)
