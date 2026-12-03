"""Regression tests for academic enrollment lifecycle operations."""

from datetime import date

from django.test import TestCase

from apps.accounts.models import User
from apps.core.exceptions import ConflictError
from apps.core.models.gender_model import Gender

from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)


class EnrollmentLifecycleTests(TestCase):
    """Verify lifecycle transitions against persisted academic records."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="enrollment-admin@example.com",
            password="EnrollmentTestPassword123!",
        )

        gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        cls.student = Student.objects.create(
            user=user,
            student_id="ENR001",
            first_name="Test",
            last_name="Student",
            nationality="LR",
            gender=gender,
        )

        department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
        )

        major = MajorService.create(
            actor=cls.admin,
            code="SE",
            name="Software Engineering",
            department=department,
        )

        cls.program = ProgramService.create(
            actor=cls.admin,
            code="BSC-SE-EN",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=degree,
            major=major,
        )

        cls.academic_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=False,
        )

    def create_enrollment(self, *, is_primary=True):
        """Create an enrollment through the real domain service."""
        return EnrollmentService.create_enrollment(
            actor=self.admin,
            student=self.student,
            program=self.program,
            academic_year=self.academic_year,
            start_date=date(2026, 9, 1),
            year_of_study=1,
            is_primary=is_primary,
        )

    def test_completed_enrollment_cannot_be_reactivated(self):
        enrollment = self.create_enrollment()
        end_date = date(2027, 6, 30)

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=end_date,
        )

        with self.assertRaises(ConflictError):
            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.COMPLETED,
        )
        self.assertEqual(enrollment.end_date, end_date)
        self.assertFalse(enrollment.is_primary)

    def test_withdrawn_enrollment_cannot_be_reactivated(self):
        enrollment = self.create_enrollment()
        end_date = date(2026, 11, 1)

        EnrollmentService.withdraw_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=end_date,
        )

        with self.assertRaises(ConflictError):
            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.WITHDRAWN,
        )
        self.assertEqual(enrollment.end_date, end_date)
        self.assertFalse(enrollment.is_primary)

    def test_active_enrollment_cannot_be_activated_again(self):
        enrollment = self.create_enrollment()

        with self.assertRaises(ConflictError):
            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        self.assertTrue(enrollment.is_primary)

    def test_suspended_enrollment_can_be_resumed(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        EnrollmentService.activate_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        self.assertIsNone(enrollment.end_date)
        self.assertFalse(enrollment.is_primary)

    def test_deferred_enrollment_can_be_resumed(self):
        enrollment = self.create_enrollment()

        EnrollmentService.defer_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        EnrollmentService.activate_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        self.assertIsNone(enrollment.end_date)
        self.assertFalse(enrollment.is_primary)

    def test_resuming_preserves_another_primary_enrollment(self):
        original = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=original,
        )

        replacement = self.create_enrollment()

        EnrollmentService.activate_enrollment(
            actor=self.admin,
            enrollment=original,
        )

        original.refresh_from_db()
        replacement.refresh_from_db()

        self.assertEqual(
            original.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        self.assertFalse(original.is_primary)
        self.assertTrue(replacement.is_primary)

        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .for_academic_year(self.academic_year)
            .primary_active()
            .count(),
            1,
        )

    def test_enrollment_with_end_date_cannot_be_resumed(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        # Simulate an inconsistent record written by legacy code.
        # Ordinary service operations should not silently repair it.
        end_date = date(2026, 11, 1)

        StudentEnrollment.objects.filter(
            pk=enrollment.pk,
        ).update(end_date=end_date)

        with self.assertRaises(ConflictError):
            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )
        self.assertEqual(enrollment.end_date, end_date)
        self.assertFalse(enrollment.is_primary)