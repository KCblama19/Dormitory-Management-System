"""End-to-end tests for institutional account activation and authentication."""

from datetime import date

from django.contrib.auth import SESSION_KEY, authenticate
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.models.gender_model import Gender
from apps.profiles.student.services.student_service import StudentService

from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.profiles.staff.forms.staff_forms import StaffAccountChoiceField
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService
from apps.university.models import University

class AccountLifecycleTests(TestCase):
    """Exercise account workflows using real institutional profiles."""

    TEMP_PASSWORD = "Temporary-Housing-Password-573!"
    NEW_PASSWORD = "Permanent-Housing-Password-627!"
    STUDENT_ID = "1000000001"
    DOB = date(2002, 6, 15)

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            email="lifecycle-admin@example.com",
            password="Administrator-Password-839!",
        )

        # Use the gender choices seeded by the core migration.
        gender = Gender.objects.order_by("pk").first()

        if gender is None:
            raise AssertionError("Expected seeded gender choices.")

        cls.student_user = User.objects.create_student(
            email="student@example.com",
            password=cls.TEMP_PASSWORD,
            date_of_birth=cls.DOB,
        )

        # Create the real profile through its existing service.
        # Institutional identifiers must never live on User.
        cls.student = StudentService.create_student(
            actor=cls.admin,
            user=cls.student_user,
            student_id=cls.STUDENT_ID,
            first_name="Alex",
            last_name="Morgan",
            gender=gender,
            nationality="LR",
        )
        
    def test_staff_activation_and_login(self) -> None:
        """A building staff member can claim and access their workspace."""

        # Create the institutional hierarchy required by a staff profile.
        university = University.objects.create(
            name="Test University",
            code="TU",
        )

        campus = Campus.objects.create(
            university=university,
            name="Main Campus",
            code="MC",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        configuration = BedConfiguration.objects.create(
            name="Standard two-bed room",
            bed_count=2,
        )

        building = Building.objects.create(
            campus=campus,
            name="Residence Hall",
            code="RH01",
            building_number="1",
            student_population=Building.StudentPopulation.INTERNATIONAL,
            gender_policy=Building.GenderPolicy.MIXED,
            max_floors=4,
            default_bed_configuration=configuration,
        )

        staff_user = User.objects.create_staff(
            email="staff@example.com",
            password=self.TEMP_PASSWORD,
            date_of_birth=self.DOB,
        )

        # An account without a profile must still have a usable form label.
        account_field = StaffAccountChoiceField(
            queryset=User.objects.filter(pk=staff_user.pk),
        )

        self.assertEqual(
            account_field.label_from_instance(staff_user),
            staff_user.email,
        )

        staff = StaffService.create_staff(
            actor=self.admin,
            user=staff_user,
            staff_id="STF0001",
            first_name="Jordan",
            middle_name="",
            last_name="Taylor",
            gender=self.student.gender,
            building=building,
            role=Staff.Role.BUILDING_STAFF,
        )

        # Reuse the same complete activation workflow used for students.
        self.assert_claim_and_login(
            user=staff_user,
            identifier=staff.staff_id,
        )

        # Verify that the authenticated workspace reflects the
        # operational role, assigned building and campus timezone.
        response = self.client.get(
            reverse("accounts:dashboard")
        )

        self.assertContains(response, "Building staff")
        self.assertContains(response, building.name)
        self.assertContains(response, "UTC+8")
        campus.refresh_from_db()
        self.assertEqual(campus.timezone, "Asia/Shanghai")

        self.assertNotContains(
            response,
            f'href="{reverse("profiles:academic-year-list")}"',
        )

    def verify_credentials(self, identifier: str) -> None:
        """Complete credential verification using the real claim service."""
        response = self.client.post(
            reverse("accounts:verify-credentials"),
            {
                "identifier": identifier,
                "temp_password": self.TEMP_PASSWORD,
            },
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("accounts:verify-dob"),
        )
        self.assertTemplateUsed(
            response,
            "accounts/claim_account.html",
        )

    def test_restoring_account_does_not_restore_old_sessions(self):
        self.assert_claim_and_login(user=self.student_user, identifier=self.STUDENT_ID)
        StudentService.suspend_account(actor=self.admin, student=self.student)
        # The user makes no request while suspended.
        StudentService.restore_account(actor=self.admin, student=self.student)
        dashboard = reverse("accounts:dashboard")
        self.assertRedirects(
            self.client.get(dashboard),
            f"{reverse('accounts:login')}?next={dashboard}",
            fetch_redirect_response=False,
        )
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertTrue(self.client.login(username=self.STUDENT_ID, password=self.NEW_PASSWORD))
        self.assertEqual(self.client.get(dashboard).status_code, 200)

    def verify_identity(self) -> None:
        """Complete the server-side identity verification stage."""
        response = self.client.post(
            reverse("accounts:verify-dob"),
            {
                "date_of_birth": self.DOB.isoformat(),
            },
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("accounts:update-password"),
        )
        self.assertTrue(
            self.client.session["claim_dob_verified"]
        )

    def assert_claim_and_login(
        self,
        *,
        user: User,
        identifier: str,
    ) -> None:
        """Verify the entire activation-to-workspace journey."""

        self.verify_credentials(identifier)
        self.verify_identity()

        response = self.client.post(
            reverse("accounts:update-password"),
            {
                "new_password": self.NEW_PASSWORD,
                "confirm_password": self.NEW_PASSWORD,
            },
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("accounts:login"),
        )
        self.assertTemplateUsed(
            response,
            "accounts/login.html",
        )

        user.refresh_from_db()

        self.assertTrue(user.is_claimed)
        self.assertTrue(user.check_password(self.NEW_PASSWORD))
        self.assertFalse(user.check_password(self.TEMP_PASSWORD))

        # Activation must remove all temporary claim authorization.
        claim_keys = (
            "claim_user_id",
            "claim_verified_at",
            "claim_auth_hash",
            "claim_dob_verified",
            "claim_dob_attempts",
        )

        for key in claim_keys:
            self.assertNotIn(key, self.client.session)

        # Claiming activates the account but does not sign the user in.
        self.assertNotIn(SESSION_KEY, self.client.session)

        response = self.client.post(
            reverse("accounts:login"),
            {
                "identifier": identifier,
                "password": self.NEW_PASSWORD,
            },
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("accounts:dashboard"),
        )
        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )

        self.assertEqual(
            self.client.session[SESSION_KEY],
            str(user.pk),
        )
        self.assertEqual(response.wsgi_request.user, user)

    def test_student_activation_and_login(self) -> None:
        """A student can activate and sign in using their institutional ID."""
        self.assert_claim_and_login(
            user=self.student_user,
            identifier=self.STUDENT_ID,
        )

    def test_incorrect_credentials_do_not_establish_claim(self) -> None:
        """Incorrect credentials cannot create a verified claim session."""
        response = self.client.post(
            reverse("accounts:verify-credentials"),
            {
                "identifier": self.STUDENT_ID,
                "temp_password": "IncorrectPassword123!",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertNotIn("claim_user_id", self.client.session)

        self.student_user.refresh_from_db()
        self.assertFalse(self.student_user.is_claimed)

    def test_mismatched_passwords_do_not_activate_account(self) -> None:
        """A failed confirmation preserves the unclaimed account state."""
        self.verify_credentials(self.STUDENT_ID)
        self.verify_identity()

        response = self.client.post(
            reverse("accounts:update-password"),
            {
                "new_password": self.NEW_PASSWORD,
                "confirm_password": "DifferentPassword123!",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "confirm_password",
            response.context["form"].errors,
        )

        self.student_user.refresh_from_db()

        self.assertFalse(self.student_user.is_claimed)
        self.assertTrue(
            self.student_user.check_password(self.TEMP_PASSWORD)
        )

    def test_ambiguous_login_identifier_is_rejected(self) -> None:
        """An identifier matching multiple accounts must fail closed."""
        password = "Conflicting-Admin-Password-123!"

        # Simulate an internal username colliding with a student ID.
        # Both identifiers are valid independently, but authentication
        # must not arbitrarily choose one of the matching accounts.
        User.objects.create_superuser(
            username=self.STUDENT_ID,
            email="conflict-admin@example.com",
            password=password,
        )

        self.assertIsNone(
            authenticate(
                username=self.STUDENT_ID,
                password=password,
            )
        )
