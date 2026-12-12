
"""Regression tests for institutional student identifier lookups."""

from datetime import date, timedelta
from django.utils import timezone

from django.test import TestCase

from apps.accounts.models import User
from apps.accommodations.models import BedConfiguration, Building, Campus
from apps.core.models.gender_model import Gender
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService
from apps.profiles.student.services.campus_assignment_service import CampusAssignmentService
from apps.university.models import University


class StudentLookupTests(TestCase):
    """Verify that accommodation readiness uses institutional identifiers."""

    @classmethod
    def setUpTestData(cls):

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = Campus.objects.create(
            university=cls.university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        cls.admin = User.objects.create_superuser(email="lookup-admin@example.test", password="OnlyFixtureData!")
        cls.building = Building.objects.create(
            campus=cls.campus, name="Test residence", code="RES", building_number="1",
            student_population=Building.StudentPopulation.INTERNATIONAL,
            gender_policy=Building.GenderPolicy.MALE_ONLY, max_floors=1,
            default_bed_configuration=BedConfiguration.objects.create(name="Two beds", bed_count=2),
        )
        cls.year = AcademicYear.objects.create(
            name="Test reporting year", start_date=timezone.localdate() - timedelta(days=7),
            end_date=timezone.localdate() + timedelta(days=360),
            is_active=True, is_current=True,
        )

        cls.student = cls.create_ready_student(
            pk=12346,
            student_id="0000012345",
            first_name="Test",
        )

        # This student's primary key deliberately matches the numeric
        # value of the first student's institutional identifier.
        #
        # A lookup using pk=student_id would return this wrong record.
        cls.other_student = cls.create_ready_student(
            pk=12345,
            student_id="OTHER001",
            first_name="Other",
        )

    @classmethod
    def create_ready_student(
        cls,
        *,
        pk: int,
        student_id: str,
        first_name: str,
    ) -> Student:
        """Create a student satisfying the existing readiness conditions."""

        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        student = Student.objects.create(
            pk=pk,
            user=user,
            student_id=student_id,
            first_name=first_name,
            last_name="Student",
            gender=cls.gender,
            nationality="LR",
            admission_status=Student.AdmissionStatus.ACCEPTED,
            eligibility_status=Student.EligibilityStatus.ELIGIBLE,
        )

        CampusAssignmentService.assign_student(
            actor=cls.admin, student=student, campus=cls.campus, academic_year=cls.year,
            start_date=cls.year.start_date, building=cls.building, reason="Lookup test authorization",
        )

        return student

    def test_lookup_uses_institutional_student_id(self):
        """A numeric institutional ID must not resolve as a primary key."""

        result = StudentService.get_ready_for_accommodation(
            student_id=self.student.student_id,
        )

        self.assertEqual(result, self.student)
        self.assertNotEqual(result, self.other_student)

    def test_lookup_preserves_leading_zeros(self):
        """Institutional identifiers must retain their string representation."""

        result = StudentService.get_ready_for_accommodation(
            student_id="0000012345",
        )

        self.assertEqual(result, self.student)

        result = StudentService.get_ready_for_accommodation(
            student_id="12345",
        )

        self.assertIsNone(result)

    def test_lookup_supports_alphanumeric_identifiers(self):

        result = StudentService.get_ready_for_accommodation(
            student_id="OTHER001",
        )

        self.assertEqual(result, self.other_student)

    def test_lookup_normalizes_surrounding_whitespace(self):

        result = StudentService.get_ready_for_accommodation(
            student_id="  0000012345  ",
        )

        self.assertEqual(result, self.student)

    def test_unknown_student_id_returns_none(self):

        result = StudentService.get_ready_for_accommodation(
            student_id="UNKNOWN",
        )

        self.assertIsNone(result)

    def test_lookup_rejects_ineligible_student(self):

        self.student.eligibility_status = (
            Student.EligibilityStatus.INELIGIBLE
        )

        self.student.save(
            update_fields=["eligibility_status", "updated_at"],
        )

        result = StudentService.get_ready_for_accommodation(
            student_id=self.student.student_id,
        )

        self.assertIsNone(result)

    def test_lookup_rejects_student_without_accepted_admission(self):

        self.student.admission_status = (
            Student.AdmissionStatus.PENDING
        )

        self.student.save(
            update_fields=["admission_status", "updated_at"],
        )

        result = StudentService.get_ready_for_accommodation(
            student_id=self.student.student_id,
        )

        self.assertIsNone(result)

    def test_lookup_rejects_locked_account(self):

        user = self.student.user

        user.accountStatus = User.AccountStatus.LOCKED
        user.is_active = False

        user.save(
            update_fields=["accountStatus", "is_active"],
        )

        result = StudentService.get_ready_for_accommodation(
            student_id=self.student.student_id,
        )

        self.assertIsNone(result)

    def test_lookup_does_not_require_enrollment(self):
        self.assertFalse(self.student.enrollments.exists())

        result = StudentService.get_ready_for_accommodation(
            student_id=self.student.student_id,
        )

        self.assertEqual(result, self.student)

    def test_lookup_requires_building_authorization(self):
        self.student.campus_assignments.get().building_placements.all().delete()
        self.assertEqual(self.student.current_campus, self.campus)

        result = StudentService.get_ready_for_accommodation(
            student_id=self.student.student_id,
        )

        self.assertIsNone(result)
