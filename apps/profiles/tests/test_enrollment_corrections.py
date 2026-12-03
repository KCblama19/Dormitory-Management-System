"""Verify academic enrollment details and protected corrections."""

from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender

from apps.profiles.academic_catalog.program_service import ProgramService

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.enrollment_service import (
    EnrollmentService,
)


class EnrollmentCorrectionTests(TestCase):
    """Exercise correction workflows using persisted academic records."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="enrollment-corrections@example.com",
            password="EnrollmentTestPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student("0000000001")
        cls.other_student = cls.create_student("0000000002")

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.program = ProgramService.create(
            actor=cls.admin,
            code="EXCHANGE-EN",
            name="Exchange Program",
            program_type=Program.ProgramType.EXCHANGE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=None,
            major=None,
        )

        cls.language_program = ProgramService.create(
            actor=cls.admin,
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
            degree=None,
            major=None,
        )

        cls.academic_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.other_year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=False,
            is_current=False,
        )

        cls.enrollment = EnrollmentService.create_enrollment(
            actor=cls.admin,
            student=cls.student,
            program=cls.program,
            academic_year=cls.academic_year,
            start_date=date(2026, 9, 1),
            expected_graduation_date=date(2027, 6, 30),
            year_of_study=1,
        )

    @classmethod
    def create_student(cls, student_id):
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        user.is_claimed = True
        user.save(update_fields=["is_claimed"])

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name="Test",
            last_name="Student",
            gender=cls.gender,
            nationality="LR",
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.detail_url = reverse(
            "profiles:enrollment-detail",
            args=[self.enrollment.pk],
        )

        self.update_url = reverse(
            "profiles:enrollment-update",
            args=[self.enrollment.pk],
        )

        self.profile_url = reverse(
            "profiles:student-detail",
            args=[self.student.pk],
        )

    def correction_data(self, **overrides):
        """Construct a valid correction using the current record version."""
        self.enrollment.refresh_from_db()

        data = {
            "program": self.enrollment.program_id,
            "start_date": self.enrollment.start_date.isoformat(),
            "expected_graduation_date": (
                self.enrollment.expected_graduation_date.isoformat()
                if self.enrollment.expected_graduation_date
                else ""
            ),
            "year_of_study": self.enrollment.year_of_study or "",
            "expected_updated_at": (
                self.enrollment.updated_at.isoformat()
            ),
        }

        data.update(overrides)

        return data

    def complete_enrollment(self):
        return EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=self.enrollment,
            end_date=date(2027, 6, 30),
        )

    # ---------------------------------------------------------
    # DETAIL AND PROFILE INTEGRATION
    # ---------------------------------------------------------

    def test_admin_can_view_enrollment_details(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/enrollments/detail.html",
        )

        self.assertContains(response, self.student.student_id)
        self.assertContains(response, self.program.name)
        self.assertContains(response, self.update_url)

    def test_student_can_view_own_enrollment_without_correction_action(self):
        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_correct_enrollment"])
        self.assertNotContains(response, self.update_url)

    def test_student_cannot_view_another_students_enrollment(self):
        self.client.force_login(self.other_student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 404)

    def test_staff_cannot_view_academic_enrollment(self):
        self.client.force_login(self.staff)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 403)

    def test_admin_profile_contains_view_and_correction_actions(self):
        response = self.client.get(self.profile_url)

        self.assertContains(response, self.detail_url)
        self.assertContains(response, self.update_url)

    def test_student_profile_contains_only_enrollment_view_action(self):
        self.client.force_login(self.student.user)

        response = self.client.get(self.profile_url)

        self.assertContains(response, self.detail_url)
        self.assertNotContains(response, self.update_url)

    # ---------------------------------------------------------
    # CORRECTION WORKFLOW
    # ---------------------------------------------------------

    def test_correction_form_contains_only_permitted_fields(self):
        response = self.client.get(self.update_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/enrollments/update.html",
        )

        self.assertEqual(
            set(response.context["form"].fields),
            {
                "program",
                "year_of_study",
                "start_date",
                "expected_graduation_date",
                "expected_updated_at",
            },
        )

    def test_admin_can_correct_academic_information(self):
        response = self.client.post(
            self.update_url,
            self.correction_data(
                year_of_study="2",
                start_date="2026-09-05",
            ),
        )

        self.assertRedirects(response, self.detail_url)

        self.enrollment.refresh_from_db()

        self.assertEqual(self.enrollment.year_of_study, 2)
        self.assertEqual(
            self.enrollment.start_date,
            date(2026, 9, 5),
        )

        self.assertEqual(
            self.student.current_enrollment,
            self.enrollment,
        )

    def test_protected_fields_cannot_be_changed_through_post(self):
        response = self.client.post(
            self.update_url,
            self.correction_data(
                student=self.other_student.pk,
                academic_year=self.other_year.pk,
                enrollment_status="WITHDRAWN",
                is_primary="",
                end_date="2027-01-01",
                year_of_study="2",
            ),
        )

        self.assertEqual(response.status_code, 302)

        self.enrollment.refresh_from_db()

        self.assertEqual(self.enrollment.student_id, self.student.pk)
        self.assertEqual(
            self.enrollment.academic_year_id,
            self.academic_year.pk,
        )
        self.assertEqual(
            self.enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        self.assertTrue(self.enrollment.is_primary)
        self.assertIsNone(self.enrollment.end_date)
        self.assertEqual(self.enrollment.year_of_study, 2)

    def test_non_admin_accounts_cannot_correct_enrollment(self):
        for actor in (self.student.user, self.staff):
            with self.subTest(actor=actor.account_type):
                self.client.force_login(actor)

                self.assertEqual(
                    self.client.get(self.update_url).status_code,
                    403,
                )

                response = self.client.post(
                    self.update_url,
                    self.correction_data(year_of_study="3"),
                )

                self.assertEqual(response.status_code, 403)

        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.year_of_study, 1)

    def test_direct_service_correction_requires_admin(self):
        with self.assertRaises(PermissionDenied):
            EnrollmentService.update_enrollment(
                actor=self.student.user,
                enrollment=self.enrollment,
                program=self.program,
                start_date=date(2026, 9, 1),
                expected_graduation_date=None,
                year_of_study=2,
            )

    # ---------------------------------------------------------
    # ACADEMIC REFERENCES
    # ---------------------------------------------------------

    def test_open_enrollment_program_can_be_corrected(self):
        response = self.client.post(
            self.update_url,
            self.correction_data(
                program=self.language_program.pk,
                year_of_study="",
            ),
        )

        self.assertRedirects(response, self.detail_url)

        self.enrollment.refresh_from_db()

        self.assertEqual(
            self.enrollment.program,
            self.language_program,
        )
        self.assertIsNone(self.enrollment.year_of_study)

    def test_language_program_rejects_year_of_study(self):
        response = self.client.post(
            self.update_url,
            self.correction_data(
                program=self.language_program.pk,
                year_of_study="2",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "year_of_study",
            response.context["form"].errors,
        )

        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.program, self.program)

    def test_inactive_existing_program_can_be_retained(self):
        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        response = self.client.post(
            self.update_url,
            self.correction_data(year_of_study="2"),
        )

        self.assertRedirects(response, self.detail_url)

        self.enrollment.refresh_from_db()

        self.assertEqual(self.enrollment.program, self.program)
        self.assertEqual(self.enrollment.year_of_study, 2)

    def test_inactive_replacement_program_is_rejected(self):
        ProgramService.set_active(
            actor=self.admin,
            program=self.language_program,
            is_active=False,
        )

        response = self.client.post(
            self.update_url,
            self.correction_data(
                program=self.language_program.pk,
                year_of_study="",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("program", response.context["form"].errors)

        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.program, self.program)

    # ---------------------------------------------------------
    # HISTORICAL RECORDS
    # ---------------------------------------------------------

    def test_closed_enrollment_permits_limited_corrections(self):
        self.complete_enrollment()

        response = self.client.post(
            self.update_url,
            self.correction_data(year_of_study="2"),
        )

        self.assertRedirects(response, self.detail_url)

        self.enrollment.refresh_from_db()

        self.assertEqual(
            self.enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.COMPLETED,
        )
        self.assertEqual(
            self.enrollment.end_date,
            date(2027, 6, 30),
        )
        self.assertFalse(self.enrollment.is_primary)
        self.assertEqual(self.enrollment.year_of_study, 2)

    def test_closed_enrollment_cannot_select_another_program(self):
        self.complete_enrollment()

        response = self.client.post(
            self.update_url,
            self.correction_data(
                program=self.language_program.pk,
                year_of_study="",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("program", response.context["form"].errors)

        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.program, self.program)

    def test_service_protects_closed_enrollment_program(self):
        self.complete_enrollment()

        with self.assertRaises(ValidationError) as error:
            EnrollmentService.update_enrollment(
                actor=self.admin,
                enrollment=self.enrollment,
                program=self.language_program,
                start_date=date(2026, 9, 1),
                expected_graduation_date=None,
                year_of_study=None,
            )

        self.assertIn("program", error.exception.message)

        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.program, self.program)

    def test_correction_cannot_place_start_date_after_end_date(self):
        self.complete_enrollment()

        response = self.client.post(
            self.update_url,
            self.correction_data(
                start_date="2027-07-01",
                expected_graduation_date="",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["form"].non_field_errors()
        )

        self.enrollment.refresh_from_db()

        self.assertEqual(
            self.enrollment.start_date,
            date(2026, 9, 1),
        )

    # ---------------------------------------------------------
    # STALE RECORD PROTECTION
    # ---------------------------------------------------------

    def test_correction_requires_record_version(self):
        data = self.correction_data()
        data.pop("expected_updated_at")

        response = self.client.post(self.update_url, data)

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "expected_updated_at",
            response.context["form"].errors,
        )

    def test_stale_correction_cannot_overwrite_newer_information(self):
        stale_data = self.correction_data(year_of_study="3")

        # Another administrator corrects the same enrollment before
        # the first administrator submits the previously opened form.
        EnrollmentService.update_enrollment(
            actor=self.admin,
            enrollment=self.enrollment,
            program=self.program,
            start_date=self.enrollment.start_date,
            expected_graduation_date=(
                self.enrollment.expected_graduation_date
            ),
            year_of_study=2,
        )

        response = self.client.post(
            self.update_url,
            stale_data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "This enrollment has changed",
        )

        self.enrollment.refresh_from_db()

        self.assertEqual(self.enrollment.year_of_study, 2)

    def test_service_rejects_outdated_record_version(self):
        outdated_version = (
            self.enrollment.updated_at - timedelta(seconds=1)
        )

        with self.assertRaises(ConflictError):
            EnrollmentService.update_enrollment(
                actor=self.admin,
                enrollment=self.enrollment,
                program=self.program,
                start_date=self.enrollment.start_date,
                expected_graduation_date=(
                    self.enrollment.expected_graduation_date
                ),
                year_of_study=3,
                expected_updated_at=outdated_version,
            )

        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.year_of_study, 1)