
"""Regression tests for planned institutional profile corrections."""

from dataclasses import replace
from datetime import date
from unittest.mock import patch

from django.test import TestCase
from django.db import connection
from django.test.utils import CaptureQueriesContext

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

from apps.profiles.bulk_import.tabular import ImportRow
from apps.profiles.bulk_import.updates import (
    apply_profile_update,
    plan_profile_update,
)

from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService

from apps.university.models import University


class ProfileImportUpdateTests(TestCase):
    """Verify safe and transactional institutional corrections."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="import-updates@example.com",
            password="ImportUpdatesPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.other_gender, _ = Gender.objects.get_or_create(
            code="F",
            defaults={"name": "Female"},
        )

        cls.account = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
            password="ExistingStudentPassword123!",
        )

        cls.student = Student.objects.create(
            user=cls.account,
            student_id="0000000001",
            first_name="Amara",
            middle_name="James",
            last_name="Mensah",
            gender=cls.gender,
            nationality="LR",
            bio="Existing biography",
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

        cls.building = Building.objects.create(
            campus=campus,
            building_number="1",
            name="Dormitory A",
            code="DORM-A",
            student_population=(
                Building.StudentPopulation.INTERNATIONAL
            ),
            gender_policy=Building.GenderPolicy.MALE_ONLY,
            max_floors=1,
            default_bed_configuration=configuration,
        )

        cls.staff_account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
            password="ExistingStaffPassword123!",
        )

        cls.staff = Staff.objects.create(
            user=cls.staff_account,
            staff_id="STAFF001",
            first_name="Daniel",
            middle_name="",
            last_name="Johnson",
            gender=cls.gender,
            building=cls.building,
            role=Staff.Role.BUILDING_STAFF,
        )

    def plan(self, **values):
        data = {
            "student_id": self.student.student_id,
            **values,
        }

        return plan_profile_update(
            actor=self.admin,
            kind="students",
            row=ImportRow(2, data),
        )

    def staff_plan(self, **values):
        return plan_profile_update(
            actor=self.admin,
            kind="staff",
            row=ImportRow(
                2,
                {
                    "staff_id": self.staff.staff_id,
                    **values,
                },
            ),
        )

    def execute(self, plan):
        return apply_profile_update(
            actor=self.admin,
            plan=plan,
        )

    # =========================================================
    # READ-ONLY CHANGE PLANNING
    # =========================================================

    def test_preview_contains_before_and_after_values(self):
        plan = self.plan(
            last_name="Williams",
            nationality="Ghana",
        )

        self.assertEqual(
            plan.changes,
            {
                "last_name": {
                    "before": "Mensah",
                    "after": "Williams",
                },
                "nationality": {
                    "before": "LR",
                    "after": "GH",
                },
            },
        )

        self.assertEqual(
            plan.planned_action,
            "UPDATE",
        )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.last_name,
            "Mensah",
        )

    def test_preview_performs_no_database_writes(self):
        with CaptureQueriesContext(connection) as queries:
            plan = self.plan(
                first_name="Samuel",
                admission_status="ACCEPTED",
            )

        self.assertTrue(plan.has_changes)

        for query in queries.captured_queries:
            sql = query["sql"].lstrip().upper()

            self.assertFalse(
                sql.startswith(
                    ("INSERT", "UPDATE", "DELETE")
                ),
            )

    def test_blank_values_preserve_existing_information(self):
        plan = self.plan(
            first_name=" ",
            middle_name="",
            bio=None,
        )

        self.assertFalse(plan.has_changes)
        self.assertEqual(plan.planned_action, "SKIP")

        self.execute(plan)
        self.student.refresh_from_db()

        self.assertEqual(
            self.student.first_name,
            "Amara",
        )

        self.assertEqual(
            self.student.middle_name,
            "James",
        )

        self.assertEqual(
            self.student.bio,
            "Existing biography",
        )

    def test_unchanged_row_preserves_profile_version(self):
        original_version = self.student.updated_at

        plan = self.plan(
            first_name=self.student.first_name,
            nationality="Liberia",
        )

        self.assertFalse(plan.has_changes)

        self.execute(plan)
        self.student.refresh_from_db()

        self.assertEqual(
            self.student.updated_at,
            original_version,
        )

    # =========================================================
    # PROTECTED FIELDS AND IDENTITY MATCHING
    # =========================================================

    def test_matching_protected_fields_are_accepted(self):
        plan = self.plan(
            date_of_birth="2003-04-08",
            gender="Male",
            last_name="Williams",
        )

        self.assertEqual(
            set(plan.changes),
            {"last_name"},
        )

    def test_date_of_birth_change_is_rejected(self):
        with self.assertRaises(ValidationError) as error:
            self.plan(
                date_of_birth="2004-04-08",
            )

        self.assertIn(
            "date_of_birth",
            error.exception.message,
        )

    def test_student_gender_change_is_rejected(self):
        with self.assertRaises(ValidationError) as error:
            self.plan(gender="Female")

        self.assertIn(
            "gender_id",
            error.exception.message,
        )

    def test_account_email_change_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.plan(
                account_email="new@example.com",
            )

    def test_password_column_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.plan(
                password="UnauthorizedPassword123!",
            )

    def test_missing_student_is_not_created(self):
        with self.assertRaises(ValidationError):
            self.plan(
                student_id="9999999999",
                first_name="New",
            )

        self.assertFalse(
            Student.objects.filter(
                student_id="9999999999",
            ).exists(),
        )

    def test_numeric_student_id_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.plan(student_id=1)

    def test_staff_identifier_cannot_match_student_import(self):
        with self.assertRaises(ValidationError):
            self.plan(
                student_id=self.staff.staff_id,
            )

    def test_academic_fields_require_academic_planner(self):
        with self.assertRaises(ValidationError):
            self.plan(
                academic_year="2026/2027",
                program_code="BSC-CS",
            )

    # =========================================================
    # STUDENT CORRECTIONS AND LIFECYCLE
    # =========================================================

    def test_student_update_preserves_account_credentials(self):
        original_password = self.account.password
        original_claimed = self.account.is_claimed

        plan = self.plan(
            first_name="Samuel",
            nationality="Ghana",
        )

        self.execute(plan)

        self.student.refresh_from_db()
        self.account.refresh_from_db()

        self.assertEqual(
            self.student.first_name,
            "Samuel",
        )

        self.assertEqual(
            self.student.nationality.code,
            "GH",
        )

        self.assertEqual(
            self.student.middle_name,
            "James",
        )

        self.assertEqual(
            self.student.bio,
            "Existing biography",
        )

        self.assertEqual(
            self.account.password,
            original_password,
        )

        self.assertEqual(
            self.account.is_claimed,
            original_claimed,
        )

    def test_admission_and_eligibility_can_be_updated_together(self):
        plan = self.plan(
            admission_status="ACCEPTED",
            eligibility_status="ELIGIBLE",
        )

        self.execute(plan)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.ELIGIBLE,
        )

    def test_invalid_admission_transition_is_rejected(self):
        StudentService.accept_student(
            actor=self.admin,
            student=self.student,
        )

        with self.assertRaises(ValidationError) as error:
            self.plan(
                admission_status="REJECTED",
            )

        self.assertIn(
            "admission_status",
            error.exception.message,
        )

    def test_withdrawal_uses_existing_lifecycle_service(self):
        StudentService.accept_student(
            actor=self.admin,
            student=self.student,
        )

        plan = self.plan(
            admission_status="WITHDRAWN",
        )

        self.execute(plan)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.WITHDRAWN,
        )

    def test_failed_lifecycle_operation_rolls_back_personal_changes(
        self,
    ):
        plan = self.plan(
            first_name="Samuel",
            eligibility_status="ELIGIBLE",
        )

        with patch.object(
            StudentService,
            "set_eligibility",
            side_effect=ValidationError(
                "Simulated lifecycle failure."
            ),
        ):
            with self.assertRaises(ValidationError):
                self.execute(plan)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.first_name,
            "Amara",
        )

        self.assertEqual(
            self.student.eligibility_status,
            Student.EligibilityStatus.PENDING,
        )

    # =========================================================
    # STALE PREVIEW PROTECTION
    # =========================================================

    def test_stale_profile_update_is_rejected(self):
        plan = self.plan(
            nationality="GH",
        )

        StudentService.update_profile(
            actor=self.admin,
            student=self.student,
            nationality="CN",
            bio=self.student.bio,
        )

        with self.assertRaises(ConflictError):
            self.execute(plan)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.nationality.code,
            "CN",
        )

    def test_changed_account_identity_invalidates_preview(self):
        plan = self.plan(
            last_name="Williams",
        )

        User.objects.filter(
            pk=self.account.pk,
        ).update(
            email="changed@example.com",
        )

        with self.assertRaises(ConflictError):
            self.execute(plan)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.last_name,
            "Mensah",
        )

    def test_modified_change_plan_is_rejected(self):
        plan = self.plan(
            last_name="Williams",
        )

        modified_plan = replace(
            plan,
            changes={
                "last_name": {
                    "before": "Mensah",
                    "after": "Unauthorized",
                },
            },
        )

        with self.assertRaises(ConflictError):
            self.execute(modified_plan)

    def test_successfully_applied_plan_cannot_be_replayed(self):
        plan = self.plan(
            last_name="Williams",
        )

        self.execute(plan)

        with self.assertRaises(ConflictError):
            self.execute(plan)

    # =========================================================
    # STAFF CORRECTIONS
    # =========================================================

    def test_staff_identity_update_preserves_responsibility(self):
        original_password = self.staff_account.password

        plan = self.staff_plan(
            first_name="Samuel",
            gender="Female",
        )

        self.execute(plan)

        self.staff.refresh_from_db()
        self.staff_account.refresh_from_db()

        self.assertEqual(
            self.staff.first_name,
            "Samuel",
        )

        self.assertEqual(
            self.staff.gender_id,
            self.other_gender.pk,
        )

        self.assertEqual(
            self.staff.building_id,
            self.building.pk,
        )

        self.assertEqual(
            self.staff.role,
            Staff.Role.BUILDING_STAFF,
        )

        self.assertEqual(
            self.staff_account.password,
            original_password,
        )

    def test_matching_staff_building_and_role_are_accepted(self):
        plan = self.staff_plan(
            building_code="DORM-A",
            role=Staff.Role.BUILDING_STAFF,
            last_name="Williams",
        )

        self.assertEqual(
            set(plan.changes),
            {"last_name"},
        )

    def test_staff_role_change_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.staff_plan(
                role=Staff.Role.BUILDING_MANAGER,
            )

    # =========================================================
    # AUTHORIZATION
    # =========================================================

    def test_student_cannot_plan_bulk_update(self):
        with self.assertRaises(PermissionDenied):
            plan_profile_update(
                actor=self.account,
                kind="students",
                row=ImportRow(
                    2,
                    {
                        "student_id": self.student.student_id,
                        "first_name": "Unauthorized",
                    },
                ),
            )

    def test_student_cannot_execute_admin_plan(self):
        plan = self.plan(
            first_name="Samuel",
        )

        with self.assertRaises(PermissionDenied):
            apply_profile_update(
                actor=self.account,
                plan=plan,
            )

    def test_revoked_administrator_cannot_execute_old_plan(self):
        plan = self.plan(
            first_name="Samuel",
        )

        User.objects.filter(
            pk=self.admin.pk,
        ).update(
            accountStatus=User.AccountStatus.LOCKED,
            is_active=False,
        )

        with self.assertRaises(PermissionDenied):
            self.execute(plan)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.first_name,
            "Amara",
        )
