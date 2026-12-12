"""
Integration tests for continuous academic and institutional placement.

Changing the current academic year is a calendar operation. It must
not terminate academic enrollment, campus placement, building
authorization, or independently determined housing eligibility.
"""

from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.accommodations.tests import make_hierarchy
from apps.assignments.tests import make_student
from apps.core.exceptions import ConflictError
from apps.profiles.models import (
    AcademicYear,
    StudentAssignCampus,
    StudentBuildingPlacement,
    StudentEnrollment,
)
from apps.profiles.student.models.program import Program
from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.building_placement_service import (
    BuildingPlacementService,
)
from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)


class AcademicYearContinuityTests(TestCase):
    """Verify that institutional relationships survive year changes."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="academic-continuity@example.test",
            password="AcademicContinuityTest123!",
        )

        cls.building = make_hierarchy().building
        cls.campus = cls.building.campus

        # Relative dates keep the relationships effective regardless
        # of the calendar date on which the test suite is executed.
        cls.today = timezone.localdate()

        cls.original_year = AcademicYear.objects.create(
            name="Original intake",
            start_date=cls.today - timedelta(days=730),
            end_date=cls.today - timedelta(days=366),
            is_active=True,
            is_current=True,
        )

        cls.next_year = AcademicYear.objects.create(
            name="Following year",
            start_date=cls.today - timedelta(days=365),
            end_date=cls.today + timedelta(days=365),
            is_active=True,
            is_current=False,
        )

        cls.student = make_student(
            "CONT001",
            cls.campus,
            cls.original_year,
        )

        cls.program = Program.objects.create(
            code="CONT-LANG",
            name="Continuous Language Program",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=(
                Program.InstructionLanguage.CHINESE
            ),
        )

        cls.enrollment = EnrollmentService.create_enrollment(
            actor=cls.admin,
            student=cls.student,
            program=cls.program,
            academic_year=cls.original_year,
            start_date=cls.original_year.start_date,
        )

        cls.campus_placement = (
            cls.student.campus_assignments.get()
        )

        cls.building_placement = (
            BuildingPlacementService.authorize(
                actor=cls.admin,
                student=cls.student,
                building=cls.building,
                start_date=cls.original_year.start_date,
                reason="Initial institutional housing authorization",
            )
        )

    def switch_current_year(self):
        """Change the calendar through the real application service."""
        AcademicYearService.set_current(
            actor=self.admin,
            academic_year=self.next_year,
        )

        self.original_year.refresh_from_db()
        self.next_year.refresh_from_db()

        self.assertFalse(self.original_year.is_current)
        self.assertTrue(self.next_year.is_current)

    def assert_relationships_remain_effective(self):
        """Verify the same institutional records remain authoritative."""
        self.student.refresh_from_db()

        self.assertEqual(
            self.student.current_enrollment,
            self.enrollment,
        )

        self.assertEqual(
            self.student.current_campus_assignment,
            self.campus_placement,
        )

        self.assertEqual(
            self.student.current_building_placement,
            self.building_placement,
        )

        self.assertEqual(
            self.student.current_campus,
            self.campus,
        )

        self.assertTrue(
            StudentBuildingPlacement.objects
            .effective_on(self.today)
            .filter(pk=self.building_placement.pk)
            .exists(),
        )

    def test_current_year_change_preserves_relationships(self):
        """Changing the current year must not end existing records."""
        self.assert_relationships_remain_effective()

        self.switch_current_year()

        self.assert_relationships_remain_effective()

        self.enrollment.refresh_from_db()
        self.campus_placement.refresh_from_db()
        self.building_placement.refresh_from_db()

        self.assertIsNone(self.enrollment.end_date)
        self.assertIsNone(self.campus_placement.end_date)
        self.assertIsNone(self.building_placement.end_date)

        self.assertEqual(
            self.enrollment.academic_year_id,
            self.original_year.pk,
        )

        self.assertEqual(
            self.campus_placement.academic_year_id,
            self.original_year.pk,
        )

        # A calendar change must never manufacture replacement
        # academic or institutional placement records.
        self.assertEqual(
            self.student.enrollments.count(),
            1,
        )

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

        self.assertEqual(
            StudentBuildingPlacement.objects.filter(
                campus_placement__student=self.student,
            ).count(),
            1,
        )

    def test_original_year_deactivation_preserves_relationships(self):
        """Deactivating a historical calendar does not end its records."""
        self.switch_current_year()

        AcademicYearService.deactivate(
            actor=self.admin,
            academic_year=self.original_year,
        )

        self.original_year.refresh_from_db()

        self.assertFalse(self.original_year.is_active)

        self.assert_relationships_remain_effective()

    def test_year_change_preserves_admission_and_housing_eligibility(self):
        """Calendar administration must not change student standing."""
        original_admission = self.student.admission_status
        original_eligibility = self.student.eligibility_status

        self.switch_current_year()

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            original_admission,
        )

        self.assertEqual(
            self.student.eligibility_status,
            original_eligibility,
        )

    def test_new_year_does_not_permit_second_primary_enrollment(self):
        """A different intake cannot bypass primary enrollment rules."""
        self.switch_current_year()

        with self.assertRaises(ConflictError):
            EnrollmentService.create_enrollment(
                actor=self.admin,
                student=self.student,
                program=self.program,
                academic_year=self.next_year,
                start_date=self.today,
            )

        self.assertEqual(
            self.student.enrollments.count(),
            1,
        )

        self.assert_relationships_remain_effective()

    def test_profile_retains_academic_information_after_year_change(self):
        """The rendered profile must use continuous relationships."""
        self.switch_current_year()

        self.client.force_login(self.admin)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[self.student.pk],
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["current_enrollment"],
            self.enrollment,
        )

        self.assertEqual(
            response.context["current_campus_assignment"],
            self.campus_placement,
        )

        checks = {
            check["key"]: check["passed"]
            for check in response.context[
                "profile_readiness"
            ]["checks"]
        }

        self.assertTrue(checks["campus"])
        self.assertTrue(checks["building"])

        self.assertContains(response, self.program.name)
        self.assertContains(response, self.campus.name)
        self.assertContains(response, self.building.name)

    def test_rollover_preserves_original_record_statuses(self):
        """The original records retain their active lifecycle states."""
        self.switch_current_year()

        self.enrollment.refresh_from_db()
        self.campus_placement.refresh_from_db()

        self.assertEqual(
            self.enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertEqual(
            self.campus_placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

    def test_database_rejects_second_primary_across_academic_years(self):
        """
        Academic-year changes must not bypass primary enrollment
        uniqueness, even when the application service is bypassed.
        """
        self.switch_current_year()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentEnrollment.objects.create(
                    student=self.student,
                    program=self.program,
                    academic_year=self.next_year,
                    start_date=self.today,
                    is_primary=True,
                    enrollment_status=(
                        StudentEnrollment.EnrollmentStatus.ACTIVE
                    ),
                )

        self.assertEqual(
            self.student.enrollments.count(),
            1,
        )

        self.assert_relationships_remain_effective()

    def test_expected_graduation_does_not_terminate_enrollment(self):
        """
        Expected graduation is descriptive academic information.

        Only an authorized lifecycle operation may complete or
        otherwise terminate the student's enrollment.
        """
        self.enrollment.expected_graduation_date = (
            self.today - timedelta(days=30)
        )

        self.enrollment.save(
            update_fields=[
                "expected_graduation_date",
                "updated_at",
            ],
        )

        self.switch_current_year()

        self.assert_relationships_remain_effective()

        self.enrollment.refresh_from_db()

        self.assertEqual(
            self.enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertIsNone(self.enrollment.end_date)
