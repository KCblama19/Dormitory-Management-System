from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import include, path, resolve, reverse

from apps.accounts.models import User
from apps.core.policies import StudentPolicy
from apps.profiles.student.forms.student_profile_forms import (
    AdminEditStudentProfileForm,
    CreateStudentProfileForm,
    EditStudentProfileForm,
)
from apps.profiles.student.models.student_models import Student

urlpatterns = [path("profiles/", include("apps.profiles.urls"))]


@override_settings(ROOT_URLCONF=__name__, LOGIN_URL="/accounts/login/")
class StudentProfileViewTests(SimpleTestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()
        self.student = User(
            account_type=User.AccountType.STUDENT,
            accountStatus=User.AccountStatus.ACTIVE,
            is_active=True,
        )

    def test_anonymous_student_redirects_to_login(self) -> None:
        url = reverse("profiles:student-self")
        request = self.factory.get(url)
        request.user = AnonymousUser()

        response = resolve(url).func(request)

        self.assertRedirects(
            response,
            f"/accounts/login/?next={url}",
            fetch_redirect_response=False,
        )

    def test_student_cannot_browse_the_admin_list(self) -> None:
        url = reverse("profiles:student-list")
        request = self.factory.get(url)
        request.user = self.student

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request)

    def test_student_cannot_post_an_admission_decision(self) -> None:
        url = reverse("profiles:student-accept", args=[1])
        request = self.factory.post(url)
        request.user = self.student

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request, pk=1)

    def test_admin_cannot_change_admission_with_get(self) -> None:
        url = reverse("profiles:student-accept", args=[1])
        request = self.factory.get(url)
        request.user = User(
            account_type=User.AccountType.ADMIN,
            accountStatus=User.AccountStatus.ACTIVE,
            is_active=True,
        )

        response = resolve(url).func(request, pk=1)

        self.assertEqual(response.status_code, 405)

    def test_only_the_owner_can_read_or_edit_a_student_profile(self) -> None:
        own_profile = Student(user_id=self.student.pk)
        other_profile = Student(user_id=uuid4())

        self.assertTrue(StudentPolicy.can_view_student(self.student, own_profile))
        self.assertTrue(StudentPolicy.can_update_own_profile(self.student, own_profile))
        self.assertFalse(StudentPolicy.can_view_student(self.student, other_profile))
        self.assertFalse(StudentPolicy.can_update_own_profile(self.student, other_profile))

    def test_profile_creation_requires_account_and_student_id(self) -> None:
        """
        Verify that profile creation collects the authentication
        account and the institutional student identifier separately.
        """
        fields = CreateStudentProfileForm.base_fields

        # I require an existing account to link the student's
        # authentication identity to their institutional profile.
        self.assertIn("user", fields)
        self.assertTrue(fields["user"].required)

        # I collect the student ID here because institutional
        # identifiers belong to the profile, not the User model.
        self.assertIn("student_id", fields)
        self.assertTrue(fields["student_id"].required)

        self.assertIn("gender", fields)

    def test_profile_edit_exposes_only_editable_personal_fields(self):
        """Students cannot edit protected institutional information."""

        self.assertEqual(
            set(EditStudentProfileForm.base_fields),
            {
                "bio",
            },
        )

    def test_admin_profile_edit_adds_nationality_only(self):
        """Administrator editing must not expose lifecycle fields."""

        self.assertEqual(
            set(AdminEditStudentProfileForm.base_fields),
            {
                "first_name",
                "middle_name",
                "last_name",
                "nationality",
                "bio",
            },
        )
        
        