"""
Integration tests for academic campus placement closure.

Verify authorized lifecycle transitions, historical record preservation,
effective-date validation and stale-confirmation protection.
"""

from datetime import date, datetime, timedelta
from datetime import timezone as datetime_timezone

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.exceptions import ConflictError, PermissionDenied
from apps.core.models.gender_model import Gender

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)

from apps.university.models import University


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class CampusPlacementEndTests(TestCase):
    """Exercise placement closure through the real administrative views."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-end@example.com",
            password="CampusEndPassword123!",
        )

        gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        student_user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        student_user.is_claimed = True
        student_user.save(update_fields=["is_claimed"])

        cls.student = Student.objects.create(
            user=student_user,
            student_id="END001",
            first_name="Test",
            last_name="Student",
            nationality="LR",
            gender=gender,
        )

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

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
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.original_arrival = datetime(
            2025, 9, 2, 1, 15, 29,
            tzinfo=datetime_timezone.utc,
        )

        cls.placement = CampusAssignmentService.assign_student(
            actor=cls.admin,
            student=cls.student,
            campus=cls.campus,
            academic_year=cls.year,
            start_date=cls.year.start_date,
            campus_arrival_date=cls.original_arrival,
            reason="Original academic placement",
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.detail_url = reverse(
            "profiles:campus-assignment-detail",
            args=[self.placement.pk],
        )

        self.end_url = reverse(
            "profiles:campus-assignment-end",
            args=[self.placement.pk],
        )

        self.transfer_url = reverse(
            "profiles:campus-assignment-transfer",
            args=[self.placement.pk],
        )

        self.arrival_url = reverse(
            "profiles:campus-assignment-arrival",
            args=[self.placement.pk],
        )

    # ---------------------------------------------------------
    # FIXTURE HELPERS
    # ---------------------------------------------------------

    def end_data(self, **overrides):
        """Capture confirmation values from the actual closure form."""
        response = self.client.get(self.end_url)

        self.assertEqual(response.status_code, 200)

        data = {
            "end_date": "2025-10-01",
            "reason": "",
            "expected_updated_at": (
                response.context["form"]
                .initial["expected_updated_at"]
            ),
        }

        data.update(overrides)

        return data

    def assert_placement_active(self):
        """Confirm a rejected operation has not closed the placement."""
        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertIsNone(self.placement.end_date)

        self.assertEqual(
            self.placement.campus_arrival_date,
            self.original_arrival,
        )

    def close_placement(self):
        """Close the source directly through the domain service."""
        return CampusAssignmentService.end_assignment(
            actor=self.admin,
            assignment=self.placement,
            end_date=date(2025, 10, 1),
        )

    # ---------------------------------------------------------
    # FORM PRESENTATION
    # ---------------------------------------------------------

    def test_admin_detail_contains_end_placement_action(self):
        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            f'href="{self.end_url}"',
        )

        self.assertTrue(
            response.context["can_end_placement"],
        )

    def test_end_form_contains_read_only_placement_context(self):
        response = self.client.get(self.end_url)

        self.assertTemplateUsed(
            response,
            "profiles/campus_assignments/end.html",
        )

        self.assertEqual(
            response.context["campus_assignment"],
            self.placement,
        )

        form = response.context["form"]

        self.assertEqual(
            form.initial["expected_updated_at"],
            self.placement.updated_at.isoformat(),
        )

        for field in (
            "student",
            "campus",
            "academic_year",
            "status",
            "start_date",
        ):
            self.assertNotIn(field, form.fields)

        self.assertContains(
            response,
            "Original academic placement",
        )

    def test_get_request_does_not_close_placement(self):
        response = self.client.get(self.end_url)

        self.assertEqual(response.status_code, 200)

        self.assert_placement_active()

    # ---------------------------------------------------------
    # SUCCESSFUL CLOSURE
    # ---------------------------------------------------------

    def test_successful_closure_preserves_historical_record(self):
        original = (
            StudentAssignCampus.objects
            .filter(pk=self.placement.pk)
            .values()
            .get()
        )

        response = self.client.post(
            self.end_url,
            self.end_data(),
        )

        self.assertRedirects(response, self.detail_url)

        updated = (
            StudentAssignCampus.objects
            .filter(pk=self.placement.pk)
            .values()
            .get()
        )

        self.assertEqual(
            updated["status"],
            StudentAssignCampus.AssignmentStatus.ENDED,
        )

        self.assertEqual(
            updated["end_date"],
            date(2025, 10, 1),
        )

        # All other persisted values must remain unchanged.
        for field, value in original.items():
            if field in {"status", "end_date", "updated_at"}:
                continue

            self.assertEqual(
                updated[field],
                value,
                f"Unexpected change to {field}",
            )

        self.assertIsNone(
            self.student.current_campus_assignment,
        )

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

    def test_blank_reason_preserves_original_reason(self):
        response = self.client.post(
            self.end_url,
            self.end_data(reason="   "),
        )

        self.assertEqual(response.status_code, 302)

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.reason,
            "Original academic placement",
        )

    def test_explicit_replacement_reason_is_saved(self):
        response = self.client.post(
            self.end_url,
            self.end_data(
                reason="  Academic placement completed  ",
            ),
        )

        self.assertEqual(response.status_code, 302)

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.reason,
            "Academic placement completed",
        )

    def test_ended_placement_remains_available_for_arrival_correction(self):
        self.close_placement()

        response = self.client.get(self.detail_url)

        self.assertFalse(
            response.context["can_end_placement"],
        )

        self.assertFalse(
            response.context["can_transfer_placement"],
        )

        self.assertTrue(
            response.context["can_record_arrival"],
        )

        self.assertNotContains(
            response,
            f'href="{self.end_url}"',
        )

        self.assertNotContains(
            response,
            f'href="{self.transfer_url}"',
        )

        self.assertContains(
            response,
            f'href="{self.arrival_url}"',
        )

    # ---------------------------------------------------------
    # EFFECTIVE-DATE VALIDATION
    # ---------------------------------------------------------

    def test_missing_end_date_is_rejected(self):
        response = self.client.post(
            self.end_url,
            self.end_data(end_date=""),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "end_date",
            response.context["form"].errors,
        )

        self.assert_placement_active()

    def test_end_date_must_be_after_start_date(self):
        for invalid_date in (
            "2025-09-01",
            "2025-08-31",
        ):
            with self.subTest(end_date=invalid_date):
                response = self.client.post(
                    self.end_url,
                    self.end_data(end_date=invalid_date),
                )

                self.assertEqual(response.status_code, 200)

                self.assertIn(
                    "end_date",
                    response.context["form"].errors,
                )

                self.assert_placement_active()

    # ---------------------------------------------------------
    # INACTIVE ACADEMIC REFERENCES
    # ---------------------------------------------------------

    def test_placement_can_end_in_an_inactive_academic_year(self):
        AcademicYear.objects.filter(
            pk=self.year.pk,
        ).update(
            is_current=False,
            is_active=False,
        )

        response = self.client.get(self.detail_url)

        self.assertTrue(
            response.context["can_end_placement"],
        )

        # Inactive year classification does not restrict placement actions.
        self.assertTrue(
            response.context["can_transfer_placement"],
        )

        response = self.client.post(
            self.end_url,
            self.end_data(),
        )

        self.assertRedirects(response, self.detail_url)

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ENDED,
        )

    def test_placement_can_end_at_an_inactive_campus(self):
        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(is_active=False)

        response = self.client.post(
            self.end_url,
            self.end_data(),
        )

        self.assertRedirects(response, self.detail_url)

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ENDED,
        )

    # ---------------------------------------------------------
    # STALE CONFIRMATION AND REPEATED SUBMISSIONS
    # ---------------------------------------------------------

    def test_missing_confirmation_version_is_rejected(self):
        data = self.end_data()

        data.pop("expected_updated_at")

        response = self.client.post(self.end_url, data)

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "expected_updated_at",
            response.context["form"].errors,
        )

        self.assert_placement_active()

    def test_stale_closure_after_arrival_correction_is_rejected(self):
        stale_data = self.end_data()

        corrected_arrival = (
            self.original_arrival + timedelta(minutes=10)
        )

        corrected = CampusAssignmentService.record_arrival(
            actor=self.admin,
            assignment=self.placement,
            campus_arrival_date=corrected_arrival,
        )

        response = self.client.post(
            self.end_url,
            stale_data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "This campus placement has changed",
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertEqual(
            self.placement.campus_arrival_date,
            corrected_arrival,
        )

        self.assertEqual(
            self.placement.updated_at,
            corrected.updated_at,
        )

        self.assertIsNone(self.placement.end_date)

    def test_repeated_closure_cannot_rewrite_historical_record(self):
        data = self.end_data()

        first_response = self.client.post(
            self.end_url,
            data,
        )

        self.assertEqual(first_response.status_code, 302)

        self.placement.refresh_from_db()

        original_version = self.placement.updated_at

        data["end_date"] = "2025-11-01"

        second_response = self.client.post(
            self.end_url,
            data,
        )

        self.assertEqual(second_response.status_code, 200)

        self.assertTrue(
            second_response.context["form"].non_field_errors(),
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.end_date,
            date(2025, 10, 1),
        )

        self.assertEqual(
            self.placement.updated_at,
            original_version,
        )

    def test_stale_closure_cannot_end_transfer_destination(self):
        stale_data = self.end_data()

        destination = CampusAssignmentService.transfer_student(
            actor=self.admin,
            student=self.student,
            new_campus=self.destination,
            academic_year=self.year,
            start_date=date(2025, 10, 1),
            expected_assignment_id=self.placement.pk,
            expected_updated_at=self.placement.updated_at,
        )

        original_version = destination.updated_at

        response = self.client.post(
            self.end_url,
            stale_data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["form"].non_field_errors(),
        )

        destination.refresh_from_db()
        self.placement.refresh_from_db()

        self.assertEqual(
            destination.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertEqual(
            destination.updated_at,
            original_version,
        )

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        )

    def test_service_rejects_stale_version_under_lock(self):
        original_version = self.placement.updated_at

        CampusAssignmentService.record_arrival(
            actor=self.admin,
            assignment=self.placement,
            campus_arrival_date=(
                self.original_arrival + timedelta(minutes=5)
            ),
        )

        with self.assertRaises(ConflictError):
            CampusAssignmentService.end_assignment(
                actor=self.admin,
                assignment=self.placement,
                end_date=date(2025, 10, 1),
                expected_updated_at=original_version,
            )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertIsNone(self.placement.end_date)

    # ---------------------------------------------------------
    # AUTHORIZATION AND REQUEST SECURITY
    # ---------------------------------------------------------

    def test_closed_placement_get_redirects_to_details(self):
        self.close_placement()

        response = self.client.get(self.end_url)

        self.assertRedirects(
            response,
            self.detail_url,
        )

    def test_students_and_staff_cannot_end_placements(self):
        data = self.end_data()

        for actor in (
            self.student.user,
            self.staff,
        ):
            with self.subTest(actor=actor.pk):
                self.client.force_login(actor)

                self.assertEqual(
                    self.client.get(self.end_url).status_code,
                    403,
                )

                self.assertEqual(
                    self.client.post(
                        self.end_url,
                        data,
                    ).status_code,
                    403,
                )

        self.assert_placement_active()

    def test_direct_service_requires_admin(self):
        with self.assertRaises(PermissionDenied):
            CampusAssignmentService.end_assignment(
                actor=self.student.user,
                assignment=self.placement,
                end_date=date(2025, 10, 1),
            )

        self.assert_placement_active()

    def test_student_detail_does_not_offer_end_action(self):
        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertFalse(
            response.context["can_end_placement"],
        )

        self.assertNotContains(
            response,
            f'href="{self.end_url}"',
        )

    def test_closure_requires_csrf_protection(self):
        data = self.end_data()

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        response = client.post(self.end_url, data)

        self.assertEqual(response.status_code, 403)

        self.assert_placement_active()
