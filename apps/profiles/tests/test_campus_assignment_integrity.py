"""
Database and service integrity tests for academic campus placements.

These tests verify persisted lifecycle consistency, protected academic
references and atomic campus transfers.
"""

from datetime import date
from unittest.mock import patch

from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.exceptions import ConflictError, ValidationError
from apps.core.models.gender_model import Gender

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)
from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)

from apps.university.models import University


class CampusAssignmentIntegrityTests(TestCase):
    """Verify academic campus placement invariants."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-integrity@example.com",
            password="CampusIntegrityPassword123!",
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
            student_id="CAMP001",
            first_name="Test",
            last_name="Student",
            nationality="LR",
            gender=gender,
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

        cls.destination = Campus.objects.create(
            university=university,
            code="SECOND",
            name="Second Campus",
            address="Second University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

        cls.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=False,
        )

    # ---------------------------------------------------------
    # FIXTURE HELPERS
    # ---------------------------------------------------------

    def create_placement(self, **overrides):
        """Create a campus placement through the actual service."""
        data = {
            "actor": self.admin,
            "student": self.student,
            "campus": self.campus,
            "academic_year": self.year,
            "start_date": self.year.start_date,
        }

        data.update(overrides)

        return CampusAssignmentService.assign_student(**data)

    def transfer_placement(self, placement, **overrides):
        """Transfer an existing placement through the real service."""
        data = {
            "actor": self.admin,
            "student": self.student,
            "new_campus": self.destination,
            "academic_year": self.year,
            "start_date": date(2026, 10, 1),
            "expected_assignment_id": placement.pk,
        }

        data.update(overrides)

        return CampusAssignmentService.transfer_student(**data)

    def active_placements(self):
        return (
            StudentAssignCampus.objects
            .for_student(self.student)
            .for_academic_year(self.year)
            .active()
        )

    # ---------------------------------------------------------
    # MODEL VALIDATION
    # ---------------------------------------------------------

    def test_active_placement_cannot_have_an_end_date(self):
        placement = self.create_placement()

        placement.end_date = date(2026, 10, 1)

        with self.assertRaises(DjangoValidationError) as error:
            placement.full_clean()

        self.assertIn(
            "end_date",
            error.exception.message_dict,
        )

    def test_closed_placement_requires_an_end_date(self):
        placement = self.create_placement()

        for status in (
            StudentAssignCampus.AssignmentStatus.ENDED,
            StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        ):
            with self.subTest(status=status):
                placement.status = status
                placement.end_date = None

                with self.assertRaises(
                    DjangoValidationError,
                ) as error:
                    placement.full_clean()

                self.assertIn(
                    "end_date",
                    error.exception.message_dict,
                )

    # ---------------------------------------------------------
    # DATABASE CONSTRAINTS
    # ---------------------------------------------------------

    def test_database_rejects_active_placement_with_end_date(self):
        placement = self.create_placement()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentAssignCampus.objects.filter(
                    pk=placement.pk,
                ).update(
                    end_date=date(2026, 10, 1),
                )

    def test_database_rejects_closed_placement_without_end_date(self):
        placement = self.create_placement()

        for status in (
            StudentAssignCampus.AssignmentStatus.ENDED,
            StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        ):
            with self.subTest(status=status):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        StudentAssignCampus.objects.filter(
                            pk=placement.pk,
                        ).update(
                            status=status,
                            end_date=None,
                        )

    def test_database_rejects_invalid_placement_date_range(self):
        placement = self.create_placement()

        for invalid_end_date in (
            placement.start_date,
            date(2026, 8, 31),
        ):
            with self.subTest(end_date=invalid_end_date):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        StudentAssignCampus.objects.filter(
                            pk=placement.pk,
                        ).update(
                            status=(
                                StudentAssignCampus
                                .AssignmentStatus.ENDED
                            ),
                            end_date=invalid_end_date,
                        )

    def test_only_one_active_placement_is_permitted_per_year(self):
        original = self.create_placement()

        with self.assertRaises(ConflictError):
            self.create_placement(
                campus=self.destination,
            )

        self.assertEqual(
            self.active_placements().get(),
            original,
        )

    # ---------------------------------------------------------
    # CAMPUS AVAILABILITY
    # ---------------------------------------------------------

    def test_new_placement_rejects_inactive_campus(self):
        # Keep the original in-memory instance stale to verify
        # that availability is checked against the locked row.
        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(is_active=False)

        with self.assertRaises(ValidationError) as error:
            self.create_placement()

        self.assertIn(
            "campus",
            error.exception.message,
        )

        self.assertFalse(
            self.active_placements().exists(),
        )

    def test_new_placement_rejects_missing_campus(self):
        missing_campus = Campus(pk=999999999)

        with self.assertRaises(ValidationError) as error:
            self.create_placement(
                campus=missing_campus,
            )

        self.assertIn(
            "campus",
            error.exception.message,
        )

    def test_transfer_rejects_inactive_destination(self):
        source = self.create_placement()

        Campus.objects.filter(
            pk=self.destination.pk,
        ).update(is_active=False)

        with self.assertRaises(ValidationError) as error:
            self.transfer_placement(source)

        self.assertIn(
            "new_campus",
            error.exception.message,
        )

        source.refresh_from_db()

        self.assertEqual(
            self.active_placements().get(),
            source,
        )

        self.assertIsNone(source.end_date)

    def test_transfer_rejects_inactive_academic_year(self):
        source = self.create_placement()

        AcademicYearService.deactivate(
            actor=self.admin,
            academic_year=self.year,
        )

        with self.assertRaises(ValidationError) as error:
            self.transfer_placement(source)

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        source.refresh_from_db()

        self.assertEqual(
            self.active_placements().get(),
            source,
        )

        self.assertIsNone(source.end_date)

    # ---------------------------------------------------------
    # ATOMIC TRANSFER
    # ---------------------------------------------------------

    def test_successful_transfer_preserves_source_history(self):
        source = self.create_placement()

        destination = self.transfer_placement(source)

        source.refresh_from_db()

        self.assertEqual(
            source.status,
            StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        )

        self.assertEqual(
            source.end_date,
            destination.start_date,
        )

        self.assertEqual(
            source.campus,
            self.campus,
        )

        self.assertEqual(
            destination.campus,
            self.destination,
        )

        self.assertEqual(
            self.active_placements().get(),
            destination,
        )

        self.assertEqual(
            StudentAssignCampus.objects
            .for_student(self.student)
            .count(),
            2,
        )

    def test_failed_destination_creation_rolls_back_source_closure(self):
        source = self.create_placement()
        original_version = source.updated_at

        real_save = CampusAssignmentService._save

        def fail_destination_creation(assignment, fields=()):
            if assignment.pk is None:
                raise ValidationError(
                    "Simulated destination placement failure."
                )

            return real_save(assignment, fields)

        with patch.object(
            CampusAssignmentService,
            "_save",
            side_effect=fail_destination_creation,
        ):
            with self.assertRaises(ValidationError):
                self.transfer_placement(source)

        source.refresh_from_db()

        self.assertEqual(
            source.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertIsNone(source.end_date)

        self.assertEqual(
            source.updated_at,
            original_version,
        )

        self.assertEqual(
            self.active_placements().get(),
            source,
        )

        self.assertEqual(
            StudentAssignCampus.objects
            .for_student(self.student)
            .count(),
            1,
        )

    # ---------------------------------------------------------
    # HISTORICAL PLACEMENTS
    # ---------------------------------------------------------

    def test_existing_placement_can_end_after_year_deactivation(self):
        placement = self.create_placement()

        AcademicYearService.deactivate(
            actor=self.admin,
            academic_year=self.year,
        )

        CampusAssignmentService.end_assignment(
            actor=self.admin,
            assignment=placement,
            end_date=date(2026, 10, 1),
        )

        placement.refresh_from_db()

        self.assertEqual(
            placement.status,
            StudentAssignCampus.AssignmentStatus.ENDED,
        )

        self.assertFalse(
            self.active_placements().exists(),
        )

    def test_database_rejects_overlapping_placements_across_years(self):
        """
        Academic-year boundaries must not bypass the database's
        continuous campus placement integrity constraint.
        """
        original = self.create_placement()

        later_year = AcademicYear.objects.create(
            name="2027/2028",
            start_date=date(2027, 9, 1),
            end_date=date(2028, 8, 31),
            is_active=True,
            is_current=False,
        )

        # Bypass the service deliberately to verify that PostgreSQL
        # itself rejects overlapping authoritative placements.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentAssignCampus.objects.create(
                    student=self.student,
                    campus=self.destination,
                    academic_year=later_year,
                    start_date=later_year.start_date,
                )

        self.assertEqual(
            StudentAssignCampus.objects
            .for_student(self.student)
            .count(),
            1,
        )

        original.refresh_from_db()

        self.assertIsNone(original.end_date)
        self.assertEqual(
            original.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )
