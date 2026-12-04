"""
PostgreSQL concurrency regression tests for academic enrollments.

These tests use independent database connections and real transactions
to verify that competing administrative operations cannot violate
academic enrollment invariants.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest import skipUnless

from django.db import connection, connections, transaction
from django.db.utils import OperationalError
from django.test import TransactionTestCase

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, ValidationError
from apps.core.models.gender_model import Gender

from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.academic_catalog.program_service import ProgramService

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)


@skipUnless(
    connection.vendor == "postgresql",
    "Enrollment concurrency tests require PostgreSQL.",
)
class EnrollmentConcurrencyTests(TransactionTestCase):
    """Verify enrollment integrity across independent transactions."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="enrollment-concurrency@example.com",
            password="EnrollmentTestPassword123!",
        )

        self.other_admin = User.objects.create_superuser(
            email="enrollment-concurrency2@example.com",
            password="EnrollmentTestPassword123!",
        )

        self.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        self.student = self.create_student("ENRCON001")
        self.other_student = self.create_student("ENRCON002")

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
            actor=self.admin,
            code="SE",
            name="Software Engineering",
            department=department,
        )

        self.program = ProgramService.create(
            actor=self.admin,
            code="BSC-SE-EN",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=degree,
            major=major,
        )

        self.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=False,
        )

    # ---------------------------------------------------------
    # FIXTURE HELPERS
    # ---------------------------------------------------------

    def create_student(self, student_id):
        """Create an independent institutional student identity."""
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name="Concurrency",
            last_name="Student",
            nationality="LR",
            gender=self.gender,
        )

    def create_enrollment(
        self,
        *,
        actor=None,
        student=None,
        academic_year=None,
        is_primary=True,
        year_of_study=1,
    ):
        """Create an enrollment through the real domain service."""
        actor = actor if actor is not None else self.admin
        student = student if student is not None else self.student

        academic_year = (
            academic_year
            if academic_year is not None
            else self.year
        )

        return EnrollmentService.create_enrollment(
            actor=actor,
            student=student,
            program=self.program,
            academic_year=academic_year,
            start_date=academic_year.start_date,
            year_of_study=year_of_study,
            is_primary=is_primary,
            require_active_year=True,
        )

    def primary_enrollments(
        self,
        *,
        student=None,
        academic_year=None,
    ):
        """Return the primary active records for one student and year."""
        student = student if student is not None else self.student

        academic_year = (
            academic_year
            if academic_year is not None
            else self.year
        )

        return (
            StudentEnrollment.objects
            .for_student(student)
            .for_academic_year(academic_year)
            .primary_active()
        )

    # ---------------------------------------------------------
    # TRANSACTION HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def run_transaction(
        operation,
        *,
        barrier=None,
        short_timeout=False,
    ):
        """
        Execute an operation using a worker's database connection.

        Database timeouts prevent failed locking implementations from
        leaving the test suite waiting indefinitely.
        """
        database = connections["default"]

        try:
            with transaction.atomic(using="default"):

                with database.cursor() as cursor:
                    if short_timeout:
                        cursor.execute(
                            "SET LOCAL lock_timeout = '1000ms'"
                        )
                    else:
                        cursor.execute(
                            "SET LOCAL lock_timeout = '5000ms'"
                        )

                    cursor.execute(
                        "SET LOCAL statement_timeout = '10000ms'"
                    )

                if barrier is not None:
                    # Synchronize both transactions before either
                    # begins the domain operation.
                    barrier.wait(timeout=10)

                result = operation()

            # Return only after the outer transaction commits.
            return result

        finally:
            database.close()

    @classmethod
    def run_race_worker(cls, operation, barrier):
        """
        Capture expected domain conflicts without masking unexpected
        database errors or application failures.
        """
        try:
            result = cls.run_transaction(
                operation,
                barrier=barrier,
            )

        except ConflictError as exc:
            return {
                "outcome": "conflict",
                "message": str(exc.message),
            }

        return {
            "outcome": "committed",
            "pk": result.pk,
        }

    def run_race(self, first_operation, second_operation):
        """Start two competing operations in independent transactions."""
        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                self.run_race_worker,
                first_operation,
                barrier,
            )

            second = executor.submit(
                self.run_race_worker,
                second_operation,
                barrier,
            )

            return [
                first.result(timeout=30),
                second.result(timeout=30),
            ]

    def assert_one_successful_operation(self, results):
        """Require exactly one committed operation and one conflict."""
        self.assertCountEqual(
            [result["outcome"] for result in results],
            ["committed", "conflict"],
        )

        return next(
            result
            for result in results
            if result["outcome"] == "committed"
        )

    def assert_lock_conflict(self, operation):
        """
        Verify that the worker cannot acquire a lock held by the
        calling transaction.
        """
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                self.run_transaction,
                operation,
                short_timeout=True,
            )

            with self.assertRaises(OperationalError) as error:
                future.result(timeout=15)

        cause = error.exception.__cause__

        sqlstate = (
            getattr(cause, "sqlstate", None)
            or getattr(cause, "pgcode", None)
        )

        self.assertEqual(
            sqlstate,
            "55P03",
            "Expected a PostgreSQL lock-acquisition timeout.",
        )

    # ---------------------------------------------------------
    # CONCURRENT PRIMARY ENROLLMENT CREATION
    # ---------------------------------------------------------

    def test_concurrent_primary_creation_allows_only_one_primary(self):
        results = self.run_race(
            lambda: self.create_enrollment(
                actor=self.admin,
            ),
            lambda: self.create_enrollment(
                actor=self.other_admin,
            ),
        )

        winner = self.assert_one_successful_operation(
            results,
        )

        primary = self.primary_enrollments().get()

        self.assertEqual(primary.pk, winner["pk"])

        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .for_academic_year(self.year)
            .count(),
            1,
        )

    def test_primary_creation_holds_student_lock_until_commit(self):
        """
        Verify the actual locking behavior, not just the eventual
        unique constraint outcome.
        """
        with transaction.atomic():
            enrollment = self.create_enrollment()

            self.assert_lock_conflict(
                lambda: self.create_enrollment(
                    actor=self.other_admin,
                ),
            )

        with self.assertRaises(ConflictError):
            self.create_enrollment(
                actor=self.other_admin,
            )

        self.assertEqual(
            self.primary_enrollments().get(),
            enrollment,
        )

    # ---------------------------------------------------------
    # COMPETING PRIMARY REPLACEMENTS
    # ---------------------------------------------------------

    def test_competing_primary_replacements_reject_stale_confirmation(self):
        original = self.create_enrollment()

        first_target = self.create_enrollment(
            is_primary=False,
        )

        second_target = self.create_enrollment(
            is_primary=False,
        )

        original_version = original.updated_at

        def promote_first():
            return EnrollmentService.set_primary_enrollment(
                actor=self.admin,
                enrollment=first_target,
                expected_updated_at=first_target.updated_at,
                expected_primary_id=original.pk,
                expected_primary_updated_at=original_version,
            )

        def promote_second():
            return EnrollmentService.set_primary_enrollment(
                actor=self.other_admin,
                enrollment=second_target,
                expected_updated_at=second_target.updated_at,
                expected_primary_id=original.pk,
                expected_primary_updated_at=original_version,
            )

        results = self.run_race(
            promote_first,
            promote_second,
        )

        winner = self.assert_one_successful_operation(
            results,
        )

        original.refresh_from_db()
        first_target.refresh_from_db()
        second_target.refresh_from_db()

        self.assertFalse(original.is_primary)

        self.assertEqual(
            self.primary_enrollments().get().pk,
            winner["pk"],
        )

        self.assertEqual(
            sum([
                first_target.is_primary,
                second_target.is_primary,
            ]),
            1,
        )

        # Primary replacement must not close any of the records.
        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .active()
            .count(),
            3,
        )

    # ---------------------------------------------------------
    # CONCURRENT CORRECTIONS
    # ---------------------------------------------------------

    def test_concurrent_corrections_reject_lost_updates(self):
        enrollment = self.create_enrollment()

        original_version = enrollment.updated_at

        def correct(actor, year_of_study):
            return EnrollmentService.update_enrollment(
                actor=actor,
                enrollment=enrollment,
                program=self.program,
                start_date=enrollment.start_date,
                expected_graduation_date=None,
                year_of_study=year_of_study,
                expected_updated_at=original_version,
            )

        results = self.run_race(
            lambda: correct(self.admin, 2),
            lambda: correct(self.other_admin, 3),
        )

        self.assert_one_successful_operation(results)

        enrollment.refresh_from_db()

        expected_year = (
            2 if results[0]["outcome"] == "committed" else 3
        )

        self.assertEqual(
            enrollment.year_of_study,
            expected_year,
        )

        self.assertNotEqual(
            enrollment.updated_at,
            original_version,
        )

        self.assertTrue(enrollment.is_primary)

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    # ---------------------------------------------------------
    # COMPETING LIFECYCLE TRANSITIONS
    # ---------------------------------------------------------

    def test_completion_and_suspension_cannot_both_succeed(self):
        enrollment = self.create_enrollment()

        original_version = enrollment.updated_at
        end_date = date(2027, 6, 30)

        def complete():
            return EnrollmentService.complete_enrollment(
                actor=self.admin,
                enrollment=enrollment,
                end_date=end_date,
                expected_updated_at=original_version,
            )

        def suspend():
            return EnrollmentService.suspend_enrollment(
                actor=self.other_admin,
                enrollment=enrollment,
                expected_updated_at=original_version,
            )

        results = self.run_race(
            complete,
            suspend,
        )

        self.assert_one_successful_operation(results)

        enrollment.refresh_from_db()

        status = StudentEnrollment.EnrollmentStatus

        if results[0]["outcome"] == "committed":
            self.assertEqual(
                enrollment.enrollment_status,
                status.COMPLETED,
            )

            self.assertEqual(
                enrollment.end_date,
                end_date,
            )

        else:
            self.assertEqual(
                enrollment.enrollment_status,
                status.SUSPENDED,
            )

            self.assertIsNone(enrollment.end_date)

        self.assertFalse(enrollment.is_primary)

    # ---------------------------------------------------------
    # PROGRESSION AND ORDINARY CREATION
    # ---------------------------------------------------------

    def test_progression_and_creation_preserve_primary_uniqueness(self):
        source = self.create_enrollment()

        source_version = source.updated_at

        later_year = AcademicYear.objects.create(
            name="2027/2028",
            start_date=date(2027, 9, 1),
            end_date=date(2028, 8, 31),
            is_active=True,
            is_current=False,
        )

        def progress():
            return EnrollmentService.create_progression(
                actor=self.admin,
                source_enrollment=source,
                program=self.program,
                academic_year=later_year,
                start_date=later_year.start_date,
                year_of_study=2,
                is_primary=True,
            )

        def create():
            return self.create_enrollment(
                actor=self.other_admin,
                academic_year=later_year,
                year_of_study=2,
            )

        results = self.run_race(progress, create)

        winner = self.assert_one_successful_operation(
            results,
        )

        self.assertEqual(
            self.primary_enrollments(
                academic_year=later_year,
            ).get().pk,
            winner["pk"],
        )

        source.refresh_from_db()

        # Neither operation may rewrite the earlier academic record.
        self.assertEqual(source.updated_at, source_version)
        self.assertEqual(source.year_of_study, 1)
        self.assertTrue(source.is_primary)

        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .count(),
            2,
        )

    # ---------------------------------------------------------
    # ACADEMIC REFERENCE AVAILABILITY
    # ---------------------------------------------------------

    def test_year_deactivation_blocks_concurrent_enrollment_creation(self):
        def create():
            return self.create_enrollment(
                actor=self.other_admin,
            )

        with transaction.atomic():

            AcademicYearService.deactivate(
                actor=self.admin,
                academic_year=self.year,
            )

            self.assert_lock_conflict(create)

        # The stale academic year instance must not bypass the
        # availability check after deactivation commits.
        with self.assertRaises(ValidationError) as error:
            create()

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        self.assertFalse(
            StudentEnrollment.objects
            .for_student(self.student)
            .exists(),
        )

    def test_program_deactivation_blocks_concurrent_resumption(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        enrollment.refresh_from_db()

        version = enrollment.updated_at

        def resume():
            return EnrollmentService.activate_enrollment(
                actor=self.other_admin,
                enrollment=enrollment,
                expected_updated_at=version,
            )

        with transaction.atomic():

            ProgramService.set_active(
                actor=self.admin,
                program=self.program,
                is_active=False,
            )

            self.assert_lock_conflict(resume)

        with self.assertRaises(ValidationError) as error:
            resume()

        self.assertIn(
            "program",
            error.exception.message,
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )

        self.assertEqual(
            enrollment.updated_at,
            version,
        )

        self.assertFalse(enrollment.is_primary)

    def test_resumption_holds_program_reference_until_commit(self):
        enrollment = self.create_enrollment()

        EnrollmentService.defer_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        enrollment.refresh_from_db()

        def deactivate_program():
            return ProgramService.set_active(
                actor=self.other_admin,
                program=self.program,
                is_active=False,
            )

        with transaction.atomic():

            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
                expected_updated_at=enrollment.updated_at,
            )

            self.assert_lock_conflict(
                deactivate_program,
            )

        # Catalog deactivation remains permitted after the
        # enrollment operation commits.
        deactivate_program()

        enrollment.refresh_from_db()
        self.program.refresh_from_db()

        self.assertFalse(self.program.is_active)

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertFalse(enrollment.is_primary)

    # ---------------------------------------------------------
    # CONCURRENCY BETWEEN DIFFERENT STUDENTS
    # ---------------------------------------------------------

    def test_different_students_can_share_academic_reference_locks(self):
        """
        Academic reference locks should not unnecessarily serialize
        enrollment creation for unrelated students.
        """
        def create_for_other_student():
            return self.create_enrollment(
                actor=self.other_admin,
                student=self.other_student,
            )

        with transaction.atomic():

            first = self.create_enrollment(
                student=self.student,
            )

            # The first transaction deliberately remains open.
            # The second student must still be able to enroll.
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(
                    self.run_transaction,
                    create_for_other_student,
                    short_timeout=True,
                )

                second = future.result(timeout=15)

        self.assertEqual(
            first.student_id,
            self.student.pk,
        )

        self.assertEqual(
            second.student_id,
            self.other_student.pk,
        )

        self.assertEqual(
            self.primary_enrollments().count(),
            1,
        )

        self.assertEqual(
            self.primary_enrollments(
                student=self.other_student,
            ).count(),
            1,
        )