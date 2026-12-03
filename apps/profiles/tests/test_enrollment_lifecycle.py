"""Regression tests for academic enrollment lifecycle operations."""

from datetime import date

from django.test import Client, TestCase
from unittest.mock import patch
from django.urls import reverse
from django.db import IntegrityError, transaction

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

    def test_database_rejects_end_date_for_suspended_enrollment(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        # Even a direct queryset update must not persist an
        # end date on an enrollment that has not been closed.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentEnrollment.objects.filter(
                    pk=enrollment.pk,
                ).update(
                    end_date=date(2026, 11, 1),
                )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )
        self.assertIsNone(enrollment.end_date)
        self.assertFalse(enrollment.is_primary)
        
    def test_resume_requires_active_academic_year(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        AcademicYear.objects.filter(
            pk=self.academic_year.pk,
        ).update(is_active=False)

        with self.assertRaises(ValidationError) as error:
            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        self.assertIn(
            "academic_year",
            error.exception.message,
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )

    def test_resume_requires_available_program(self):
        enrollment = self.create_enrollment()

        EnrollmentService.defer_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        with self.assertRaises(ValidationError) as error:
            EnrollmentService.activate_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        self.assertIn(
            "program",
            error.exception.message,
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.DEFERRED,
        )

    def test_stale_lifecycle_confirmation_is_rejected(self):
        enrollment = self.create_enrollment()
        original_version = enrollment.updated_at

        EnrollmentService.update_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            program=self.program,
            start_date=enrollment.start_date,
            expected_graduation_date=None,
            year_of_study=2,
        )

        with self.assertRaises(ConflictError):
            EnrollmentService.suspend_enrollment(
                actor=self.admin,
                enrollment=enrollment,
                expected_updated_at=original_version,
            )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )
        self.assertEqual(enrollment.year_of_study, 2)
        self.assertTrue(enrollment.is_primary)

    def test_suspended_enrollment_can_be_withdrawn(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        EnrollmentService.withdraw_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 1, 1),
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.WITHDRAWN,
        )
        self.assertEqual(
            enrollment.end_date,
            date(2027, 1, 1),
        )
        self.assertFalse(enrollment.is_primary)

    def test_deferred_enrollment_can_be_withdrawn(self):
        enrollment = self.create_enrollment()

        EnrollmentService.defer_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        EnrollmentService.withdraw_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 1, 1),
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.WITHDRAWN,
        )

    def test_suspended_enrollment_cannot_be_completed(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        with self.assertRaises(ConflictError):
            EnrollmentService.complete_enrollment(
                actor=self.admin,
                enrollment=enrollment,
                end_date=date(2027, 1, 1),
            )

    def test_closed_enrollment_requires_end_date_at_database_level(self):
        enrollment = self.create_enrollment()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentEnrollment.objects.filter(
                    pk=enrollment.pk,
                ).update(
                    enrollment_status="COMPLETED",
                    is_primary=False,
                    end_date=None,
                )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    def test_database_rejects_non_active_primary_enrollment(self):
        enrollment = self.create_enrollment()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentEnrollment.objects.filter(
                    pk=enrollment.pk,
                ).update(
                    enrollment_status="SUSPENDED",
                    is_primary=True,
                )

    def test_database_rejects_invalid_end_date_ordering(self):
        enrollment = self.create_enrollment()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentEnrollment.objects.filter(
                    pk=enrollment.pk,
                ).update(
                    enrollment_status="COMPLETED",
                    is_primary=False,
                    end_date=enrollment.start_date,
                )

    def test_database_rejects_invalid_graduation_date_ordering(self):
        enrollment = self.create_enrollment()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StudentEnrollment.objects.filter(
                    pk=enrollment.pk,
                ).update(
                    expected_graduation_date=enrollment.start_date,
                )
                
    def operation_url(self, enrollment, action):
        return reverse(
            f"profiles:enrollment-{action}",
            args=[enrollment.pk],
        )

    def detail_url(self, enrollment):
        return reverse(
            "profiles:enrollment-detail",
            args=[enrollment.pk],
        )

    def test_active_enrollment_displays_valid_lifecycle_actions(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url(enrollment),
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            {
                action["key"]
                for action in response.context["lifecycle_actions"]
            },
            {"suspend", "defer", "complete", "withdraw"},
        )

        self.assertContains(
            response,
            'id="enrollment-suspend-modal"',
            count=1,
        )

        self.assertNotContains(
            response,
            'id="enrollment-activate-modal"',
        )

    def test_suspended_enrollment_displays_resume_and_withdraw(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url(enrollment),
        )

        self.assertEqual(
            {
                action["key"]
                for action in response.context["lifecycle_actions"]
            },
            {"activate", "withdraw"},
        )

    def test_closed_enrollment_has_no_lifecycle_actions(self):
        enrollment = self.create_enrollment()

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 6, 30),
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url(enrollment),
        )

        self.assertEqual(
            response.context["lifecycle_actions"],
            [],
        )

        self.assertContains(
            response,
            "This academic enrollment is closed.",
        )

    def test_admin_can_suspend_enrollment_through_post(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(enrollment, "suspend"),
            {
                "expected_updated_at": (
                    enrollment.updated_at.isoformat()
                ),
            },
        )

        self.assertRedirects(
            response,
            self.detail_url(enrollment),
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )
        self.assertFalse(enrollment.is_primary)

    def test_admin_can_complete_enrollment_through_post(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(enrollment, "complete"),
            {
                "expected_updated_at": (
                    enrollment.updated_at.isoformat()
                ),
                "end_date": "2027-06-30",
            },
        )

        self.assertRedirects(
            response,
            self.detail_url(enrollment),
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.COMPLETED,
        )
        self.assertEqual(
            enrollment.end_date,
            date(2027, 6, 30),
        )

    def test_closure_without_end_date_is_rejected(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(enrollment, "withdraw"),
            {
                "expected_updated_at": (
                    enrollment.updated_at.isoformat()
                ),
            },
            follow=True,
        )

        self.assertContains(
            response,
            "This field is required.",
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    def test_lifecycle_confirmation_requires_record_version(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(enrollment, "suspend"),
            {},
            follow=True,
        )

        self.assertContains(
            response,
            "The enrollment confirmation is missing or invalid",
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    def test_replayed_lifecycle_confirmation_is_rejected(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        data = {
            "expected_updated_at": (
                enrollment.updated_at.isoformat()
            ),
        }

        url = self.operation_url(
            enrollment,
            "suspend",
        )

        self.assertEqual(
            self.client.post(url, data).status_code,
            302,
        )

        response = self.client.post(
            url,
            data,
            follow=True,
        )

        self.assertContains(
            response,
            "This enrollment has changed",
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )

    def test_lifecycle_operations_reject_get_requests(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        for action in (
            "activate",
            "suspend",
            "defer",
            "complete",
            "withdraw",
        ):
            with self.subTest(action=action):
                response = self.client.get(
                    self.operation_url(enrollment, action),
                )

                self.assertEqual(response.status_code, 405)

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    def test_student_cannot_perform_lifecycle_operations(self):
        enrollment = self.create_enrollment()

        user = self.student.user
        user.is_claimed = True
        user.save(update_fields=["is_claimed"])

        self.client.force_login(user)

        for action in (
            "activate",
            "suspend",
            "defer",
            "complete",
            "withdraw",
        ):
            with self.subTest(action=action):
                response = self.client.post(
                    self.operation_url(enrollment, action),
                    {
                        "expected_updated_at": (
                            enrollment.updated_at.isoformat()
                        ),
                        "end_date": "2027-06-30",
                    },
                )

                self.assertEqual(response.status_code, 403)

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    def test_student_does_not_receive_lifecycle_controls(self):
        enrollment = self.create_enrollment()

        user = self.student.user
        user.is_claimed = True
        user.save(update_fields=["is_claimed"])

        self.client.force_login(user)

        response = self.client.get(
            self.detail_url(enrollment),
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            response.context["can_manage_lifecycle"],
        )

        self.assertNotContains(
            response,
            'id="enrollment-suspend-modal"',
        )

    def test_lifecycle_operation_requires_csrf(self):
        enrollment = self.create_enrollment()

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operation_url = self.operation_url(
            enrollment,
            "suspend",
        )

        data = {
            "expected_updated_at": (
                enrollment.updated_at.isoformat()
            ),
        }

        response = client.post(
            operation_url,
            data,
        )

        self.assertEqual(response.status_code, 403)

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        response = client.get(
            self.detail_url(enrollment),
        )

        self.assertContains(
            response,
            'name="csrfmiddlewaretoken"',
        )

        data["csrfmiddlewaretoken"] = str(
            response.context["csrf_token"],
        )

        response = client.post(
            operation_url,
            data,
        )

        self.assertEqual(response.status_code, 302)

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.SUSPENDED,
        )
  
    # ---------------------------------------------------------
    # PRIMARY ENROLLMENT MANAGEMENT
    # ---------------------------------------------------------

    def primary_confirmation(self, enrollment):
        """Capture the target and existing primary record versions."""
        enrollment.refresh_from_db()

        current_primary = (
            StudentEnrollment.objects
            .for_student(enrollment.student_id)
            .for_academic_year(enrollment.academic_year_id)
            .primary_active()
            .first()
        )

        return {
            "expected_updated_at": (
                enrollment.updated_at.isoformat()
            ),
            "expected_primary_id": (
                current_primary.pk if current_primary else 0
            ),
            "expected_primary_updated_at": (
                current_primary.updated_at.isoformat()
                if current_primary
                else ""
            ),
        }

    def test_non_primary_enrollment_displays_primary_action(self):
        primary = self.create_enrollment()
        target = self.create_enrollment(is_primary=False)

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url(target),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_set_primary"])

        self.assertEqual(
            response.context["current_primary"],
            primary,
        )

        self.assertContains(
            response,
            'id="setPrimaryEnrollmentModal"',
            count=1,
        )

    def test_existing_primary_does_not_display_primary_action(self):
        enrollment = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.get(
            self.detail_url(enrollment),
        )

        self.assertFalse(response.context["can_set_primary"])

        self.assertNotContains(
            response,
            'id="setPrimaryEnrollmentModal"',
        )

    def test_primary_enrollment_can_be_designated(self):
        enrollment = self.create_enrollment(is_primary=False)

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(enrollment, "set-primary"),
            self.primary_confirmation(enrollment),
        )

        self.assertRedirects(
            response,
            self.detail_url(enrollment),
        )

        enrollment.refresh_from_db()

        self.assertTrue(enrollment.is_primary)

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

    def test_primary_replacement_preserves_both_enrollments(self):
        original = self.create_enrollment()
        replacement = self.create_enrollment(is_primary=False)

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(replacement, "set-primary"),
            self.primary_confirmation(replacement),
        )

        self.assertRedirects(
            response,
            self.detail_url(replacement),
        )

        original.refresh_from_db()
        replacement.refresh_from_db()

        self.assertFalse(original.is_primary)
        self.assertTrue(replacement.is_primary)

        for enrollment in (original, replacement):
            self.assertEqual(
                enrollment.enrollment_status,
                StudentEnrollment.EnrollmentStatus.ACTIVE,
            )

            self.assertIsNone(enrollment.end_date)

        self.assertEqual(
            StudentEnrollment.objects
            .for_student(self.student)
            .for_academic_year(self.academic_year)
            .primary_active()
            .count(),
            1,
        )

    def test_primary_replacement_does_not_affect_other_years(self):
        original = self.create_enrollment()
        replacement = self.create_enrollment(is_primary=False)

        later_year = AcademicYear.objects.create(
            name="2027/2028",
            start_date=date(2027, 9, 1),
            end_date=date(2028, 8, 31),
            is_active=True,
            is_current=False,
        )

        later_enrollment = EnrollmentService.create_enrollment(
            actor=self.admin,
            student=self.student,
            program=self.program,
            academic_year=later_year,
            start_date=date(2027, 9, 1),
            year_of_study=2,
        )

        EnrollmentService.set_primary_enrollment(
            actor=self.admin,
            enrollment=replacement,
        )

        original.refresh_from_db()
        replacement.refresh_from_db()
        later_enrollment.refresh_from_db()

        self.assertFalse(original.is_primary)
        self.assertTrue(replacement.is_primary)
        self.assertTrue(later_enrollment.is_primary)

    def test_non_active_enrollment_cannot_become_primary(self):
        enrollment = self.create_enrollment()

        EnrollmentService.suspend_enrollment(
            actor=self.admin,
            enrollment=enrollment,
        )

        with self.assertRaises(ValidationError):
            EnrollmentService.set_primary_enrollment(
                actor=self.admin,
                enrollment=enrollment,
            )

        enrollment.refresh_from_db()
        self.assertFalse(enrollment.is_primary)

    def test_primary_replacement_requires_confirmation(self):
        enrollment = self.create_enrollment(is_primary=False)

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(enrollment, "set-primary"),
            {},
            follow=True,
        )

        self.assertContains(
            response,
            "The enrollment confirmation is missing or invalid",
        )

        enrollment.refresh_from_db()

        self.assertFalse(enrollment.is_primary)

    def test_primary_confirmation_rejects_changed_target(self):
        target = self.create_enrollment(is_primary=False)

        confirmation = self.primary_confirmation(target)

        EnrollmentService.update_enrollment(
            actor=self.admin,
            enrollment=target,
            program=self.program,
            start_date=target.start_date,
            expected_graduation_date=None,
            year_of_study=2,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(target, "set-primary"),
            confirmation,
            follow=True,
        )

        self.assertContains(
            response,
            "The selected enrollment has changed.",
        )

        target.refresh_from_db()

        self.assertFalse(target.is_primary)
        self.assertEqual(target.year_of_study, 2)

    def test_primary_confirmation_rejects_changed_existing_primary(self):
        original = self.create_enrollment()
        target = self.create_enrollment(is_primary=False)
        competing = self.create_enrollment(is_primary=False)

        confirmation = self.primary_confirmation(target)

        # Another administrator changes the primary enrollment
        # without modifying the original confirmation's target.
        EnrollmentService.set_primary_enrollment(
            actor=self.admin,
            enrollment=competing,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(target, "set-primary"),
            confirmation,
            follow=True,
        )

        self.assertContains(
            response,
            "The primary enrollment has changed",
        )

        original.refresh_from_db()
        target.refresh_from_db()
        competing.refresh_from_db()

        self.assertFalse(original.is_primary)
        self.assertFalse(target.is_primary)
        self.assertTrue(competing.is_primary)

    def test_primary_confirmation_rejects_newly_created_primary(self):
        target = self.create_enrollment(is_primary=False)

        confirmation = self.primary_confirmation(target)

        self.assertEqual(
            confirmation["expected_primary_id"],
            0,
        )

        new_primary = self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.operation_url(target, "set-primary"),
            confirmation,
            follow=True,
        )

        self.assertContains(
            response,
            "The primary enrollment has changed",
        )

        target.refresh_from_db()
        new_primary.refresh_from_db()

        self.assertFalse(target.is_primary)
        self.assertTrue(new_primary.is_primary)

    def test_primary_replacement_rolls_back_on_failure(self):
        original = self.create_enrollment()
        replacement = self.create_enrollment(is_primary=False)

        # Simulate validation failure after releasing the original
        # primary but before successfully promoting its replacement.
        with patch.object(
            EnrollmentService,
            "_save",
            side_effect=ValidationError(
                "Simulated enrollment validation failure.",
            ),
        ):
            with self.assertRaises(ValidationError):
                EnrollmentService.set_primary_enrollment(
                    actor=self.admin,
                    enrollment=replacement,
                )

        original.refresh_from_db()
        replacement.refresh_from_db()

        self.assertTrue(original.is_primary)
        self.assertFalse(replacement.is_primary)

    def test_student_cannot_designate_primary_enrollment(self):
        enrollment = self.create_enrollment(is_primary=False)

        user = self.student.user
        user.is_claimed = True
        user.save(update_fields=["is_claimed"])

        self.client.force_login(user)

        response = self.client.get(
            self.detail_url(enrollment),
        )

        self.assertFalse(response.context["can_set_primary"])

        self.assertNotContains(
            response,
            'id="setPrimaryEnrollmentModal"',
        )

        response = self.client.post(
            self.operation_url(enrollment, "set-primary"),
            self.primary_confirmation(enrollment),
        )

        self.assertEqual(response.status_code, 403)

        enrollment.refresh_from_db()
        self.assertFalse(enrollment.is_primary)
              
                        