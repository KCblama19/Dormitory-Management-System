
"""Tests for batch defaults and read-only accommodation preparation."""

from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.core.exceptions import PermissionDenied
from apps.core.models.gender_model import Gender

from apps.profiles.bulk_import.defaults import (
    apply_creation_defaults,
    validate_batch_defaults,
)
from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.preparation import (
    prepare_creation_rows,
)
from apps.profiles.bulk_import.tabular import ImportRow

from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.models.building_placement import (
    StudentBuildingPlacement,
)
from apps.university.models import University


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class ProfileImportPreparationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="import-preparation@example.com",
            password="ImportPreparationPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = cls.create_campus(
            university,
            "MAIN",
            "Main Campus",
        )

        cls.other_campus = cls.create_campus(
            university,
            "NORTH",
            "North Campus",
        )

        # Relative dates keep the tests valid as time advances.
        today = timezone.now().date()

        cls.expected_check_in = today + timedelta(days=30)
        cls.placement_start = today + timedelta(days=10)

        cls.year = AcademicYear.objects.create(
            name="Upcoming year",
            start_date=today - timedelta(days=30),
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

    @staticmethod
    def create_campus(university, code, name):
        return Campus.objects.create(
            university=university,
            code=code,
            name=name,
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

    def student_values(self, **overrides):
        """Return an explicitly prepared student import row."""
        values = {
            "student_id": "0000000001",
            "first_name": "Amara",
            "last_name": "Mensah",
            "date_of_birth": "2003-04-08",
            "gender": "Male",
            "nationality": "Liberia",
            "building_id": self.building.pk,
        }

        values.update(overrides)

        return values

    def staff_values(self, **overrides):
        values = {
            "staff_id": "STAFF001",
            "first_name": "James",
            "last_name": "Johnson",
            "date_of_birth": "1990-01-01",
            "gender": "M",
        }

        values.update(overrides)

        return values

    def ready_defaults(self, **overrides):
        defaults = {
            "academic_year": self.year.name,
            "campus_id": self.campus.pk,
            "campus_start_date": (
                self.placement_start.isoformat()
            ),
            "admission_status": (
                Student.AdmissionStatus.ACCEPTED
            ),
            "eligibility_status": (
                Student.EligibilityStatus.ELIGIBLE
            ),
        }

        defaults.update(overrides)

        return defaults

    def prepare(
        self,
        *,
        values=None,
        defaults=None,
        purpose=ImportBatch.OnboardingPurpose.ACCOMMODATION_READY,
        **overrides,
    ):
        options = {
            "actor": self.admin,
            "kind": "students",
            "rows": [
                ImportRow(
                    number=2,
                    values=(
                        self.student_values()
                        if values is None
                        else values
                    ),
                ),
            ],
            "defaults": (
                self.ready_defaults()
                if defaults is None
                else defaults
            ),
            "purpose": purpose,
            "expected_check_in": self.expected_check_in,
        }

        options.update(overrides)

        return prepare_creation_rows(**options)[0]

    # =========================================================
    # DEFAULT VALIDATION AND PRECEDENCE
    # =========================================================

    def test_defaults_are_normalized_for_persistence(self):
        defaults = validate_batch_defaults(
            "students",
            self.ready_defaults(
                campus_start_date=self.placement_start,
            ),
        )

        self.assertEqual(
            defaults["campus_id"],
            self.campus.pk,
        )

        self.assertEqual(
            defaults["academic_year"],
            self.year.name,
        )

        self.assertEqual(
            defaults["campus_start_date"],
            self.placement_start.isoformat(),
        )

    def test_personal_identity_cannot_be_a_batch_default(self):
        with self.assertRaises(ValidationError):
            validate_batch_defaults(
                "students",
                {"student_id": "0000000001"},
            )

    def test_actual_arrival_cannot_be_a_batch_default(self):
        with self.assertRaises(ValidationError):
            validate_batch_defaults(
                "students",
                {
                    "campus_arrival_date":
                        "2025-09-01T09:30:00",
                },
            )

    def test_invalid_default_is_rejected_before_row_validation(self):
        with self.assertRaises(ValidationError):
            self.prepare(
                defaults=self.ready_defaults(
                    campus_id=99999999,
                ),
            )

    def test_numeric_date_default_is_rejected(self):
        with self.assertRaises(ValidationError):
            validate_batch_defaults(
                "students",
                {"campus_start_date": 12345},
            )

    def test_explicit_campus_overrides_default_campus(self):
        """
        An explicitly supplied campus takes precedence over the
        batch default, with a matching building authorization.
        """
        other_building = Building.objects.create(
            campus=self.other_campus,
            building_number="2",
            name="North Residence",
            code="NORTH-RES",
            student_population=(
                self.building.student_population
            ),
            gender_policy=self.building.gender_policy,
            max_floors=1,
            default_bed_configuration=(
                self.building.default_bed_configuration
            ),
        )

        prepared = self.prepare(
            values=self.student_values(
                campus_code="NORTH",
                building_id=other_building.pk,
            ),
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertEqual(
            prepared.cleaned_data["campus_id"],
            self.other_campus,
        )

        self.assertEqual(
            prepared.cleaned_data["building_id"],
            other_building,
        )

        self.assertTrue(prepared.readiness.ready)

    def test_default_building_requires_its_own_campus(self):
        values = self.student_values()
        values.pop("building_id")
        defaults = self.ready_defaults(building_id=self.building.pk)
        prepared = self.prepare(values=values, defaults=defaults)
        self.assertTrue(prepared.is_valid, prepared.errors)
        self.assertEqual(prepared.cleaned_data["building_id"], self.building)

        prepared = self.prepare(values={**values, "campus": "NORTH"}, defaults=defaults)
        self.assertFalse(prepared.is_valid)
        self.assertIn("default building belongs to another campus", str(prepared.errors))

        prepared = self.prepare(
            values={**values, "campus": "NORTH"}, defaults=defaults,
            purpose=ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
        )
        self.assertTrue(prepared.is_valid, prepared.errors)
        self.assertEqual(prepared.cleaned_data["campus_id"], self.other_campus)
        self.assertIsNone(prepared.cleaned_data["building_id"])

    def test_invalid_explicit_campus_does_not_use_default(self):
        prepared = self.prepare(
            values=self.student_values(
                campus_code="UNKNOWN",
            ),
        )

        self.assertFalse(prepared.is_valid)
        self.assertTrue(prepared.errors)

    def test_explicit_admission_status_overrides_default(self):
        prepared = self.prepare(
            values=self.student_values(
                admission_status="PENDING",
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "admission_status",
            prepared.errors,
        )

    def test_blank_source_value_receives_default(self):
        prepared = self.prepare(
            values=self.student_values(
                admission_status="  ",
            ),
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertEqual(
            prepared.cleaned_data["admission_status"],
            Student.AdmissionStatus.ACCEPTED,
        )

    def test_defaults_do_not_mutate_original_source(self):
        values = self.student_values()

        original = values.copy()

        apply_creation_defaults(
            "students",
            values,
            self.ready_defaults(),
        )

        self.assertEqual(values, original)

    def test_enrollment_defaults_are_not_applied_without_program(self):
        prepared = self.prepare(
            defaults=self.ready_defaults(
                enrollment_start_date=(
                    self.placement_start.isoformat()
                ),
                year_of_study=1,
            ),
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertIsNone(
            prepared.cleaned_data["enrollment_start_date"],
        )

        self.assertIsNone(
            prepared.cleaned_data["year_of_study"],
        )

    # =========================================================
    # ACCOMMODATION READINESS
    # =========================================================

    def test_student_can_be_ready_without_academic_enrollment(self):
        prepared = self.prepare()

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertIs(
            prepared.readiness.ready,
            True,
        )

        self.assertIsNone(
            prepared.cleaned_data["program_code"],
        )

    def test_future_noncurrent_academic_year_is_supported(self):
        self.assertFalse(self.year.is_current)

        prepared = self.prepare()

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertTrue(
            prepared.readiness.ready,
        )

    def test_pending_eligibility_blocks_ready_onboarding(self):
        prepared = self.prepare(
            values=self.student_values(
                eligibility_status="PENDING",
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "eligibility_status",
            prepared.errors,
        )

    def test_missing_campus_blocks_ready_onboarding(self):
        """Accommodation-ready imports require a campus placement."""
        prepared = self.prepare(
            values=self.student_values(building_id=""),
            defaults={
                "admission_status": "ACCEPTED",
                "eligibility_status": "ELIGIBLE",
            },
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn("campus_id", prepared.errors)
        self.assertIn("building_id", prepared.errors)

    def test_check_in_can_occur_after_original_academic_year(self):
        """
        Institutional placements continue beyond the original
        academic year until explicitly ended.
        """
        prepared = self.prepare(
            expected_check_in=(
                self.year.end_date + timedelta(days=1)
            ),
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertTrue(prepared.readiness.ready)

        self.assertEqual(
            prepared.cleaned_data["academic_year"],
            self.year,
        )

        self.assertEqual(
            prepared.cleaned_data["building_id"],
            self.building,
        )

    def test_placement_must_start_before_or_on_check_in(self):
        prepared = self.prepare(
            defaults=self.ready_defaults(
                campus_start_date=(
                    self.expected_check_in
                    + timedelta(days=1)
                ).isoformat(),
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "campus_start_date",
            prepared.errors,
        )

    def test_check_in_equal_to_placement_start_is_valid(self):
        prepared = self.prepare(
            defaults=self.ready_defaults(
                campus_start_date=(
                    self.expected_check_in.isoformat()
                ),
            ),
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

    def test_past_check_in_is_rejected(self):
        prepared = self.prepare(
            expected_check_in=(
                timezone.now().date() - timedelta(days=2)
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "expected_check_in",
            prepared.errors,
        )

    def test_ready_mode_requires_target_check_in_date(self):
        with self.assertRaises(ValidationError):
            self.prepare(
                expected_check_in=None,
            )

    def test_identity_only_mode_permits_missing_housing_requirements(
        self,
    ):
        """
        Identity provisioning may proceed without institutional
        housing authorization or approved housing eligibility.
        """
        prepared = self.prepare(
            values=self.student_values(building_id=""),
            defaults={},
            purpose=ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            expected_check_in=None,
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertIs(
            prepared.readiness.ready,
            False,
        )

        self.assertTrue(prepared.warnings)

        self.assertEqual(
            prepared.cleaned_data["admission_status"],
            Student.AdmissionStatus.ACCEPTED,
        )

        self.assertEqual(
            prepared.cleaned_data["eligibility_status"],
            Student.EligibilityStatus.PENDING,
        )

        self.assertIsNone(
            prepared.cleaned_data["campus_id"],
        )

        self.assertIsNone(
            prepared.cleaned_data["building_id"],
        )

        self.assertIn(
            "building_id",
            prepared.readiness.blockers,
        )

    def test_complete_data_without_target_date_is_not_fully_assessed(
        self,
    ):
        prepared = self.prepare(
            purpose=ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            expected_check_in=None,
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertIsNone(
            prepared.readiness.ready,
        )

    # =========================================================
    # ACADEMIC AND SOURCE VALIDATION
    # =========================================================

    def test_language_program_rejects_year_of_study(self):
        prepared = self.prepare(
            defaults=self.ready_defaults(
                program_code=self.program.code,
                enrollment_start_date=(
                    self.placement_start.isoformat()
                ),
                year_of_study=1,
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "year_of_study",
            prepared.errors,
        )

    def test_graduation_date_must_follow_enrollment_start(self):
        prepared = self.prepare(
            defaults=self.ready_defaults(
                program_code=self.program.code,
                enrollment_start_date=(
                    self.placement_start.isoformat()
                ),
                expected_graduation_date=(
                    self.placement_start.isoformat()
                ),
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "expected_graduation_date",
            prepared.errors,
        )

    def test_malformed_date_does_not_crash_preparation(self):
        prepared = self.prepare(
            values=self.student_values(
                date_of_birth=12345,
            ),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "date_of_birth",
            prepared.errors,
        )

    def test_all_duplicate_identifiers_are_rejected(self):
        results = prepare_creation_rows(
            actor=self.admin,
            kind="students",
            rows=[
                ImportRow(2, self.student_values()),
                ImportRow(3, self.student_values()),
            ],
            defaults=self.ready_defaults(),
            purpose=(
                ImportBatch.OnboardingPurpose.ACCOMMODATION_READY
            ),
            expected_check_in=self.expected_check_in,
        )

        self.assertTrue(
            all(not row.is_valid for row in results),
        )

        self.assertTrue(
            all(
                "student_id" in row.errors
                for row in results
            ),
        )

    # =========================================================
    # STAFF PREPARATION
    # =========================================================

    def test_staff_can_receive_default_building_and_role(self):
        prepared = self.prepare(
            kind="staff",
            rows=[
                ImportRow(
                    2,
                    self.staff_values(),
                ),
            ],
            defaults={
                "building_id": self.building.pk,
            },
            purpose=ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            expected_check_in=None,
        )

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        self.assertEqual(
            prepared.cleaned_data["building_id"],
            self.building,
        )

        self.assertEqual(
            prepared.cleaned_data["role"],
            Staff.Role.BUILDING_STAFF,
        )

    def test_staff_cannot_use_accommodation_ready_mode(self):
        with self.assertRaises(ValidationError):
            self.prepare(
                kind="staff",
                rows=[
                    ImportRow(
                        2,
                        self.staff_values(),
                    ),
                ],
                defaults={
                    "building_id": self.building.pk,
                },
            )

    def test_inactive_default_building_is_rejected(self):
        Building.objects.filter(
            pk=self.building.pk,
        ).update(is_active=False)

        with self.assertRaises(ValidationError):
            validate_batch_defaults(
                "staff",
                {
                    "building_id": self.building.pk,
                },
            )

    # =========================================================
    # AUTHORIZATION AND READ-ONLY SAFETY
    # =========================================================

    def test_non_admin_cannot_prepare_import(self):
        student_account = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        with self.assertRaises(PermissionDenied):
            self.prepare(actor=student_account)

    def test_preparation_does_not_write_institutional_records(self):
        models = (
            User,
            Student,
            Staff,
            StudentEnrollment,
            StudentAssignCampus,
            StudentBuildingPlacement,
        )

        before = {
            model: model.objects.count()
            for model in models
        }

        with CaptureQueriesContext(connection) as queries:
            prepared = self.prepare()

        self.assertTrue(
            prepared.is_valid,
            prepared.errors,
        )

        for query in queries.captured_queries:
            sql = query["sql"].lstrip().upper()

            self.assertFalse(
                sql.startswith((
                    "INSERT",
                    "UPDATE",
                    "DELETE",
                )),
                "Preparation must not modify the database.",
            )

        after = {
            model: model.objects.count()
            for model in models
        }

        self.assertEqual(before, after)

    # =========================================================
    # PERSISTENT BATCH CONFIGURATION
    # =========================================================

    def test_combined_operation_mode_is_available(self):
        batch = ImportBatch.objects.create(
            created_by=self.admin,
            kind=ImportBatch.Kind.STUDENTS,
            operation_mode=(
                ImportBatch.OperationMode.CREATE_AND_UPDATE
            ),
        )

        batch.refresh_from_db()

        self.assertEqual(
            batch.operation_mode,
            ImportBatch.OperationMode.CREATE_AND_UPDATE,
        )

    def test_database_rejects_staff_accommodation_ready_purpose(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImportBatch.objects.create(
                    created_by=self.admin,
                    kind=ImportBatch.Kind.STAFF,
                    onboarding_purpose=(
                        ImportBatch.OnboardingPurpose
                        .ACCOMMODATION_READY
                    ),
                )

    def test_database_rejects_incomplete_confirmation_metadata(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImportBatch.objects.create(
                    created_by=self.admin,
                    confirmed_by=self.admin,
                    kind=ImportBatch.Kind.STUDENTS,
                    confirmed_at=timezone.now(),
                    confirmed_revision=None,
                )

    def test_missing_building_blocks_ready_onboarding(self):
        """
        An effective campus placement must not implicitly
        authorize a building.
        """
        prepared = self.prepare(
            values=self.student_values(building_id=""),
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "building_id",
            prepared.errors,
        )

        self.assertNotIn(
            "campus_id",
            prepared.errors,
        )

        self.assertFalse(prepared.readiness.ready)

    def test_incompatible_building_population_blocks_preparation(self):
        """
        Import preview must reject a building whose population
        policy does not match the student's nationality.
        """
        self.building.student_population = (
            Building.StudentPopulation.CHINESE
        )

        self.building.save(
            update_fields=[
                "student_population",
                "updated_at",
            ],
        )

        prepared = self.prepare()

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "building_id",
            prepared.errors,
        )

        self.assertIn(
            "The student does not match the "
            "building's population policy.",
            prepared.errors["building_id"],
        )


    def test_incompatible_building_gender_blocks_preparation(self):
        """
        Building gender restrictions must be evaluated before
        an administrator confirms the import.
        """
        self.building.gender_policy = (
            Building.GenderPolicy.FEMALE_ONLY
        )

        self.building.save(
            update_fields=[
                "gender_policy",
                "updated_at",
            ],
        )

        prepared = self.prepare()

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "building_id",
            prepared.errors,
        )

        self.assertIn(
            "The student does not match the "
            "building's gender policy.",
            prepared.errors["building_id"],
        )

    def test_identity_only_import_rejects_invalid_building(self):
        """
        Identity-only onboarding may omit a building, but it
        cannot persist an explicitly incompatible authorization.
        """
        self.building.gender_policy = (
            Building.GenderPolicy.FEMALE_ONLY
        )

        self.building.save(
            update_fields=[
                "gender_policy",
                "updated_at",
            ],
        )

        prepared = self.prepare(
            purpose=ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
            expected_check_in=None,
        )

        self.assertFalse(prepared.is_valid)

        self.assertIn(
            "building_id",
            prepared.errors,
        )

        self.assertIn(
            "The student does not match the "
            "building's gender policy.",
            prepared.errors["building_id"],
        )
