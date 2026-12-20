
"""Regression tests for transactional academic roster additions."""

from dataclasses import replace
from datetime import date, datetime
from datetime import timezone as datetime_timezone
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import User
from apps.accommodations.models import Campus

from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender

from apps.profiles.bulk_import.academic_updates import (
    apply_academic_update,
    plan_academic_update,
)
from apps.profiles.bulk_import.tabular import ImportRow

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
from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)

from apps.university.models import University


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class ProfileImportAcademicUpdateTests(TestCase):
    """Verify academic planning, execution and historical integrity."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="academic-update@example.com",
            password="AcademicUpdatePassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.account = User.objects.create_student(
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
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        )

        cls.university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = cls.create_campus(
            "MAIN",
            "Main Campus",
        )

        cls.other_campus = cls.create_campus(
            "NORTH",
            "North Campus",
        )

        cls.previous_year = AcademicYear.objects.create(
            name="2024/2025",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 8, 31),
            is_active=False,
            is_current=False,
        )

        cls.year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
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

        cls.other_program = Program.objects.create(
            code="LANG-EN",
            name="English Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=(
                Program.InstructionLanguage.ENGLISH
            ),
        )

    @classmethod
    def create_campus(cls, code, name):
        return Campus.objects.create(
            university=cls.university,
            code=code,
            name=name,
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

    def enrollment_values(self, **overrides):
        values = {
            "student_id": self.student.student_id,
            "academic_year": self.year.name,
            "program_code": self.program.code,
            "enrollment_start_date": "2025-09-01",
        }

        values.update(overrides)
        return values

    def campus_values(self, **overrides):
        values = {
            "student_id": self.student.student_id,
            "academic_year": self.year.name,
            "campus_code": self.campus.code,
            "campus_start_date": "2025-09-01",
        }

        values.update(overrides)
        return values

    def combined_values(self, **overrides):
        values = {
            **self.enrollment_values(),
            **self.campus_values(),
        }

        values.update(overrides)
        return values

    def plan(self, values):
        return plan_academic_update(
            actor=self.admin,
            row=ImportRow(2, values),
        )

    def execute(self, plan):
        return apply_academic_update(
            actor=self.admin,
            plan=plan,
        )

    def create_enrollment(self, **overrides):
        values = {
            "actor": self.admin,
            "student": self.student,
            "program": self.program,
            "academic_year": self.year,
            "start_date": date(2025, 9, 1),
        }

        values.update(overrides)

        return EnrollmentService.create_enrollment(**values)

    def create_placement(self, **overrides):
        values = {
            "actor": self.admin,
            "student": self.student,
            "campus": self.campus,
            "academic_year": self.year,
            "start_date": date(2025, 9, 1),
        }

        values.update(overrides)

        return CampusAssignmentService.assign_student(**values)

    # ---------------------------------------------------------
    # READ-ONLY PLANNING
    # ---------------------------------------------------------

    def test_plan_performs_no_database_writes(self):
        with CaptureQueriesContext(connection) as queries:
            plan = self.plan(
                self.combined_values(),
            )

        self.assertEqual(plan.enrollment_action, "CREATE")
        self.assertEqual(plan.campus_action, "CREATE")

        for query in queries.captured_queries:
            sql = query["sql"].lstrip().upper()

            self.assertFalse(
                sql.startswith(("INSERT", "UPDATE", "DELETE")),
            )

        self.assertFalse(self.student.enrollments.exists())

        self.assertFalse(
            self.student.campus_assignments.exists(),
        )

    def test_academic_plan_rejects_personal_profile_fields(self):
        with self.assertRaises(ValidationError):
            self.plan(
                self.enrollment_values(
                    first_name="Unauthorized correction",
                ),
            )

    def test_academic_plan_requires_existing_student(self):
        with self.assertRaises(ValidationError):
            self.plan(
                self.enrollment_values(
                    student_id="9999999999",
                ),
            )

    def test_invalid_numeric_date_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.plan(
                self.enrollment_values(
                    enrollment_start_date=12345,
                ),
            )

    # ---------------------------------------------------------
    # NEW ACADEMIC RECORDS
    # ---------------------------------------------------------

    def test_enrollment_only_is_created(self):
        plan = self.plan(
            self.enrollment_values(),
        )

        self.assertEqual(plan.enrollment_action, "CREATE")
        self.assertEqual(plan.campus_action, "")

        self.execute(plan)

        enrollment = self.student.enrollments.get()

        self.assertEqual(enrollment.program, self.program)
        self.assertEqual(enrollment.academic_year, self.year)
        self.assertTrue(enrollment.is_primary)

        self.assertFalse(
            self.student.campus_assignments.exists(),
        )

    def test_campus_only_is_created(self):
        plan = self.plan(
            self.campus_values(),
        )

        self.execute(plan)

        placement = self.student.campus_assignments.get()

        self.assertEqual(placement.campus, self.campus)
        self.assertEqual(placement.academic_year, self.year)

        self.assertFalse(
            self.student.enrollments.exists(),
        )

    def test_unclassified_campus_only_update_preserves_profile_and_account(self):
        before_student = Student.objects.values().get(pk=self.student.pk)
        before_account = User.objects.values().get(pk=self.account.pk)
        values = self.campus_values()
        values.pop("academic_year")
        plan = self.plan(values)
        self.assertIsNone(plan.academic_year_pk)
        self.execute(plan)
        self.assertIsNone(self.student.campus_assignments.get().academic_year_id)
        self.assertFalse(self.student.enrollments.exists())
        self.assertEqual(Student.objects.values().get(pk=self.student.pk), before_student)
        self.assertEqual(User.objects.values().get(pk=self.account.pk), before_account)

    def test_combined_import_creates_both_records(self):
        original_profile = Student.objects.values().get(
            pk=self.student.pk,
        )

        original_account = User.objects.values().get(
            pk=self.account.pk,
        )

        plan = self.plan(
            self.combined_values(),
        )

        self.execute(plan)

        self.assertEqual(self.student.enrollments.count(), 1)

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

        # Academic additions must not rewrite identity information,
        # profile lifecycle state or account credentials.
        self.assertEqual(
            Student.objects.values().get(pk=self.student.pk),
            original_profile,
        )

        self.assertEqual(
            User.objects.values().get(pk=self.account.pk),
            original_account,
        )

    def test_arrival_uses_campus_local_timezone(self):
        plan = self.plan(
            self.campus_values(
                campus_arrival_date="2025-09-02T09:15:29",
            ),
        )

        self.execute(plan)

        placement = self.student.campus_assignments.get()

        self.assertEqual(
            placement.campus_arrival_date,
            datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

    # ---------------------------------------------------------
    # ACADEMIC PROGRESSION
    # ---------------------------------------------------------

    def test_progression_preserves_previous_enrollment(self):
        previous = self.create_enrollment(
            academic_year=self.previous_year,
            start_date=date(2024, 9, 1),
        )

        before = StudentEnrollment.objects.values().get(
            pk=previous.pk,
        )

        plan = self.plan(
            self.enrollment_values(),
        )

        self.assertEqual(plan.enrollment_action, "PROGRESS")

        self.assertEqual(
            plan.progression_source_pk,
            previous.pk,
        )

        self.execute(plan)

        self.assertEqual(self.student.enrollments.count(), 1)
        previous.refresh_from_db()
        self.assertEqual(previous.start_date, before["start_date"])
        self.assertEqual(previous.academic_year, self.previous_year)
        progress = previous.progressions.get()
        self.assertEqual(progress.previous_year_of_study, before["year_of_study"])
        self.assertEqual(progress.academic_year, self.year)
        self.assertEqual(self.plan(self.enrollment_values()).enrollment_action, "SKIP")

    def test_completed_enrollment_can_be_progression_source(self):
        previous = self.create_enrollment(
            academic_year=self.previous_year,
            start_date=date(2024, 9, 1),
        )

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=previous,
            end_date=date(2025, 7, 1),
        )

        plan = self.plan(
            self.enrollment_values(),
        )

        self.assertEqual(plan.enrollment_action, "PROGRESS")

        self.assertEqual(
            plan.progression_source_pk,
            previous.pk,
        )

    def test_new_year_preserves_previous_campus_placement(self):
        AcademicYear.objects.filter(
            pk=self.previous_year.pk,
        ).update(is_active=True)

        self.previous_year.refresh_from_db()

        previous = self.create_placement(
            academic_year=self.previous_year,
            start_date=date(2024, 9, 1),
        )

        before = StudentAssignCampus.objects.values().get(
            pk=previous.pk,
        )

        plan = self.plan(
            self.campus_values(),
        )

        self.execute(plan)

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

        self.assertEqual(
            StudentAssignCampus.objects.values().get(
                pk=previous.pk,
            ),
            before,
        )

    # ---------------------------------------------------------
    # IDEMPOTENT REIMPORTS AND CONFLICTS
    # ---------------------------------------------------------

    def test_matching_enrollment_and_placement_are_skipped(self):
        enrollment = self.create_enrollment()
        placement = self.create_placement()

        enrollment_version = enrollment.updated_at
        placement_version = placement.updated_at

        plan = self.plan(
            self.combined_values(),
        )

        self.assertEqual(plan.enrollment_action, "SKIP")
        self.assertEqual(plan.campus_action, "SKIP")
        self.assertFalse(plan.has_changes)

        self.execute(plan)

        enrollment.refresh_from_db()
        placement.refresh_from_db()

        self.assertEqual(
            enrollment.updated_at,
            enrollment_version,
        )

        self.assertEqual(
            placement.updated_at,
            placement_version,
        )

    def test_existing_enrollment_can_be_skipped_while_campus_is_added(
        self,
    ):
        self.create_enrollment()

        plan = self.plan(
            self.combined_values(),
        )

        self.assertEqual(plan.enrollment_action, "SKIP")
        self.assertEqual(plan.campus_action, "CREATE")
        self.assertTrue(plan.has_changes)

        self.execute(plan)

        self.assertEqual(self.student.enrollments.count(), 1)

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

    def test_blank_graduation_date_preserves_existing_value(self):
        enrollment = self.create_enrollment(
            expected_graduation_date=date(2026, 6, 30),
        )

        plan = self.plan(
            self.enrollment_values(
                expected_graduation_date="",
            ),
        )

        self.assertEqual(plan.enrollment_action, "SKIP")

        self.execute(plan)

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.expected_graduation_date,
            date(2026, 6, 30),
        )

    def test_different_primary_program_is_rejected(self):
        self.create_enrollment()

        with self.assertRaises(ValidationError) as error:
            self.plan(
                self.enrollment_values(
                    program_code=self.other_program.code,
                ),
            )

        self.assertIn(
            "program_code",
            error.exception.message,
        )

    def test_existing_enrollment_date_cannot_be_overwritten(self):
        self.create_enrollment()

        with self.assertRaises(ValidationError):
            self.plan(
                self.enrollment_values(
                    enrollment_start_date="2025-09-05",
                ),
            )

    def test_closed_enrollment_cannot_be_recreated_implicitly(self):
        enrollment = self.create_enrollment()

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2026, 6, 30),
        )

        with self.assertRaises(ValidationError):
            self.plan(
                self.enrollment_values(),
            )

    def test_existing_campus_cannot_be_transferred_implicitly(self):
        placement = self.create_placement()

        with self.assertRaises(ValidationError) as error:
            self.plan(
                self.campus_values(
                    campus_code=self.other_campus.code,
                ),
            )

        self.assertIn(
            "campus_id",
            error.exception.message,
        )

        placement.refresh_from_db()

        self.assertEqual(placement.campus, self.campus)

    def test_existing_arrival_requires_correction_workflow(self):
        self.create_placement()

        with self.assertRaises(ValidationError) as error:
            self.plan(
                self.campus_values(
                    campus_arrival_date="2025-09-02T09:30:00",
                ),
            )

        self.assertIn(
            "campus_arrival_date",
            error.exception.message,
        )

    def test_ended_placement_cannot_be_recreated_implicitly(self):
        placement = self.create_placement()

        CampusAssignmentService.end_assignment(
            actor=self.admin,
            assignment=placement,
            end_date=date(2026, 6, 30),
        )

        with self.assertRaises(ValidationError):
            self.plan(
                self.campus_values(),
            )

    # ---------------------------------------------------------
    # STALE PREVIEWS
    # ---------------------------------------------------------

    def test_concurrent_enrollment_creation_invalidates_plan(self):
        plan = self.plan(
            self.combined_values(),
        )

        self.create_enrollment()

        with self.assertRaises(ConflictError):
            self.execute(plan)

        self.assertEqual(self.student.enrollments.count(), 1)

        self.assertFalse(
            self.student.campus_assignments.exists(),
        )

    def test_concurrent_campus_creation_invalidates_plan(self):
        plan = self.plan(
            self.combined_values(),
        )

        self.create_placement()

        with self.assertRaises(ConflictError):
            self.execute(plan)

        self.assertFalse(
            self.student.enrollments.exists(),
        )

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

    def test_year_deactivation_invalidates_plan(self):
        plan = self.plan(
            self.combined_values(),
        )

        AcademicYear.objects.filter(
            pk=self.year.pk,
        ).update(is_active=False)

        with self.assertRaises(ConflictError):
            self.execute(plan)

        self.assertFalse(self.student.enrollments.exists())

    def test_academic_calendar_change_invalidates_plan(self):
        plan = self.plan(
            self.combined_values(),
        )

        AcademicYear.objects.filter(
            pk=self.year.pk,
        ).update(
            end_date=date(2026, 7, 31),
        )

        with self.assertRaises(ConflictError):
            self.execute(plan)

    def test_campus_timezone_change_invalidates_plan(self):
        plan = self.plan(
            self.campus_values(
                campus_arrival_date="2025-09-02T09:30:00",
            ),
        )

        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(
            timezone="Asia/Tokyo",
        )

        with self.assertRaises(ConflictError):
            self.execute(plan)

        self.assertFalse(
            self.student.campus_assignments.exists(),
        )

    def test_program_deactivation_invalidates_plan(self):
        plan = self.plan(
            self.enrollment_values(),
        )

        Program.objects.filter(
            pk=self.program.pk,
        ).update(is_active=False)

        with self.assertRaises(ConflictError):
            self.execute(plan)

    def test_modified_plan_is_rejected(self):
        plan = self.plan(
            self.enrollment_values(),
        )

        modified = replace(
            plan,
            enrollment_values={
                **plan.enrollment_values,
                "program_id": self.other_program.pk,
            },
        )

        with self.assertRaises(ConflictError):
            self.execute(modified)

    def test_successful_creation_plan_cannot_be_replayed(self):
        plan = self.plan(
            self.combined_values(),
        )

        self.execute(plan)

        with self.assertRaises(ConflictError):
            self.execute(plan)

        # A fresh preview correctly classifies both records as
        # already present instead of attempting duplicate creation.
        refreshed = self.plan(
            self.combined_values(),
        )

        self.assertFalse(refreshed.has_changes)

    # ---------------------------------------------------------
    # TRANSACTIONAL INTEGRITY
    # ---------------------------------------------------------

    def test_campus_failure_rolls_back_new_enrollment(self):
        plan = self.plan(
            self.combined_values(),
        )

        with patch.object(
            CampusAssignmentService,
            "assign_student",
            side_effect=ConflictError(
                "Simulated campus creation failure.",
            ),
        ):
            with self.assertRaises(ConflictError):
                self.execute(plan)

        self.assertFalse(
            self.student.enrollments.exists(),
        )

        self.assertFalse(
            self.student.campus_assignments.exists(),
        )

    # ---------------------------------------------------------
    # AUTHORIZATION
    # ---------------------------------------------------------

    def test_non_admin_cannot_plan_academic_import(self):
        with self.assertRaises(PermissionDenied):
            plan_academic_update(
                actor=self.account,
                row=ImportRow(
                    2,
                    self.combined_values(),
                ),
            )

    def test_non_admin_cannot_execute_academic_plan(self):
        plan = self.plan(
            self.combined_values(),
        )

        with self.assertRaises(PermissionDenied):
            apply_academic_update(
                actor=self.account,
                plan=plan,
            )

    def test_revoked_admin_cannot_execute_academic_plan(self):
        plan = self.plan(
            self.combined_values(),
        )

        User.objects.filter(
            pk=self.admin.pk,
        ).update(
            is_active=False,
            accountStatus=User.AccountStatus.LOCKED,
        )

        with self.assertRaises(PermissionDenied):
            self.execute(plan)
