"""PostgreSQL concurrency tests for student lifecycle operations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest import skipUnless

from django.db import connection, connections, transaction
from django.db.utils import OperationalError
from django.test import TransactionTestCase

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, NotFoundError
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.enrollment_service import EnrollmentService
from apps.profiles.student.services.student_service import StudentService


@skipUnless(
    connection.vendor == "postgresql",
    "Student lifecycle concurrency requires PostgreSQL.",
)
class StudentConcurrencyTests(TransactionTestCase):
    """Verify coordination between independent database transactions."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="concurrency-admin@example.com",
            password="ConcurrencyTestPassword123!",
        )

        self.other_admin = User.objects.create_superuser(
            email="concurrency-admin2@example.com",
            password="ConcurrencyTestPassword123!",
        )

        gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        self.user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        self.student = Student.objects.create(
            user=self.user,
            student_id="CON001",
            first_name="Test",
            last_name="Student",
            gender=gender,
            nationality="LR",
            admission_status=Student.AdmissionStatus.PENDING,
            eligibility_status=Student.EligibilityStatus.PENDING,
        )

    @staticmethod
    def _competing_transaction(operation):
        """Execute an operation using a separate PostgreSQL connection."""

        database = connections["default"]

        try:
            with transaction.atomic(using="default"):
                with database.cursor() as cursor:
                    cursor.execute(
                        "SET LOCAL lock_timeout = '1000ms'"
                    )
                    cursor.execute(
                        "SET LOCAL statement_timeout = '5000ms'"
                    )

                return operation()
        finally:
            # Close the worker's connection before test database teardown.
            database.close()

    def assert_lock_conflict(self, operation):
        """Verify that the competing transaction encounters a row lock."""

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                self._competing_transaction,
                operation,
            )

            with self.assertRaises(OperationalError) as error:
                future.result(timeout=10)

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

    def prepare_unused_identity(self):
        """Lock the unused identity so it qualifies for deletion."""

        StudentService.deactivate_account(
            actor=self.admin,
            student=self.student,
        )

    def prepare_academic_records(self):
        """Create academic configuration for enrollment race tests."""

        self.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        self.program = Program.objects.create(
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

    def create_enrollment(self):
        return EnrollmentService.create_enrollment(
            actor=self.other_admin,
            student=self.student,
            program=self.program,
            academic_year=self.year,
            start_date=self.year.start_date,
        )

    def delete_student(self):
        return StudentService.delete_student(
            actor=self.admin,
            student=self.student,
            confirmation_student_id=self.student.student_id,
        )

    # ---------------------------------------------------------
    # ADMISSION DECISIONS
    # ---------------------------------------------------------

    def test_competing_admission_decisions_are_serialized(self):

        def reject_student():
            return StudentService.reject_student(
                actor=self.other_admin,
                student=self.student,
            )

        with transaction.atomic():
            StudentService.accept_student(
                actor=self.admin,
                student=self.student,
            )

            self.assert_lock_conflict(reject_student)

        # The retry must observe the committed admission decision.
        with self.assertRaises(ConflictError):
            reject_student()

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            Student.AdmissionStatus.ACCEPTED,
        )

    # ---------------------------------------------------------
    # HOUSING ELIGIBILITY
    # ---------------------------------------------------------

    def test_concurrent_eligibility_change_rejects_stale_decision(self):

        status = Student.EligibilityStatus

        def suspend_eligibility():
            return StudentService.set_eligibility(
                actor=self.other_admin,
                student=self.student,
                eligibility_status=status.SUSPENDED,
                expected_eligibility_status=status.PENDING,
            )

        with transaction.atomic():
            StudentService.set_eligibility(
                actor=self.admin,
                student=self.student,
                eligibility_status=status.INELIGIBLE,
                expected_eligibility_status=status.PENDING,
            )

            self.assert_lock_conflict(suspend_eligibility)

        with self.assertRaises(ConflictError):
            suspend_eligibility()

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.eligibility_status,
            status.INELIGIBLE,
        )

    # ---------------------------------------------------------
    # ACCOUNT RESTRICTIONS
    # ---------------------------------------------------------

    def test_concurrent_activation_cannot_bypass_suspension(self):

        self.prepare_unused_identity()

        def activate_account():
            return StudentService.activate_account(
                actor=self.other_admin,
                student=self.student,
                expected_account_status=User.AccountStatus.LOCKED,
            )

        with transaction.atomic():
            StudentService.suspend_account(
                actor=self.admin,
                student=self.student,
                expected_account_status=User.AccountStatus.LOCKED,
            )

            self.assert_lock_conflict(activate_account)

        with self.assertRaises(ConflictError):
            activate_account()

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.accountStatus,
            User.AccountStatus.SUSPENDED,
        )

        self.assertFalse(self.user.is_active)

    # ---------------------------------------------------------
    # IDENTITY DELETION AND ACADEMIC HISTORY
    # ---------------------------------------------------------

    def test_enrollment_creation_blocks_concurrent_student_deletion(self):

        self.prepare_unused_identity()
        self.prepare_academic_records()

        with transaction.atomic():
            enrollment = self.create_enrollment()

            self.assert_lock_conflict(self.delete_student)

        # Once the enrollment commits, deletion must discover
        # the newly created academic dependency.
        with self.assertRaises(ConflictError):
            self.delete_student()

        self.assertTrue(
            Student.objects.filter(pk=self.student.pk).exists()
        )

        self.assertTrue(
            User.objects.filter(pk=self.user.pk).exists()
        )

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=enrollment.pk,
            ).exists()
        )

    def test_student_deletion_blocks_concurrent_enrollment_creation(self):

        self.prepare_unused_identity()
        self.prepare_academic_records()

        student_pk = self.student.pk
        user_pk = self.user.pk

        with transaction.atomic():
            self.delete_student()

            self.assert_lock_conflict(self.create_enrollment)

        # Enrollment creation must reject the stale Student instance
        # after the identity has been permanently removed.
        with self.assertRaises(NotFoundError):
            self.create_enrollment()

        self.assertFalse(
            Student.objects.filter(pk=student_pk).exists()
        )

        self.assertFalse(
            User.objects.filter(pk=user_pk).exists()
        )

        self.assertFalse(
            StudentEnrollment.objects.filter(
                student_id=student_pk,
            ).exists()
        )