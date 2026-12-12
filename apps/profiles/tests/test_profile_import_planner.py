
"""Regression tests for unified institutional import planning."""

from datetime import date, timedelta

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.core.exceptions import PermissionDenied, ValidationError
from apps.core.models.gender_model import Gender

from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.planner import plan_import
from apps.profiles.bulk_import.tabular import ImportRow

from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)

from apps.university.models import University


Mode = ImportBatch.OperationMode
Purpose = ImportBatch.OnboardingPurpose


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class ProfileImportPlannerTests(TestCase):
    """Verify mixed-roster planning without institutional writes."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="import-planner@example.com",
            password="PlannerAdminPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.account = User.objects.create_student(
            email="existing-student@example.com",
            date_of_birth=date(2003, 4, 8),
            password="ExistingStudentPassword123!",
        )

        cls.student = Student.objects.create(
            user=cls.account,
            student_id="0000000001",
            first_name="Amara",
            last_name="Mensah",
            gender=cls.gender,
            nationality="LR",
        )

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = Campus.objects.create(
            university=university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        today = timezone.now().date()

        cls.start_date = today + timedelta(days=5)
        cls.check_in = today + timedelta(days=30)

        cls.year = AcademicYear.objects.create(
            name="Target academic year",
            start_date=today - timedelta(days=10),
            end_date=today + timedelta(days=300),
            is_active=True,
            is_current=False,
        )

        cls.program = Program.objects.create(
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=(
                Program.InstructionLanguage.CHINESE
            ),
        )

        configuration = BedConfiguration.objects.create(
            name="Two-bed room",
            bed_count=2,
        )

        cls.building = Building.objects.create(
            campus=cls.campus,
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

        staff_account = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
            password="ExistingStaffPassword123!",
        )

        cls.staff = Staff.objects.create(
            user=staff_account,
            staff_id="STAFF001",
            first_name="Daniel",
            last_name="Johnson",
            gender=cls.gender,
            building=cls.building,
            role=Staff.Role.BUILDING_STAFF,
        )

    def new_student(self, identifier="0000000002", **overrides):
        """Return valid creation inputs for a new student."""
        return {
            "student_id": identifier,
            "first_name": "Sarah",
            "last_name": "Williams",
            "date_of_birth": "2004-01-01",
            "gender": "M",
            "nationality": "GH",
            **overrides,
        }

    def existing_student(self, **overrides):
        return {
            "student_id": self.student.student_id,
            **overrides,
        }

    def academic_values(self):
        return {
            "academic_year": self.year.name,
            "program_code": self.program.code,
            "enrollment_start_date": self.start_date.isoformat(),
            "campus_code": self.campus.code,
            "campus_start_date": self.start_date.isoformat(),
        }

    def ready_defaults(self):
        return {
            "academic_year": self.year.name,
            "campus_id": self.campus.pk,
            "campus_start_date": self.start_date.isoformat(),
            "admission_status": "ACCEPTED",
            "eligibility_status": "ELIGIBLE",
        }

    def plan(self, *values, **options):
        settings = {
            "actor": self.admin,
            "kind": "students",
            "operation_mode": Mode.CREATE_AND_UPDATE,
            "rows": [
                ImportRow(number, row)
                for number, row in enumerate(values, start=2)
            ],
        }

        settings.update(options)

        return plan_import(**settings)

    # ---------------------------------------------------------
    # OPERATION MODES
    # ---------------------------------------------------------

    def test_mixed_roster_is_classified_correctly(self):
        result = self.plan(
            self.new_student(),
            self.existing_student(last_name="Johnson"),
            {"student_id": "BAD"},
        )

        self.assertEqual(result.total_rows, 3)
        self.assertEqual(result.valid_rows, 2)
        self.assertEqual(result.invalid_rows, 1)
        self.assertEqual(result.count_action("CREATE"), 1)
        self.assertEqual(result.count_action("UPDATE"), 1)

    def test_create_only_accepts_new_identity(self):
        result = self.plan(
            self.new_student(),
            operation_mode=Mode.CREATE_ONLY,
        )

        self.assertEqual(result.rows[0].action, "CREATE")
        self.assertTrue(result.rows[0].credential_expected)

    def test_create_only_skips_unchanged_existing_identity(self):
        result = self.plan(
            self.existing_student(first_name="Amara"),
            operation_mode=Mode.CREATE_ONLY,
        )

        self.assertEqual(result.rows[0].action, "SKIP")
        self.assertFalse(result.rows[0].credential_expected)

    def test_create_only_rejects_existing_profile_changes(self):
        result = self.plan(
            self.existing_student(last_name="Johnson"),
            operation_mode=Mode.CREATE_ONLY,
        )

        self.assertFalse(result.rows[0].is_valid)

        self.student.refresh_from_db()
        self.assertEqual(self.student.last_name, "Mensah")

    def test_update_only_rejects_missing_identity(self):
        result = self.plan(
            self.new_student(),
            operation_mode=Mode.UPDATE_ONLY,
        )

        self.assertFalse(result.rows[0].is_valid)

        self.assertIn(
            "student_id",
            result.rows[0].errors,
        )

    def test_update_only_accepts_valid_correction(self):
        result = self.plan(
            self.existing_student(nationality="Ghana"),
            operation_mode=Mode.UPDATE_ONLY,
        )

        row = result.rows[0]

        self.assertEqual(row.action, "UPDATE")

        self.assertEqual(
            row.profile_plan.changes["nationality"],
            {"before": "LR", "after": "GH"},
        )

    def test_update_only_rejects_creation_defaults(self):
        with self.assertRaises(ValidationError):
            self.plan(
                self.existing_student(),
                operation_mode=Mode.UPDATE_ONLY,
                defaults=self.ready_defaults(),
            )

    # ---------------------------------------------------------
    # DUPLICATE AND IDENTITY CONFLICTS
    # ---------------------------------------------------------

    def test_duplicate_ids_are_rejected_in_all_occurrences(self):
        result = self.plan(
            self.new_student("0000000002"),
            self.new_student("0000000003"),
            self.new_student(" 0000000002 "),
        )

        self.assertEqual(
            [row.is_valid for row in result.rows],
            [False, True, False],
        )

    def test_duplicate_email_comparison_is_case_insensitive(self):
        result = self.plan(
            self.new_student(
                "0000000002",
                account_email="shared@example.com",
            ),
            self.new_student(
                "0000000003",
                account_email="SHARED@example.com",
            ),
        )

        self.assertEqual(result.invalid_rows, 2)

        for row in result.rows:
            self.assertIn("account_email", row.errors)

    def test_existing_email_cannot_identify_another_student(self):
        result = self.plan(
            self.new_student(
                account_email=self.account.email,
            ),
        )

        self.assertFalse(result.rows[0].is_valid)

        self.assertIn(
            "account_email",
            result.rows[0].errors,
        )

    def test_cross_role_identifier_is_rejected(self):
        result = self.plan(
            self.new_student(self.staff.staff_id),
        )

        self.assertFalse(result.rows[0].is_valid)

        self.assertIn(
            "student_id",
            result.rows[0].errors,
        )

    def test_protected_fields_are_rejected(self):
        result = self.plan(
            self.existing_student(
                date_of_birth="2005-04-08",
            ),
        )

        self.assertFalse(result.rows[0].is_valid)

    def test_unknown_fields_are_rejected(self):
        result = self.plan(
            self.new_student(password="NotAnImportField"),
        )

        self.assertFalse(result.rows[0].is_valid)

    def test_identifiable_invalid_row_still_blocks_duplicate(self):
        result = self.plan(
            rows=[
                ImportRow(2, self.new_student()),
                ImportRow(
                    3,
                    self.new_student(),
                    error="Invalid source cell.",
                ),
            ],
        )

        self.assertEqual(result.invalid_rows, 2)

    # ---------------------------------------------------------
    # LEGACY ACCOUNT RECONCILIATION
    # ---------------------------------------------------------

    def test_unused_orphan_account_can_be_planned_without_repair(self):
        account = User.objects.create_student(
            email="legacy@example.com",
            date_of_birth=date(2004, 1, 1),
        )

        account.set_unusable_password()
        account.save(update_fields=["password"])

        original_password = account.password

        result = self.plan(
            self.new_student(account_email=account.email),
        )

        row = result.rows[0]

        self.assertTrue(row.is_valid, row.errors)
        self.assertTrue(row.credential_expected)

        self.assertEqual(
            row.creation_state["legacy_account"]["pk"],
            str(account.pk),
        )

        account.refresh_from_db()

        self.assertEqual(account.password, original_password)
        self.assertFalse(account.has_usable_password())
        self.assertFalse(Student.objects.filter(user=account).exists())

    def test_claimed_orphan_account_requires_individual_review(self):
        account = User.objects.create_student(
            email="claimed-orphan@example.com",
            date_of_birth=date(2004, 1, 1),
            password="ExistingPassword123!",
        )

        account.is_claimed = True
        account.save(update_fields=["is_claimed"])

        result = self.plan(
            self.new_student(account_email=account.email),
        )

        self.assertFalse(result.rows[0].is_valid)

    # ---------------------------------------------------------
    # COMBINED PROFILE AND ACADEMIC OPERATIONS
    # ---------------------------------------------------------

    def test_existing_student_can_receive_personal_and_academic_plan(
        self,
    ):
        result = self.plan(
            self.existing_student(
                last_name="Johnson",
                **self.academic_values(),
            ),
        )

        row = result.rows[0]

        self.assertTrue(row.is_valid, row.errors)
        self.assertEqual(row.action, "UPDATE")
        self.assertTrue(row.profile_plan.has_changes)

        self.assertEqual(
            row.academic_plan.enrollment_action,
            "CREATE",
        )

        self.assertEqual(
            row.academic_plan.campus_action,
            "CREATE",
        )

        self.assertEqual(
            row.profile_plan.expected_state,
            row.academic_plan.expected_state["student"],
        )

        self.assertFalse(row.credential_expected)

    def test_academic_only_roster_does_not_require_identity_details(self):
        result = self.plan(
            self.existing_student(**self.academic_values()),
            operation_mode=Mode.UPDATE_ONLY,
        )

        row = result.rows[0]

        self.assertTrue(row.is_valid, row.errors)
        self.assertFalse(row.profile_plan.has_changes)
        self.assertTrue(row.academic_plan.has_changes)

    def test_create_only_cannot_add_existing_student_academic_records(
        self,
    ):
        result = self.plan(
            self.existing_student(**self.academic_values()),
            operation_mode=Mode.CREATE_ONLY,
        )

        self.assertFalse(result.rows[0].is_valid)

    # ---------------------------------------------------------
    # DEFAULTS AND RESULTING ACCOMMODATION READINESS
    # ---------------------------------------------------------

    def test_defaults_apply_only_to_new_students(self):
        result = self.plan(
            self.new_student(building_id=self.building.pk),
            self.existing_student(),
            defaults=self.ready_defaults(),
            expected_check_in=self.check_in,
        )

        created, existing = result.rows

        self.assertTrue(created.readiness.ready)
        self.assertEqual(created.action, "CREATE")

        self.assertEqual(existing.action, "SKIP")
        self.assertFalse(existing.readiness.ready)
        self.assertFalse(existing.profile_plan.has_changes)
        self.assertIsNone(existing.academic_plan)

    def test_ready_creation_requires_all_housing_prerequisites(self):
        result = self.plan(
            self.new_student(),
            purpose=Purpose.ACCOMMODATION_READY,
            expected_check_in=self.check_in,
        )

        self.assertFalse(result.rows[0].is_valid)

    def test_ready_creation_accepts_valid_defaults(self):
        result = self.plan(
            self.new_student(building_id=self.building.pk),
            purpose=Purpose.ACCOMMODATION_READY,
            expected_check_in=self.check_in,
            defaults=self.ready_defaults(),
        )

        self.assertEqual(result.valid_rows, 1)
        self.assertEqual(result.ready_rows, 1)

    def test_readiness_includes_proposed_profile_and_campus_changes(
        self,
    ):
        result = self.plan(
            self.existing_student(
                admission_status="ACCEPTED",
                eligibility_status="ELIGIBLE",
                building_id=self.building.pk,
                **self.academic_values(),
            ),
            purpose=Purpose.ACCOMMODATION_READY,
            expected_check_in=self.check_in,
        )

        row = result.rows[0]

        self.assertTrue(row.is_valid, row.errors)
        self.assertTrue(row.readiness.ready)
        self.assertEqual(result.ready_rows, 1)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.PENDING,
        )

    def test_readiness_can_use_existing_academic_placement(self):
        CampusAssignmentService.assign_student(
            actor=self.admin,
            student=self.student,
            campus=self.campus,
            academic_year=self.year,
            start_date=self.start_date,
            building=self.building,
            reason="Reviewed import fixture",
        )

        result = self.plan(
            self.existing_student(
                admission_status="ACCEPTED",
                eligibility_status="ELIGIBLE",
            ),
            purpose=Purpose.ACCOMMODATION_READY,
            expected_check_in=self.check_in,
        )

        row = result.rows[0]

        self.assertTrue(row.is_valid, row.errors)
        self.assertTrue(row.readiness.ready)
        self.assertIsNone(row.academic_plan)

    def test_cross_year_campus_and_building_repeat_is_ready(self):
        original_year = AcademicYear.objects.create(
            name="Original intake", start_date=self.year.start_date - timedelta(days=365),
            end_date=self.year.start_date - timedelta(days=1), is_active=True,
        )
        placement = CampusAssignmentService.assign_student(
            actor=self.admin, student=self.student, campus=self.campus,
            academic_year=original_year, start_date=original_year.start_date,
            building=self.building, reason="Original authorization",
        )
        AcademicYear.objects.filter(pk=original_year.pk).update(is_active=False)
        row = self.plan(
            self.existing_student(
                academic_year=self.year.name, campus_id=self.campus.pk, building_id=self.building.pk,
                campus_start_date=self.start_date.isoformat(), admission_status="ACCEPTED",
                eligibility_status="ELIGIBLE",
            ),
            purpose=Purpose.ACCOMMODATION_READY, expected_check_in=self.check_in,
        ).rows[0]
        self.assertTrue(row.is_valid, row.errors)
        self.assertTrue(row.readiness.ready)
        self.assertEqual(row.academic_plan.campus_action, "SKIP")
        self.assertEqual(row.readiness_state["placement"]["pk"], str(placement.pk))
        self.assertEqual(row.readiness_state["building"]["pk"], str(self.building.pk))

    def test_future_building_cannot_supply_readiness_before_start(self):
        CampusAssignmentService.assign_student(
            actor=self.admin, student=self.student, campus=self.campus,
            academic_year=self.year, start_date=self.year.start_date,
        )
        row = self.plan(
            self.existing_student(
                academic_year=self.year.name, campus_id=self.campus.pk, building_id=self.building.pk,
                campus_start_date=(self.check_in + timedelta(days=1)).isoformat(),
                admission_status="ACCEPTED", eligibility_status="ELIGIBLE",
            ),
            purpose=Purpose.ACCOMMODATION_READY, expected_check_in=self.check_in,
        ).rows[0]
        self.assertEqual(row.academic_plan.campus_action, "AUTHORIZE_BUILDING")
        self.assertIn("building_id", row.errors)

    def test_existing_current_building_without_check_in_has_unknown_readiness(self):
        CampusAssignmentService.assign_student(
            actor=self.admin, student=self.student, campus=self.campus,
            academic_year=self.year, start_date=self.year.start_date,
            building=self.building, reason="Current building",
        )
        row = self.plan(self.existing_student(
            admission_status="ACCEPTED", eligibility_status="ELIGIBLE",
        )).rows[0]
        self.assertTrue(row.is_valid, row.errors)
        self.assertIsNone(row.readiness.ready)
        self.assertEqual(row.readiness_state["building"]["pk"], str(self.building.pk))

    def test_identity_only_rejects_incompatible_explicit_building(self):
        row = self.plan(self.existing_student(
            nationality="CN", building_id=self.building.pk, **self.academic_values(),
        )).rows[0]
        self.assertIn("building_id", row.errors)

    def test_restricted_account_blocks_ready_onboarding(self):
        User.objects.filter(pk=self.account.pk).update(
            is_active=False,
            accountStatus=User.AccountStatus.LOCKED,
        )

        result = self.plan(
            self.existing_student(
                admission_status="ACCEPTED",
                eligibility_status="ELIGIBLE",
                building_id=self.building.pk,
                **self.academic_values(),
            ),
            purpose=Purpose.ACCOMMODATION_READY,
            expected_check_in=self.check_in,
        )

        self.assertFalse(result.rows[0].is_valid)

        self.assertIn(
            "account",
            result.rows[0].errors,
        )

    def test_invalid_check_in_configuration_is_rejected(self):
        with self.assertRaises(
            (ValidationError, DjangoValidationError),
        ):
            self.plan(
                self.existing_student(),
                expected_check_in="invalid-date",
            )

    # ---------------------------------------------------------
    # STAFF IMPORTS
    # ---------------------------------------------------------

    def new_staff(self, identifier, role):
        return {
            "staff_id": identifier,
            "first_name": "James",
            "last_name": "Johnson",
            "date_of_birth": "1990-01-01",
            "gender": "M",
            "building_id": self.building.pk,
            "role": role,
        }

    def test_competing_manager_appointments_are_all_rejected(self):
        result = self.plan(
            self.new_staff(
                "STAFF002",
                Staff.Role.BUILDING_MANAGER,
            ),
            self.new_staff(
                "STAFF003",
                Staff.Role.BUILDING_MANAGER,
            ),
            self.new_staff(
                "STAFF004",
                Staff.Role.BUILDING_STAFF,
            ),
            kind="staff",
        )

        self.assertEqual(
            [row.is_valid for row in result.rows],
            [False, False, True],
        )

        self.assertEqual(
            result.count_action("CREATE"),
            1,
        )

    def test_existing_manager_prevents_another_manager_creation(self):
        self.staff.role = Staff.Role.BUILDING_MANAGER
        self.staff.save(update_fields=["role"])

        result = self.plan(
            self.new_staff(
                "STAFF002",
                Staff.Role.BUILDING_MANAGER,
            ),
            kind="staff",
        )

        self.assertFalse(result.rows[0].is_valid)
        self.assertIn("role", result.rows[0].errors)

    def test_existing_staff_can_be_corrected(self):
        result = self.plan(
            {
                "staff_id": self.staff.staff_id,
                "first_name": "Samuel",
            },
            kind="staff",
        )

        self.assertEqual(result.rows[0].action, "UPDATE")
        self.assertFalse(result.rows[0].credential_expected)

    # ---------------------------------------------------------
    # AUTHORIZATION AND READ-ONLY GUARANTEES
    # ---------------------------------------------------------

    def test_non_admin_cannot_plan_imports(self):
        with self.assertRaises(PermissionDenied):
            self.plan(
                self.new_student(),
                actor=self.account,
            )

    def test_revoked_administrator_cannot_plan_imports(self):
        User.objects.filter(pk=self.admin.pk).update(
            is_active=False,
            accountStatus=User.AccountStatus.LOCKED,
        )

        with self.assertRaises(PermissionDenied):
            self.plan(self.new_student())

    def test_unified_planning_performs_no_database_writes(self):
        models = (
            User,
            Student,
            Staff,
            StudentEnrollment,
            StudentAssignCampus,
        )

        before = {
            model: model.objects.count()
            for model in models
        }

        with CaptureQueriesContext(connection) as queries:
            result = self.plan(
                self.new_student(),
                self.existing_student(
                    first_name="Samuel",
                    **self.academic_values(),
                ),
            )

        self.assertEqual(result.valid_rows, 2)

        for query in queries.captured_queries:
            sql = query["sql"].lstrip().upper()

            self.assertFalse(
                sql.startswith(("INSERT", "UPDATE", "DELETE")),
            )

        after = {
            model: model.objects.count()
            for model in models
        }

        self.assertEqual(before, after)

    def test_duplicate_source_row_numbers_are_rejected(self):
        with self.assertRaises(ValidationError):
            self.plan(
                rows=[
                    ImportRow(2, self.new_student("0000000002")),
                    ImportRow(2, self.new_student("0000000003")),
                ],
            )

