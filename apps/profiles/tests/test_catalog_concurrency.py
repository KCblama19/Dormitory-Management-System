
"""PostgreSQL concurrency regression tests for academic catalog operations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest import skipUnless

from django.db import IntegrityError, connection, connections, transaction
from django.db.utils import OperationalError
from django.test import TransactionTestCase

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.exceptions import ConflictError, ValidationError
from apps.core.models.gender_model import Gender
from apps.profiles.academic_catalog.degree_service import DegreeService
from apps.profiles.academic_catalog.department_service import DepartmentService
from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)
from apps.profiles.student.services.enrollment_service import EnrollmentService
from apps.university.models import University


@skipUnless(
    connection.vendor == "postgresql",
    "Academic catalog concurrency requires PostgreSQL.",
)
class AcademicCatalogConcurrencyTests(TransactionTestCase):
    """Verify coordination between independent catalog transactions."""

    def setUp(self):

        self.admin = User.objects.create_superuser(
            email="catalog-concurrency@example.com",
            password="CatalogTestPassword123!",
        )

        self.department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        self.degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
        )

        self.major = MajorService.create(
            actor=self.admin,
            code="SE",
            name="Software Engineering",
            department=self.department,
        )

        self.program = ProgramService.create(
            actor=self.admin,
            code="BSC-SE-EN",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=self.degree,
            major=self.major,
        )

        self.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=False,
        )

        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        self.student = Student.objects.create(
            user=user,
            student_id="CON001",
            first_name="Test",
            last_name="Student",
            nationality="LR",
            gender=gender,
        )

    # ---------------------------------------------------------
    # TRANSACTION HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def _competing_transaction(operation):
        """
        Execute an operation using a separate database connection.

        The connection is closed in the worker thread to avoid
        leaking PostgreSQL sessions into test database teardown.
        """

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
            database.close()

    def assert_lock_conflict(self, operation):
        """
        Confirm that a competing transaction cannot acquire a lock.

        The calling transaction deliberately keeps its lock until
        the worker reports the PostgreSQL lock timeout.
        """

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

    def create_enrollment(self):

        return EnrollmentService.create_enrollment(
            actor=self.admin,
            student=self.student,
            program=self.program,
            academic_year=self.year,
            start_date=date(2026, 9, 1),
            year_of_study=1,
        )

    # ---------------------------------------------------------
    # DEPARTMENT AND MAJOR COORDINATION
    # ---------------------------------------------------------

    def test_simultaneous_case_variants_cannot_create_two_departments(self):
        barrier = Barrier(2, timeout=5)

        def create(code):
            barrier.wait()
            try:
                self._competing_transaction(
                    lambda: DepartmentService.create(actor=self.admin, code=code, name="Concurrent"),
                )
            except (ConflictError, ValidationError):
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(create, ("CASE", "case"))), [False, True])
        record = Department.objects.get(code__iexact="case")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Department.objects.create(code=record.code.swapcase(), name="Direct write")

    def test_department_deactivation_blocks_concurrent_major_creation(self):

        def create_major():

            return MajorService.create(
                actor=self.admin,
                code="AI",
                name="Artificial Intelligence",
                department=self.department,
            )

        with transaction.atomic():

            # Keep the department's exclusive lock open while
            # another transaction attempts to create a major.
            DepartmentService.set_active(
                actor=self.admin,
                department=self.department,
                is_active=False,
            )

            self.assert_lock_conflict(create_major)

        # After the deactivation commits, retrying must observe
        # the new department state rather than a stale instance.
        with self.assertRaises(ValidationError):
            create_major()

        self.assertFalse(
            Major.objects.filter(code="AI").exists()
        )

    # ---------------------------------------------------------
    # DEGREE AND PROGRAM COORDINATION
    # ---------------------------------------------------------

    def test_degree_deactivation_blocks_concurrent_program_creation(self):

        def create_program():

            return ProgramService.create(
                actor=self.admin,
                code="BSC-SE-ZH",
                name="Software Engineering Chinese",
                program_type=Program.ProgramType.DEGREE,
                instruction_language=Program.InstructionLanguage.CHINESE,
                degree=self.degree,
                major=self.major,
            )

        with transaction.atomic():

            DegreeService.set_active(
                actor=self.admin,
                degree=self.degree,
                is_active=False,
            )

            self.assert_lock_conflict(create_program)

        with self.assertRaises(ValidationError):
            create_program()

        self.assertFalse(
            Program.objects.filter(code="BSC-SE-ZH").exists()
        )

    # ---------------------------------------------------------
    # PROGRAM AND ENROLLMENT COORDINATION
    # ---------------------------------------------------------

    def test_enrollment_blocks_concurrent_program_structure_change(self):

        def update_program():

            return ProgramService.update(
                actor=self.admin,
                program=self.program,
                code=self.program.code,
                name=self.program.name,
                program_type=self.program.program_type,
                instruction_language=Program.InstructionLanguage.CHINESE,
                degree=self.degree,
                major=self.major,
            )

        with transaction.atomic():

            enrollment = self.create_enrollment()

            # Enrollment creation owns shared catalog locks until
            # the enclosing transaction commits.
            self.assert_lock_conflict(update_program)

        # Once the enrollment commits, the structural update
        # must fail because academic history now exists.
        with self.assertRaises(ConflictError):
            update_program()

        self.program.refresh_from_db()

        self.assertEqual(
            self.program.instruction_language,
            Program.InstructionLanguage.ENGLISH,
        )

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=enrollment.pk,
            ).exists()
        )

    def test_program_deactivation_blocks_concurrent_enrollment(self):

        with transaction.atomic():

            ProgramService.set_active(
                actor=self.admin,
                program=self.program,
                is_active=False,
            )

            self.assert_lock_conflict(self.create_enrollment)

        with self.assertRaises(ValidationError):
            self.create_enrollment()

        self.assertFalse(
            StudentEnrollment.objects.filter(
                program=self.program,
            ).exists()
        )

    # ---------------------------------------------------------
    # ACADEMIC YEAR AND ENROLLMENT COORDINATION
    # ---------------------------------------------------------

    def test_new_enrollment_blocks_concurrent_year_deletion(self):

        AcademicYearService.deactivate(
            actor=self.admin,
            academic_year=self.year,
        )

        def delete_year():

            AcademicYearService.delete(
                actor=self.admin,
                academic_year=self.year,
            )

        with transaction.atomic():

            enrollment = self.create_enrollment()

            self.assert_lock_conflict(delete_year)

        # The committed enrollment now protects the academic year.
        with self.assertRaises(ConflictError):
            delete_year()

        self.assertTrue(
            AcademicYear.objects.filter(pk=self.year.pk).exists()
        )

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=enrollment.pk,
            ).exists()
        )

    def test_year_deletion_blocks_concurrent_enrollment_creation(self):

        AcademicYearService.deactivate(
            actor=self.admin,
            academic_year=self.year,
        )

        with transaction.atomic():

            AcademicYearService.delete(
                actor=self.admin,
                academic_year=self.year,
            )

            self.assert_lock_conflict(self.create_enrollment)

        # A stale academic year instance must not permit an
        # enrollment to reference a deleted database record.
        with self.assertRaises(ValidationError) as error:
            self.create_enrollment()

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        self.assertFalse(
            StudentEnrollment.objects.filter(
                student=self.student,
            ).exists()
        )

    # ---------------------------------------------------------
    # ACADEMIC YEAR AND CAMPUS PLACEMENT COORDINATION
    # ---------------------------------------------------------

    def test_year_deactivation_blocks_concurrent_campus_placement(self):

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

        def assign_campus():

            return CampusAssignmentService.assign_student(
                actor=self.admin,
                student=self.student,
                campus=campus,
                academic_year=self.year,
                start_date=date(2026, 9, 1),
            )

        with transaction.atomic():

            AcademicYearService.deactivate(
                actor=self.admin,
                academic_year=self.year,
            )

            self.assert_lock_conflict(assign_campus)

        with self.assertRaises(ValidationError):
            assign_campus()

        self.assertFalse(
            StudentAssignCampus.objects.filter(
                student=self.student,
            ).exists()
        )
