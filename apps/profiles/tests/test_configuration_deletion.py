
"""Regression tests for permanent configuration record removal."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.university.models import University


class ConfigurationDeletionTests(TestCase):
    """Protect referenced records and verify authorized deletion."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="deletion-admin@example.com",
            password="DeletionTestPassword123!",
        )

        cls.student_user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        cls.student_user.is_claimed = True
        cls.student_user.save(update_fields=["is_claimed"])

        cls.university = University.objects.create(
            code="TEST",
            name="Test University",
            is_active=False,
        )

        cls.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=False,
        )

        cls.degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
            duration_years=4,
            is_active=False,
        )

    def setUp(self):
        self.resources = (
            (
                self.university,
                "university:university-delete",
            ),
            (
                self.year,
                "profiles:academic-year-delete",
            ),
            (
                self.degree,
                "profiles:degree-delete",
            ),
        )

    def create_campus(self):
        """Create an inactive campus linked to the test university."""

        return Campus.objects.create(
            university=self.university,
            name="Main Campus",
            code="MAIN",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
            is_active=False,
        )

    def create_program(self):
        """Create a program referencing the test degree."""

        department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        major = Major.objects.create(
            code="SE",
            name="Software Engineering",
            department=department,
        )

        return Program.objects.create(
            code="BSC-SE",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=self.degree,
            major=major,
            is_active=False,
        )

    def create_student_profile(self):
        """Supply an actual student for academic history tests."""

        gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        return Student.objects.create(
            user=self.student_user,
            student_id="TEST001",
            first_name="Test",
            last_name="Student",
            nationality="LR",
            gender=gender,
        )

    def test_get_confirmation_does_not_delete_records(self):
        self.client.force_login(self.admin)

        for record, route in self.resources:
            with self.subTest(model=type(record).__name__):

                response = self.client.get(
                    reverse(route, args=[record.pk])
                )

                self.assertEqual(response.status_code, 200)

                self.assertTemplateUsed(
                    response,
                    "includes/delete_confirmation.html",
                )

                self.assertTrue(
                    type(record).objects.filter(pk=record.pk).exists()
                )

    def test_admin_can_delete_unused_inactive_records(self):
        self.client.force_login(self.admin)

        for record, route in self.resources:
            with self.subTest(model=type(record).__name__):

                pk = record.pk

                response = self.client.post(
                    reverse(route, args=[pk])
                )

                self.assertEqual(response.status_code, 302)

                self.assertFalse(
                    type(record).objects.filter(pk=pk).exists()
                )

    def test_active_configuration_records_cannot_be_deleted(self):
        self.client.force_login(self.admin)

        for record, route in self.resources:
            with self.subTest(model=type(record).__name__):

                record.is_active = True
                record.save(update_fields=["is_active"])

                response = self.client.post(
                    reverse(route, args=[record.pk]),
                    follow=True,
                )

                self.assertContains(
                    response,
                    "before deleting it",
                )

                self.assertTrue(
                    type(record).objects.filter(pk=record.pk).exists()
                )

    def test_current_academic_year_cannot_be_deleted(self):
        self.year.is_active = True
        self.year.is_current = True

        self.year.save(
            update_fields=["is_active", "is_current"]
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            reverse(
                "profiles:academic-year-delete",
                args=[self.year.pk],
            ),
            follow=True,
        )

        self.assertContains(
            response,
            "The current academic year cannot be deleted.",
        )

        self.assertTrue(
            AcademicYear.objects.filter(pk=self.year.pk).exists()
        )

    def test_non_admin_cannot_confirm_or_delete_records(self):
        self.client.force_login(self.student_user)

        for record, route in self.resources:
            with self.subTest(model=type(record).__name__):

                url = reverse(route, args=[record.pk])

                self.assertEqual(
                    self.client.get(url).status_code,
                    403,
                )

                self.assertEqual(
                    self.client.post(url).status_code,
                    403,
                )

                self.assertTrue(
                    type(record).objects.filter(pk=record.pk).exists()
                )

    def test_delete_posts_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        for record, route in self.resources:
            with self.subTest(model=type(record).__name__):

                response = client.post(
                    reverse(route, args=[record.pk])
                )

                self.assertEqual(response.status_code, 403)

                self.assertTrue(
                    type(record).objects.filter(pk=record.pk).exists()
                )

    def test_university_with_inactive_campus_cannot_be_deleted(self):
        campus = self.create_campus()

        self.client.force_login(self.admin)

        response = self.client.post(
            reverse(
                "university:university-delete",
                args=[self.university.pk],
            ),
            follow=True,
        )

        self.assertContains(
            response,
            "A university with associated campuses cannot be deleted.",
        )

        self.assertTrue(
            University.objects.filter(pk=self.university.pk).exists()
        )

        self.assertTrue(
            Campus.objects.filter(pk=campus.pk).exists()
        )

    def test_degree_referenced_by_inactive_program_cannot_be_deleted(self):
        program = self.create_program()

        self.client.force_login(self.admin)

        response = self.client.post(
            reverse(
                "profiles:degree-delete",
                args=[self.degree.pk],
            ),
            follow=True,
        )

        self.assertContains(
            response,
            "cannot be deleted.",
        )

        self.assertTrue(
            Degree.objects.filter(pk=self.degree.pk).exists()
        )

        self.assertTrue(
            Program.objects.filter(pk=program.pk).exists()
        )

    def test_year_with_enrollment_history_cannot_be_deleted(self):
        student = self.create_student_profile()
        program = self.create_program()

        enrollment = StudentEnrollment.objects.create(
            student=student,
            program=program,
            academic_year=self.year,
            start_date=date(2026, 9, 1),
            end_date=date(2027, 6, 30),
            is_primary=False,
            enrollment_status=StudentEnrollment.EnrollmentStatus.COMPLETED,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            reverse(
                "profiles:academic-year-delete",
                args=[self.year.pk],
            ),
            follow=True,
        )

        self.assertContains(
            response,
            "cannot be deleted.",
        )

        self.assertTrue(
            AcademicYear.objects.filter(pk=self.year.pk).exists()
        )

        self.assertTrue(
            StudentEnrollment.objects.filter(pk=enrollment.pk).exists()
        )

    def test_year_with_campus_placement_cannot_be_deleted(self):
        student = self.create_student_profile()
        campus = self.create_campus()

        assignment = StudentAssignCampus.objects.create(
            student=student,
            campus=campus,
            academic_year=self.year,
            start_date=date(2026, 9, 1),
            end_date=date(2027, 6, 30),
            status=StudentAssignCampus.AssignmentStatus.ENDED,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            reverse(
                "profiles:academic-year-delete",
                args=[self.year.pk],
            ),
            follow=True,
        )

        self.assertContains(
            response,
            "cannot be deleted.",
        )

        self.assertTrue(
            AcademicYear.objects.filter(pk=self.year.pk).exists()
        )

        self.assertTrue(
            StudentAssignCampus.objects.filter(pk=assignment.pk).exists()
        )
