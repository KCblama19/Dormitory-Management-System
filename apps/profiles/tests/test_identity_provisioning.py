
"""Integration tests for complete institutional identity provisioning."""

import re
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender
from apps.profiles.provisioning.service import IdentityProvisioningService
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student
from apps.university.models import University


class IdentityProvisioningTests(TestCase):
    """Verify account creation, authorization and atomic persistence."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="provisioning-admin@example.com",
            password="ProvisioningAdminPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        campus = Campus.objects.create(
            university=university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        configuration = BedConfiguration.objects.create(
            name="Two-bed room",
            bed_count=2,
        )

        buildings = []

        for number in (1, 2):

            buildings.append(
                Building.objects.create(
                    campus=campus,
                    building_number=str(number),
                    name=f"Dormitory {number}",
                    code=f"DORM{number}",
                    student_population=(
                        Building.StudentPopulation.INTERNATIONAL
                    ),
                    gender_policy=Building.GenderPolicy.MALE_ONLY,
                    allocation_strategy=(
                        Building.AllocationStrategy.AUTOMATIC
                    ),
                    max_floors=1,
                    default_bed_configuration=configuration,
                )
            )

        cls.building, cls.other_building = buildings

        result = IdentityProvisioningService.provision_staff(
            actor=cls.admin,
            staff_id="MGR001",
            first_name="Building",
            last_name="Manager",
            gender=cls.gender,
            building=cls.building,
            role=Staff.Role.BUILDING_MANAGER,
            date_of_birth=date(1990, 1, 1),
        )

        cls.manager = result.profile

        # Establish an authenticated-capable manager for testing
        # delegated administrative authorization.
        account = cls.manager.user
        account.is_claimed = True
        account.save(update_fields=["is_claimed"])

    def provision_student(self, **overrides):
        data = {
            "actor": self.admin,
            "student_id": "0000000001",
            "first_name": "Daniel",
            "last_name": "Mensah",
            "gender": self.gender,
            "nationality": "LR",
            "date_of_birth": date(2003, 4, 8),
        }

        data.update(overrides)

        return IdentityProvisioningService.provision_student(
            **data,
        )

    def provision_staff(self, **overrides):
        data = {
            "actor": self.admin,
            "staff_id": "STF001",
            "first_name": "Grace",
            "last_name": "Mensah",
            "gender": self.gender,
            "building": self.building,
            "date_of_birth": date(1990, 1, 1),
        }

        data.update(overrides)

        return IdentityProvisioningService.provision_staff(
            **data,
        )

    def activation_pair(self, *, suffix="906", same_dob=False):
        student = self.provision_student(student_id=f"STU{suffix}")
        staff = self.provision_staff(
            staff_id=f"STF{suffix}",
            **({"date_of_birth": student.account.date_of_birth} if same_dob else {}),
        )
        return student, staff

    def claim_credentials(self, identifier, password):
        return self.client.post(reverse("accounts:verify-credentials"), {
            "identifier": identifier,
            "temp_password": password,
        })

    def claim_dob(self, account):
        return self.client.post(reverse("accounts:verify-dob"), {
            "date_of_birth": account.date_of_birth.isoformat(),
        })

    def assert_claim_state_unchanged(self, *results):
        for result in results:
            account = User.objects.get(pk=result.account.pk)
            self.assertEqual(account.is_claimed, result.account.is_claimed)
            self.assertTrue(account.password == result.account.password)

    def assert_rejected_credentials(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"Invalid institutional ID or temporary password." in response.content)
        self.assertNotIn("claim_user_id", self.client.session)

    def test_staff_secret_cannot_start_a_student_claim_even_with_matching_dob(self):
        for suffix, same_dob in (("906", False), ("907", True)):
            with self.subTest(same_dob=same_dob):
                student, staff = self.activation_pair(suffix=suffix, same_dob=same_dob)
                response = self.claim_credentials(student.profile.student_id, staff.temporary_password)
                self.assert_rejected_credentials(response)
                self.assert_claim_state_unchanged(student, staff)

    def test_wrong_dob_and_identifier_switch_do_not_carry_verification(self):
        student, staff = self.activation_pair()
        credentials = reverse("accounts:verify-credentials")
        dob = reverse("accounts:verify-dob")
        update = reverse("accounts:update-password")

        self.assertRedirects(self.claim_credentials(student.profile.student_id, student.temporary_password), dob)
        response = self.claim_dob(staff.account)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"Date of birth does not match" in response.content)
        self.assertRedirects(self.client.get(update), credentials)
        self.assert_claim_state_unchanged(student, staff)

        self.assertRedirects(self.claim_credentials(student.profile.student_id, student.temporary_password), dob)
        self.assertRedirects(self.claim_dob(student.account), update)
        self.assertEqual(self.client.get(update).status_code, 200)
        self.assertEqual(self.client.get(update).status_code, 200)
        self.assertEqual(self.client.get(credentials).status_code, 200)
        self.assertRedirects(self.claim_credentials(staff.profile.staff_id, staff.temporary_password), dob)
        self.assertRedirects(self.client.get(update), credentials)
        self.assertNotIn("claim_user_id", self.client.session)
        self.assert_claim_state_unchanged(student, staff)

    def test_proof_cannot_be_used_for_another_account(self):
        student, staff = self.activation_pair()
        self.claim_credentials(student.profile.student_id, student.temporary_password)
        self.claim_dob(student.account)
        session = self.client.session
        session["claim_user_id"] = str(staff.account.pk)
        session.save()
        response = self.client.post(reverse("accounts:update-password"), {
            "new_password": "FictionalHousingPermanent-637!",
            "confirm_password": "FictionalHousingPermanent-637!",
        })
        self.assertRedirects(response, reverse("accounts:verify-credentials"))
        self.assert_claim_state_unchanged(student, staff)

    def test_unavailable_and_ambiguous_identities_fail_closed(self):
        student, staff = self.activation_pair()
        identifier = student.profile.student_id
        original_state = {
            "is_active": True, "accountStatus": User.AccountStatus.ACTIVE, "is_claimed": False,
        }
        for restriction in (
            {"is_active": False},
            {"accountStatus": User.AccountStatus.SUSPENDED},
            {"accountStatus": User.AccountStatus.LOCKED},
            {"is_claimed": True},
        ):
            with self.subTest(restriction=restriction):
                state = {**original_state, **restriction}
                User.objects.filter(pk=student.account.pk).update(**state)
                student.account.refresh_from_db()
                self.assert_rejected_credentials(self.claim_credentials(identifier, student.temporary_password))
                self.assert_claim_state_unchanged(student, staff)

        User.objects.filter(pk=student.account.pk).update(**original_state)
        student.account.refresh_from_db()
        Staff.objects.filter(pk=staff.profile.pk).update(staff_id=identifier)
        for attempted_id, secret in (
            (identifier, student.temporary_password),
            (identifier, staff.temporary_password),
            ("UNKNOWN", student.temporary_password),
        ):
            self.assert_rejected_credentials(self.claim_credentials(attempted_id, secret))
        self.assert_claim_state_unchanged(student, staff)

    def assert_empty_password_control(self, response, name, autocomplete):
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        field = re.search(rb'<input\b[^>]*\bname="' + name + rb'"[^>]*>', response.content)
        self.assertTrue(field is not None, "Password control is missing.")
        self.assertTrue(b'type="password"' in field[0])
        self.assertTrue(b'autocomplete="' + autocomplete + b'"' in field[0])
        self.assertTrue(re.search(rb'\bvalue="[^"]+"', field[0]) is None)

    def test_rendered_auth_responses_and_logout_do_not_disclose_passwords(self):
        student = self.provision_student()
        identifier = student.profile.student_id
        secret = student.temporary_password
        login = reverse("accounts:login")
        credentials = reverse("accounts:verify-credentials")
        update = reverse("accounts:update-password")
        permanent = "FictionalHousingPermanent-637!"

        for url, field in ((login, b"password"), (credentials, b"temp_password")):
            self.assert_empty_password_control(self.client.get(url), field, b"current-password")
        for response, field in (
            (self.client.post(login, {"identifier": identifier, "password": secret}), b"password"),
            (self.claim_credentials("UNKNOWN", secret), b"temp_password"),
        ):
            self.assert_empty_password_control(response, field, b"current-password")
            self.assertFalse(secret.encode() in response.content)

        self.claim_credentials(identifier, secret)
        self.claim_dob(student.account)
        self.assertFalse(secret in repr(dict(self.client.session)))
        mismatch = self.client.post(update, {"new_password": permanent, "confirm_password": ""})
        for response in (self.client.get(update), mismatch):
            for field in (b"new_password", b"confirm_password"):
                self.assert_empty_password_control(response, field, b"new-password")
            self.assertFalse(permanent.encode() in response.content)
        self.assert_claim_state_unchanged(student)

        response = self.client.post(update, {"new_password": permanent, "confirm_password": permanent})
        self.assertRedirects(response, login)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.client.post(login, {"identifier": identifier, "password": permanent})
        self.assertIn(SESSION_KEY, self.client.session)
        cookie_name = settings.SESSION_COOKIE_NAME
        replay = Client()
        replay.cookies[cookie_name] = self.client.cookies[cookie_name].value
        self.assertRedirects(self.client.post(reverse("accounts:logout")), login)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assert_empty_password_control(self.client.get(login), b"password", b"current-password")
        dashboard = reverse("accounts:dashboard")
        self.assertRedirects(replay.get(dashboard), f"{login}?next={dashboard}")

    def assert_claimable_account(self, result, account_type):
        account = User.objects.get(pk=result.account.pk)

        self.assertEqual(account.account_type, account_type)

        self.assertEqual(
            account.accountStatus,
            User.AccountStatus.ACTIVE,
        )

        self.assertTrue(account.is_active)
        self.assertFalse(account.is_claimed)
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertIsNone(account.last_login)

        self.assertTrue(
            account.check_password(result.temporary_password)
        )

        self.assertNotEqual(
            account.password,
            result.temporary_password,
        )

        self.assertEqual(
            result.profile.user_id,
            account.pk,
        )

    def test_student_provisioning_creates_complete_identity(self):

        result = self.provision_student(
            student_id=" 0000000001 ",
        )

        self.assert_claimable_account(
            result,
            User.AccountType.STUDENT,
        )

        student = Student.objects.get(pk=result.profile.pk)

        self.assertEqual(
            student.student_id,
            "0000000001",
        )

        self.assertEqual(
            student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            student.eligibility_status,
            Student.EligibilityStatus.PENDING,
        )

        self.assertEqual(student.full_name, "Daniel Mensah")
        self.assertEqual(student.nationality.code, "LR")

        self.assertIsNone(result.account.email)

    def test_staff_provisioning_creates_complete_identity(self):

        result = self.provision_staff()

        self.assert_claimable_account(
            result,
            User.AccountType.STAFF,
        )

        staff = Staff.objects.get(pk=result.profile.pk)

        self.assertEqual(
            staff.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertEqual(
            staff.status,
            Staff.Status.ACTIVE,
        )

        self.assertEqual(
            staff.building_id,
            self.building.pk,
        )

    def test_provisioning_result_does_not_expose_password_in_repr(self):

        result = self.provision_student()

        self.assertNotIn(
            result.temporary_password,
            repr(result),
        )

        self.assertNotIn(
            result.temporary_password,
            str(result),
        )

    def test_cli_can_supply_an_explicit_temporary_password(self):

        password = "Initial-Claim-Password-459!"

        result = self.provision_student(
            temporary_password=password,
        )

        self.assertEqual(
            result.temporary_password,
            password,
        )

        self.assertTrue(
            result.account.check_password(password),
        )
        
    def test_manager_can_provision_ordinary_staff_in_own_building(self):

        result = self.provision_staff(
            actor=self.manager.user,
        )

        self.assertEqual(
            result.profile.building_id,
            self.building.pk,
        )

        self.assertEqual(
            result.profile.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assert_claimable_account(
            result,
            User.AccountType.STAFF,
        )

    def test_manager_cannot_provision_students_or_grant_manager_role(self):

        actor = self.manager.user
        before = User.objects.count()

        with self.assertRaises(PermissionDenied):
            self.provision_student(actor=actor)

        with self.assertRaises(PermissionDenied):
            self.provision_staff(
                actor=actor,
                role=Staff.Role.BUILDING_MANAGER,
            )

        with self.assertRaises(PermissionDenied):
            self.provision_staff(
                actor=actor,
                building=self.other_building,
            )

        self.assertEqual(User.objects.count(), before)

    def test_manager_position_conflict_rolls_back_new_account(self):

        before = User.objects.count()

        # The fixture already occupies this building's manager slot.
        with self.assertRaises(ConflictError):
            self.provision_staff(
                role=Staff.Role.BUILDING_MANAGER,
            )

        self.assertEqual(User.objects.count(), before)

        self.assertFalse(
            Staff.objects.filter(staff_id="STF001").exists()
        )

    def test_inactive_building_rolls_back_new_staff_account(self):

        Building.objects.filter(
            pk=self.other_building.pk,
        ).update(is_active=False)

        before = User.objects.count()

        with self.assertRaises(ConflictError):
            self.provision_staff(
                building=self.other_building,
            )

        self.assertEqual(User.objects.count(), before)

        self.assertFalse(
            Staff.objects.filter(staff_id="STF001").exists()
        )
        
