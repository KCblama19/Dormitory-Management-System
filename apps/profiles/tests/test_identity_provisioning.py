
"""Integration tests for complete institutional identity provisioning."""

from datetime import date, timedelta

from django.test import TestCase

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
        
