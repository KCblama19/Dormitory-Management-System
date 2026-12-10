
"""Tests for academic-only institutional import validation."""

from datetime import date

from django.test import TestCase

from apps.accounts.models import User
from apps.accommodations.models import Campus

from apps.profiles.bulk_import.forms import (
    StudentAcademicImportRowForm,
)

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program

from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.academic_catalog.program_service import ProgramService

from apps.university.models import University


class StudentAcademicImportRowFormTests(TestCase):
    """Verify academic-only roster validation."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="academic-import@example.com",
            password="AcademicImportPassword123!",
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
            is_current=True,
        )

    def test_valid_enrollment_only(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "program_code": "BSC-SE-EN",
            "enrollment_start_date": "2026-09-01",
            "year_of_study": "1",
            "expected_graduation_date": "2030-06-30",
        })

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        self.assertEqual(
            form.cleaned_data["program_code"],
            self.program,
        )

        self.assertEqual(
            form.cleaned_data["academic_year"],
            self.academic_year,
        )

    def test_valid_campus_placement_only(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "campus_id": str(self.campus.pk),
            "campus_start_date": "2026-09-01",
        })

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

    def test_valid_combined_academic_records(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "program_code": "BSC-SE-EN",
            "enrollment_start_date": "2026-09-01",
            "year_of_study": "1",
            "expected_graduation_date": "2030-06-30",
            "campus_id": str(self.campus.pk),
            "campus_start_date": "2026-09-01",
        })

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

    def test_enrollment_requires_academic_year(self):

        form = StudentAcademicImportRowForm({
            "program_code": "BSC-SE-EN",
            "enrollment_start_date": "2026-09-01",
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "academic_year",
            form.errors,
        )

    def test_enrollment_requires_start_date(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "program_code": "BSC-SE-EN",
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "enrollment_start_date",
            form.errors,
        )

    def test_enrollment_details_require_program(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "year_of_study": "2",
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "program_code",
            form.errors,
        )

    def test_campus_requires_start_date(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "campus_id": str(self.campus.pk),
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "campus_start_date",
            form.errors,
        )

    def test_campus_dates_require_campus(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "campus_start_date": "2026-09-01",
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "campus_id",
            form.errors,
        )

    def test_academic_year_alone_is_not_a_valid_operation(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "__all__",
            form.errors,
        )

    def test_local_arrival_uses_campus_timezone(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "campus_id": str(self.campus.pk),
            "campus_start_date": "2026-09-01",
            "campus_arrival_date": "2026-09-01T09:30:00",
        })

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        arrival = form.cleaned_data["campus_arrival_date"]

        self.assertTrue(
            arrival.tzinfo is not None,
        )

        self.assertEqual(
            arrival.hour,
            9,
        )

        self.assertEqual(
            form.cleaned_data["expected_campus_timezone"],
            "Asia/Shanghai",
        )

    def test_explicit_offset_arrival_preserves_absolute_time(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "campus_id": str(self.campus.pk),
            "campus_start_date": "2026-09-01",
            "campus_arrival_date": "2026-09-01T09:30:00+08:00",
        })

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        self.assertIsNone(
            form.cleaned_data["expected_campus_timezone"],
        )

        self.assertEqual(
            form.cleaned_data["campus_arrival_date"].utcoffset().total_seconds(),
            28800,
        )

    def test_excel_datetime_cell_is_rejected(self):

        form = StudentAcademicImportRowForm({
            "academic_year": "2026/2027",
            "campus_id": str(self.campus.pk),
            "campus_start_date": "2026-09-01",
            "campus_arrival_date": date(2026, 9, 1),
        })

        self.assertFalse(form.is_valid())

        self.assertIn(
            "campus_arrival_date",
            form.errors,
        )
