"""HTTP integration tests for individual student provisioning."""

from datetime import date, timedelta
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService
from apps.core.exceptions import ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.student.forms.student_profile_forms import (
    StudentProvisioningForm,
)
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService


class StudentProvisioningViewTests(TestCase):
    """Verify secure, authorized student onboarding through the workspace."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="student-provisioning@example.com",
            password="ProvisioningAdminPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.staff_account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff_account.is_claimed = True
        cls.staff_account.save(update_fields=["is_claimed"])

    def setUp(self):
        self.url = reverse("profiles:student-create")
        self.client.force_login(self.admin)

    def provisioning_data(self, **overrides):
        """Return valid input with a leading-zero institutional identifier."""

        return {
            "student_id": "0000000001",
            "first_name": "Daniel",
            "middle_name": "",
            "last_name": "Mensah",
            "gender": self.gender.pk,
            "nationality": "LR",
            "date_of_birth": "2003-04-08",
            "email": "",
            "admission_status": Student.AdmissionStatus.PENDING,
            "eligibility_status": Student.EligibilityStatus.PENDING,
            "bio": "",
            **overrides,
        }
        
    def test_admin_receives_complete_provisioning_form(self):

        before = User.objects.count()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/students/provision.html",
        )

        form = response.context["form"]

        self.assertIsInstance(
            form,
            StudentProvisioningForm,
        )

        self.assertEqual(
            set(form.fields),
            {
                "student_id",
                "first_name",
                "middle_name",
                "last_name",
                "gender",
                "nationality",
                "date_of_birth",
                "email",
                "admission_status",
                "eligibility_status",
                "bio",
            },
        )

        # Loading the form must not provision an account.
        self.assertEqual(User.objects.count(), before)

    def test_student_directory_links_to_provisioning(self):

        response = self.client.get(
            reverse("profiles:student-list"),
        )

        self.assertContains(
            response,
            f'href="{self.url}"',
        )

        self.assertContains(response, "Provision student")
        
    def test_successful_provisioning_displays_secure_receipt(self):

        before = User.objects.count()

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        student = Student.objects.get(
            student_id="0000000001",
        )

        account = student.user

        temporary_password = response.context[
            "temporary_password"
        ]

        self.assertEqual(User.objects.count(), before + 1)

        self.assertEqual(
            account.account_type,
            User.AccountType.STUDENT,
        )

        self.assertTrue(account.is_active)
        self.assertFalse(account.is_claimed)
        self.assertIsNone(account.email)

        self.assertTrue(
            account.check_password(temporary_password)
        )

        self.assertContains(
            response,
            temporary_password,
        )

        self.assertNotContains(
            response,
            account.password,
        )

        # The credential must not be persisted in ordinary session data.
        self.assertNotIn(
            temporary_password,
            repr(dict(self.client.session)),
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )

        self.assertEqual(
            response["Referrer-Policy"],
            "no-referrer",
        )

        self.assertNotContains(
            response,
            "bootstrap.bundle.min.js",
        )

        # Verify compatibility with the existing claiming service.
        claimable_account = ClaimService.verify_user_credentials(
            identifier=student.student_id,
            temp_password=temporary_password,
        )

        self.assertEqual(claimable_account.pk, account.pk)

        # The receipt provides navigation but does not publish the
        # temporary password on the student's ordinary profile.
        profile_url = reverse(
            "profiles:student-detail",
            kwargs={"pk": student.pk},
        )

        self.assertContains(
            response,
            f'href="{profile_url}"',
        )

        response = self.client.get(profile_url)

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            temporary_password,
        )

        # A fresh GET displays a new form, not the previous receipt.
        response = self.client.get(self.url)

        self.assertTemplateUsed(
            response,
            "profiles/students/provision.html",
        )

        self.assertNotContains(
            response,
            temporary_password,
        )

    def test_forged_authentication_fields_are_ignored(self):

        response = self.client.post(
            self.url,
            self.provisioning_data(
                account_type=User.AccountType.ADMIN,
                is_superuser=True,
                is_staff=True,
                is_claimed=True,
                accountStatus=User.AccountStatus.SUSPENDED,
                temporary_password="ForgedPassword123!",
                user=str(self.admin.pk),
            ),
        )

        self.assertEqual(response.status_code, 200)

        student = Student.objects.get(
            student_id="0000000001",
        )

        account = student.user

        self.assertNotEqual(account.pk, self.admin.pk)

        self.assertEqual(
            account.account_type,
            User.AccountType.STUDENT,
        )

        self.assertEqual(
            account.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertFalse(account.is_superuser)
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_claimed)

        self.assertFalse(
            account.check_password("ForgedPassword123!")
        )

    def test_duplicate_submission_does_not_create_another_identity(self):

        data = self.provisioning_data()

        first_response = self.client.post(self.url, data)

        self.assertTemplateUsed(
            first_response,
            "profiles/provisioning/receipt.html",
        )

        before = User.objects.count()

        second_response = self.client.post(self.url, data)

        self.assertEqual(second_response.status_code, 200)

        self.assertTemplateUsed(
            second_response,
            "profiles/students/provision.html",
        )

        self.assertTrue(
            second_response.context["form"].non_field_errors()
        )

        self.assertEqual(User.objects.count(), before)

        self.assertEqual(
            Student.objects.filter(
                student_id="0000000001",
            ).count(),
            1,
        )

        self.assertNotContains(
            second_response,
            first_response.context["temporary_password"],
        )

    def test_invalid_input_does_not_provision_identity(self):

        before = User.objects.count()

        response = self.client.post(
            self.url,
            self.provisioning_data(
                student_id="12345678901",
                first_name="",
                date_of_birth=(
                    date.today() + timedelta(days=1)
                ).isoformat(),
            ),
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertIn("student_id", form.errors)
        self.assertIn("first_name", form.errors)
        self.assertIn("date_of_birth", form.errors)

        self.assertEqual(User.objects.count(), before)

    def test_service_failure_rolls_back_account_and_displays_error(self):

        before = User.objects.count()

        with patch.object(
            StudentService,
            "create_student",
            side_effect=ValidationError({
                "first_name": ["Invalid institutional name."],
            }),
        ):
            response = self.client.post(
                self.url,
                self.provisioning_data(),
            )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Invalid institutional name.",
        )

        self.assertIn(
            "first_name",
            response.context["form"].errors,
        )

        self.assertEqual(User.objects.count(), before)

        self.assertFalse(
            Student.objects.filter(
                student_id="0000000001",
            ).exists()
        )
        
    def test_non_administrator_cannot_provision_student(self):

        self.client.force_login(self.staff_account)

        before = User.objects.count()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertEqual(response.status_code, 403)

        self.assertEqual(User.objects.count(), before)

    def test_student_provisioning_requires_csrf_token(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        before = User.objects.count()

        response = client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(User.objects.count(), before)

        response = client.get(self.url)

        csrf_token = str(response.context["csrf_token"])

        response = client.post(
            self.url,
            self.provisioning_data(
                csrfmiddlewaretoken=csrf_token,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        self.assertEqual(User.objects.count(), before + 1)
        
