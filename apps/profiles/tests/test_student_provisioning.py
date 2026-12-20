"""HTTP integration tests for individual student provisioning."""

from django.utils import timezone
from datetime import date, timedelta
from urllib.parse import urlencode
from unittest.mock import patch
from django.contrib.auth.hashers import make_password
from django.test import override_settings

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService
from apps.accommodations.models import Building
from apps.accommodations.tests import make_hierarchy
from apps.assignments.models import Assignment
from apps.core.exceptions import ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.student.forms.student_profile_forms import (
    StudentProvisioningForm,
)
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService
from apps.profiles.provisioning.credential_service import (
    CredentialReissueService,
)

from apps.core.exceptions import ConflictError, PermissionDenied

from apps.profiles.tests.onboarding_helpers import (
    OnboardingJourneyMixin,
)

class StudentProvisioningViewTests(OnboardingJourneyMixin, TestCase):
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
                "campus",
                "building",
                "placement_start_date",
                "placement_reason",
            },
        )
        self.assertEqual(form["admission_status"].value(), Student.AdmissionStatus.ACCEPTED)
        self.assertEqual(form["eligibility_status"].value(), Student.EligibilityStatus.ELIGIBLE)

        # Loading the form must not provision an account.
        self.assertEqual(User.objects.count(), before)

    def test_provisioning_can_prepare_accommodation_without_academic_records(self):
        building = make_hierarchy().building
        response = self.client.post(self.url, self.provisioning_data(
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
            campus=building.campus_id,
            building=building.pk,
            placement_start_date="2025-10-01",
            placement_reason="Initial housing authorization",
        ))
        self.assertTemplateUsed(response, "profiles/provisioning/receipt.html")
        student = Student.objects.get(student_id="0000000001")
        self.assertFalse(student.user.is_claimed)
        self.assertIsNone(student.current_enrollment)
        campus = student.campus_assignments.get()
        self.assertIsNone(campus.academic_year_id)
        self.assertEqual(campus.building_placements.get().building, building)
        self.assertFalse(Assignment.objects.filter(student=student).exists())

    def test_campus_building_mismatch_and_valid_selection_redisplay(self):
        from apps.accommodations.models import Campus

        building = make_hierarchy().building
        other = Campus.objects.create(
            university=building.campus.university, name="Fictional West", code="D11W",
            country="LR", timezone="Africa/Monrovia",
        )
        payload = self.provisioning_data(
            campus=other.pk, building=building.pk, placement_start_date="2025-10-01",
            placement_reason="Initial housing authorization",
        )
        rejected = self.client.post(self.url, payload)
        self.assertContains(rejected, "Select a building on the chosen campus.")
        correction = self.client.post(self.url, {**payload, "campus": building.campus_id, "first_name": ""})
        form = correction.context["form"]
        self.assertTrue(form.has_error("first_name"))
        self.assertFalse(form.has_error("building"))
        self.assertEqual(form["campus"].value(), str(building.campus_id))
        self.assertEqual(form["building"].value(), str(building.pk))
        self.assertFalse(Student.objects.filter(student_id="0000000001").exists())

    def test_rejected_building_authorization_rolls_back_the_identity_and_campus(self):
        building = make_hierarchy().building
        Building.objects.filter(pk=building.pk).update(student_population=Building.StudentPopulation.CHINESE)
        before = User.objects.count()
        response = self.client.post(self.url, self.provisioning_data(
            campus=building.campus_id,
            building=building.pk,
            placement_start_date="2025-10-01",
            placement_reason="Initial housing authorization",
        ))
        self.assertTemplateUsed(response, "profiles/students/provision.html")
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(User.objects.count(), before)
        self.assertFalse(Student.objects.filter(student_id="0000000001").exists())

    def test_student_directory_links_to_provisioning(self):

        response = self.client.get(
            reverse("profiles:student-list"),
        )

        self.assertContains(
            response,
            f'href="{self.url}"',
        )

        self.assertContains(response, 'aria-label="Add student"')
        self.assertContains(response, "data-workspace-dialog")

    def test_provision_dialog_reopens_on_error_and_keeps_receipt_standalone(self):
        origin = reverse("profiles:student-list") + "?q=unmatched"
        url = f"{self.url}?{urlencode({'dialog_origin': origin})}"
        fragment = self.client.get(url, HTTP_X_WORKSPACE_DIALOG="1")
        self.assertTemplateUsed(fragment, "includes/workspace_form_dialog.html")
        self.assertContains(fragment, "workspace-dialog-student_id")
        self.assertNotContains(fragment, "dms-sidebar")

        data = {
            f"workspace-dialog-{name}": value
            for name, value in self.provisioning_data(first_name="").items()
        }
        invalid = self.client.post(url, data)
        self.assertContains(invalid, "This field is required.", status_code=422)
        self.assertContains(invalid, 'value="0000000001"', status_code=422)
        self.assertContains(invalid, "No matching students", status_code=422)
        self.assertFalse(Student.objects.filter(student_id="0000000001").exists())

        data["workspace-dialog-first_name"] = "Daniel"
        success = self.client.post(url, data)
        self.assertTemplateUsed(success, "profiles/provisioning/receipt.html")
        self.assertIn("no-store", success["Cache-Control"])
        self.assertNotContains(success, "data-workspace-dialog-host")
        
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
        
    # ---------------------------------------------------------
    # TEMPORARY CREDENTIAL REISSUE
    # ---------------------------------------------------------

    def provision_test_student(self):
        """Provision a student through the actual web interface."""

        response = self.client.post(
            self.url,
            self.provisioning_data(),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        student = Student.objects.get(
            student_id="0000000001",
        )

        return student, response.context["temporary_password"]

    def credential_reissue_url(self, student):
        return reverse(
            "profiles:student-reissue-credentials",
            kwargs={"pk": student.pk},
        )

    def credential_confirmation(self, student):
        student.refresh_from_db()

        return CredentialReissueService.confirmation_token(
            profile=student,
            account=student.user,
        )

    def test_reissue_invalidates_previous_temporary_password(self):

        student, old_password = self.provision_test_student()

        original_account_id = student.user_id
        original_count = User.objects.count()

        response = self.client.post(
            self.credential_reissue_url(student),
            {
                "expected_token": self.credential_confirmation(student),
            },
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        new_password = response.context["temporary_password"]

        student.refresh_from_db()
        account = student.user

        self.assertNotEqual(old_password, new_password)
        self.assertFalse(account.check_password(old_password))
        self.assertTrue(account.check_password(new_password))

        self.assertFalse(account.is_claimed)
        self.assertTrue(account.is_active)

        self.assertEqual(student.user_id, original_account_id)
        self.assertEqual(User.objects.count(), original_count)

        self.assertEqual(
            account.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertEqual(
            student.admission_status,
            Student.AdmissionStatus.PENDING,
        )

        self.assertEqual(
            student.eligibility_status,
            Student.EligibilityStatus.PENDING,
        )

        self.assertIn("no-store", response["Cache-Control"])

        self.assertNotIn(
            new_password,
            repr(dict(self.client.session)),
        )

        self.assertNotContains(
            response,
            "bootstrap.bundle.min.js",
        )

        self.assertIn(
            "script-src 'self'",
            response["Content-Security-Policy"],
        )

    def test_reissue_confirmation_cannot_be_replayed(self):

        student, _ = self.provision_test_student()

        data = {
            "expected_token": self.credential_confirmation(student),
        }

        url = self.credential_reissue_url(student)

        response = self.client.post(url, data)
        replacement = response.context["temporary_password"]

        response = self.client.post(
            url,
            data,
            follow=True,
        )

        self.assertContains(
            response,
            "The account has changed since you opened the confirmation",
        )

        student.refresh_from_db()

        # The second submission must not replace the first credential.
        self.assertTrue(
            student.user.check_password(replacement)
        )

        self.assertNotContains(response, replacement)
        
    def test_reissue_rejects_claimed_or_restricted_accounts(self):

        student, _ = self.provision_test_student()

        account = student.user
        original_password_hash = account.password

        restricted_states = (
            {
                "is_claimed": True,
                "accountStatus": User.AccountStatus.ACTIVE,
                "is_active": True,
                "last_login": None,
            },
            {
                "is_claimed": False,
                "accountStatus": User.AccountStatus.LOCKED,
                "is_active": False,
                "last_login": None,
            },
            {
                "is_claimed": False,
                "accountStatus": User.AccountStatus.SUSPENDED,
                "is_active": False,
                "last_login": None,
            },
            {
                "is_claimed": False,
                "accountStatus": User.AccountStatus.ACTIVE,
                "is_active": True,
                "last_login": timezone.now(),
            },
        )

        for state in restricted_states:

            with self.subTest(state=state):

                User.objects.filter(pk=account.pk).update(**state)

                token = self.credential_confirmation(student)

                with self.assertRaises(ConflictError):
                    CredentialReissueService.reissue(
                        actor=self.admin,
                        profile=student,
                        expected_token=token,
                    )

                account.refresh_from_db()

                self.assertEqual(
                    account.password,
                    original_password_hash,
                )

    def test_reissue_repairs_unusable_unclaimed_credential(self):

        student, _ = self.provision_test_student()

        account = student.user
        account.set_unusable_password()
        account.save(update_fields=["password"])

        result = CredentialReissueService.reissue(
            actor=self.admin,
            profile=student,
            expected_token=self.credential_confirmation(student),
        )

        account.refresh_from_db()

        self.assertTrue(account.has_usable_password())

        self.assertTrue(
            account.check_password(result.temporary_password)
        )

        self.assertFalse(account.is_claimed)

    def test_non_administrator_cannot_reissue_credentials(self):

        student, old_password = self.provision_test_student()
        token = self.credential_confirmation(student)

        self.client.force_login(self.staff_account)

        response = self.client.post(
            self.credential_reissue_url(student),
            {"expected_token": token},
        )

        self.assertEqual(response.status_code, 403)

        with self.assertRaises(PermissionDenied):
            CredentialReissueService.reissue(
                actor=self.staff_account,
                profile=student,
                expected_token=token,
            )

        student.refresh_from_db()

        self.assertTrue(
            student.user.check_password(old_password)
        )
        
    def test_reissue_controls_are_hidden_after_claiming(self):

        student, _ = self.provision_test_student()

        profile_url = reverse(
            "profiles:student-detail",
            args=[student.pk],
        )

        response = self.client.get(profile_url)

        self.assertContains(
            response,
            'id="credentialReissueModal"',
            count=1,
        )

        self.assertContains(
            response,
            'data-bs-target="#credentialReissueModal"',
        )

        User.objects.filter(pk=student.user_id).update(
            is_claimed=True,
        )

        response = self.client.get(profile_url)

        self.assertNotContains(
            response,
            'id="credentialReissueModal"',
        )

    def test_reissue_requires_post_csrf_and_confirmation(self):

        student, old_password = self.provision_test_student()

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        url = self.credential_reissue_url(student)

        response = client.get(url)
        self.assertEqual(response.status_code, 405)

        response = client.post(
            url,
            {
                "expected_token": self.credential_confirmation(student),
            },
        )

        self.assertEqual(response.status_code, 403)

        response = client.get(
            reverse("profiles:student-detail", args=[student.pk])
        )

        csrf_token = str(response.context["csrf_token"])

        response = client.post(
            url,
            {"csrfmiddlewaretoken": csrf_token},
        )

        self.assertEqual(response.status_code, 302)

        student.refresh_from_db()

        self.assertTrue(
            student.user.check_password(old_password)
        )

        response = client.post(
            url,
            {
                "csrfmiddlewaretoken": csrf_token,
                "expected_token": self.credential_confirmation(student),
            },
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )
        
    def test_reissue_invalidates_existing_verified_claim_session(self):

        student, old_password = self.provision_test_student()

        # The account holder uses a separate anonymous browser session.
        claimant = Client()

        response = claimant.post(
            reverse("accounts:verify-credentials"),
            {
                "identifier": student.student_id,
                "temp_password": old_password,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-dob"),
            fetch_redirect_response=False,
        )

        response = claimant.post(
            reverse("accounts:verify-dob"),
            {
                "date_of_birth": "2003-04-08",
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:update-password"),
            fetch_redirect_response=False,
        )

        original_auth_hash = claimant.session["claim_auth_hash"]

        # The administrator replaces the credential while the account
        # holder is preparing to choose their permanent password.
        result = CredentialReissueService.reissue(
            actor=self.admin,
            profile=student,
            expected_token=self.credential_confirmation(student),
        )

        response = claimant.get(
            reverse("accounts:update-password"),
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-credentials"),
            fetch_redirect_response=False,
        )

        self.assertNotIn(
            "claim_user_id",
            claimant.session,
        )

        self.assertIsNone(
            ClaimService.update_user_password(
                user=student.user,
                new_password="PermanentStudentPassword456!",
                expected_auth_hash=original_auth_hash,
            )
        )

        self.assertIsNone(
            ClaimService.verify_user_credentials(
                identifier=student.student_id,
                temp_password=old_password,
            )
        )

        self.assertIsNotNone(
            ClaimService.verify_user_credentials(
                identifier=student.student_id,
                temp_password=result.temporary_password,
            )
        ) 
        
    # ---------------------------------------------------------
    # COMPLETE STUDENT ONBOARDING
    # ---------------------------------------------------------

    def test_complete_student_onboarding_journey(self):
        """Provision, claim and authenticate a real student identity."""

        student, temporary_password = self.provision_test_student()

        claimant = self.complete_onboarding(
            profile=student,
            identifier=student.student_id,
            temporary_password=temporary_password,
        )

        profile_url = reverse(
            "profiles:student-detail",
            args=[student.pk],
        )

        response = claimant.get(
            reverse("profiles:student-self"),
        )

        self.assertRedirects(
            response,
            profile_url,
        )

        response = claimant.get(profile_url)

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            student.full_name,
        )

        self.assertFalse(
            response.context["can_manage_student"]
        )

        self.assertTrue(
            response.context["can_edit_student"]
        )

        self.assertNotContains(
            response,
            'id="credentialReissueModal"',
        )

        self.assert_workspace_denied(
            claimant,
            "profiles:student-list",
            "profiles:student-create",
            "profiles:staff-list",
            "profiles:staff-create",
        )

        # Authentication does not automatically grant admission
        # or accommodation eligibility.
        student.refresh_from_db()

        self.assertEqual(
            student.admission_status,
            Student.AdmissionStatus.PENDING,
        )

        self.assertEqual(
            student.eligibility_status,
            Student.EligibilityStatus.PENDING,
        )

        self.assertIsNone(student.current_enrollment)
        self.assertIsNone(student.current_campus_assignment)

        # Establish another institutional identity and verify
        # that the newly authenticated student cannot inspect it.
        response = self.client.post(
            self.url,
            self.provisioning_data(
                student_id="0000000002",
                first_name="Another",
            ),
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        other_student = Student.objects.get(
            student_id="0000000002",
        )

        response = claimant.get(
            reverse(
                "profiles:student-detail",
                args=[other_student.pk],
            )
        )

        self.assertEqual(response.status_code, 404)
        
    def test_student_can_complete_onboarding_after_credential_reissue(self):
        """The replacement credential supports the full claim journey."""

        student, original_password = self.provision_test_student()

        response = self.client.post(
            self.credential_reissue_url(student),
            {
                "expected_token": (
                    self.credential_confirmation(student)
                ),
            },
        )

        self.assertTemplateUsed(
            response,
            "profiles/provisioning/receipt.html",
        )

        replacement_password = response.context[
            "temporary_password"
        ]

        self.assertIsNone(
            ClaimService.verify_user_credentials(
                identifier=student.student_id,
                temp_password=original_password,
            )
        )

        claimant = self.complete_onboarding(
            profile=student,
            identifier=student.student_id,
            temporary_password=replacement_password,
        )

        response = claimant.get(
            reverse("profiles:student-self"),
        )

        self.assertRedirects(
            response,
            reverse(
                "profiles:student-detail",
                args=[student.pk],
            ),
        )    
        
    @override_settings(
        PASSWORD_HASHERS=[
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
            "django.contrib.auth.hashers.MD5PasswordHasher",
        ],
    )
    def test_temporary_credential_verification_does_not_upgrade_hash(self):
        """
        An older temporary password hash must not change during
        credential verification or an unsuccessful login attempt.
        """

        student, temporary_password = self.provision_test_student()

        # Simulate a credential created using an older password hasher.
        # MD5 is used only to exercise the upgrade path in this test.
        legacy_hash = make_password(
            temporary_password,
            hasher="md5",
        )

        User.objects.filter(pk=student.user_id).update(
            password=legacy_hash,
        )

        claimant = Client(enforce_csrf_checks=True)

        response = self.post_secure_form(
            claimant,
            "accounts:verify-credentials",
            {
                "identifier": student.student_id,
                "temp_password": temporary_password,
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-dob"),
            fetch_redirect_response=False,
        )

        account = User.objects.get(pk=student.user_id)

        self.assertEqual(account.password, legacy_hash)

        original_auth_hash = claimant.session[
            "claim_auth_hash"
        ]

        # A different browser attempts ordinary login using the
        # temporary password while the claim session is in progress.
        login_client = Client(enforce_csrf_checks=True)

        response = self.post_secure_form(
            login_client,
            "accounts:login",
            {
                "identifier": student.student_id,
                "password": temporary_password,
            },
        )

        self.assertEqual(response.status_code, 200)

        account.refresh_from_db()

        self.assertEqual(account.password, legacy_hash)

        self.assertEqual(
            account.get_session_auth_hash(),
            original_auth_hash,
        )

        # The claim session remains valid because verification
        # did not modify the underlying temporary credential.
        response = claimant.get(
            reverse("accounts:verify-dob"),
        )

        self.assertEqual(response.status_code, 200)
