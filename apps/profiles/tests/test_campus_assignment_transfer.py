"""
Integration tests for academic campus transfers.

Verify authorization, atomic history preservation, destination-local
arrival interpretation and stale-submission protection.
"""

from datetime import date, datetime, timedelta
from datetime import timezone as datetime_timezone
from zoneinfo import ZoneInfo

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.exceptions import ConflictError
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
class CampusPlacementTransferTests(TestCase):
    """Exercise campus transfers through the real administrative views."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-transfer@example.com",
            password="CampusTransferPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student("TRANS001")
        cls.other_student = cls.create_student("TRANS002")

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1990, 1, 1),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.university = University.objects.create(
            code="UNI",
            name="Test University",
        )

        cls.campus = cls.create_campus(
            code="MAIN",
            name="Main Campus",
            timezone_name="Asia/Shanghai",
        )

        cls.destination = cls.create_campus(
            code="SECOND",
            name="Second Campus",
            timezone_name="Asia/Tokyo",
        )

        cls.third_campus = cls.create_campus(
            code="THIRD",
            name="Third Campus",
            timezone_name="Asia/Shanghai",
        )

        cls.inactive_campus = cls.create_campus(
            code="INACTIVE",
            name="Inactive Campus",
            timezone_name="Asia/Shanghai",
            is_active=False,
        )

        cls.year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.other_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=False,
        )

        cls.source_arrival = datetime(
            2025, 9, 2, 1, 15, 29,
            tzinfo=datetime_timezone.utc,
        )

        cls.source = CampusAssignmentService.assign_student(
            actor=cls.admin,
            student=cls.student,
            campus=cls.campus,
            academic_year=cls.year,
            start_date=cls.year.start_date,
            campus_arrival_date=cls.source_arrival,
            reason="Original academic placement",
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
            nationality="LR",
            gender=cls.gender,
        )

    @classmethod
    def create_campus(
        cls,
        *,
        code,
        name,
        timezone_name,
        is_active=True,
    ):
        return Campus.objects.create(
            university=cls.university,
            code=code,
            name=name,
            address="University Road",
            city="Test City",
            province="Test Province",
            country="CN",
            timezone=timezone_name,
            is_active=is_active,
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.detail_url = reverse(
            "profiles:campus-assignment-detail",
            args=[self.source.pk],
        )

        self.transfer_url = reverse(
            "profiles:campus-assignment-transfer",
            args=[self.source.pk],
        )

    # ---------------------------------------------------------
    # FIXTURE HELPERS
    # ---------------------------------------------------------

    def transfer_data(self, **overrides):
        """
        Open the actual form before constructing the submission.

        This captures the signed destination configuration and
        placement version exactly as an administrator receives them.
        """
        response = self.client.get(self.transfer_url)

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        data = {
            "new_campus": self.destination.pk,
            "start_date": "2025-10-01",
            "campus_arrival_date": "",
            "reason": "Academic department relocation",
            "expected_updated_at": (
                form.initial["expected_updated_at"]
            ),
            "destination_timezone_snapshot": (
                form.initial["destination_timezone_snapshot"]
            ),
        }

        data.update(overrides)

        return data

    def get_active_placement(self):
        """Return the student's sole active placement."""
        return (
            StudentAssignCampus.objects
            .for_student(self.student)
            .active()
            .get()
        )

    def assert_source_unchanged(self):
        """Verify a rejected transfer has not closed the source."""
        self.source.refresh_from_db()

        self.assertEqual(
            self.source.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertIsNone(self.source.end_date)

        self.assertEqual(
            self.source.campus_arrival_date,
            self.source_arrival,
        )

        self.assertEqual(
            self.get_active_placement(),
            self.source,
        )

        self.assertEqual(
            StudentAssignCampus.objects
            .for_student(self.student)
            .count(),
            1,
        )

    # ---------------------------------------------------------
    # FORM PRESENTATION
    # ---------------------------------------------------------

    def test_admin_detail_contains_transfer_action(self):
        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            f'href="{self.transfer_url}"',
        )

        self.assertTrue(
            response.context["can_transfer_placement"],
        )

    def test_transfer_form_excludes_source_and_inactive_campuses(self):
        response = self.client.get(self.transfer_url)

        self.assertTemplateUsed(
            response,
            "profiles/campus_assignments/transfer.html",
        )

        form = response.context["form"]

        self.assertCountEqual(
            list(form.fields["new_campus"].queryset),
            [self.destination, self.third_campus],
        )

        self.assertContains(response, "Asia/Tokyo")

        self.assertNotIn("student", form.fields)
        self.assertFalse(form.fields["academic_year"].required)
        self.assertNotIn("status", form.fields)
        self.assertNotIn("end_date", form.fields)

    # ---------------------------------------------------------
    # SUCCESSFUL TRANSFER
    # ---------------------------------------------------------

    def test_successful_transfer_preserves_source_history(self):
        response = self.client.post(
            self.transfer_url,
            self.transfer_data(),
        )

        destination = self.get_active_placement()

        self.assertRedirects(
            response,
            reverse(
                "profiles:campus-assignment-detail",
                args=[destination.pk],
            ),
        )

        self.source.refresh_from_db()

        self.assertEqual(
            self.source.status,
            StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        )

        self.assertEqual(
            self.source.end_date,
            destination.start_date,
        )

        self.assertEqual(self.source.campus, self.campus)
        self.assertEqual(self.source.academic_year, self.year)

        self.assertEqual(
            self.source.campus_arrival_date,
            self.source_arrival,
        )

        self.assertEqual(
            self.source.reason,
            "Original academic placement",
        )

        self.assertEqual(destination.campus, self.destination)
        self.assertEqual(destination.student, self.student)
        self.assertIsNone(destination.academic_year_id)

        self.assertEqual(
            destination.reason,
            "Academic department relocation",
        )

        self.assertIsNone(destination.end_date)
        self.assertIsNone(destination.campus_arrival_date)

        self.assertEqual(
            self.student.current_campus_assignment,
            destination,
        )

        self.assertEqual(
            StudentAssignCampus.objects
            .for_student(self.student)
            .count(),
            2,
        )

    def test_destination_arrival_uses_destination_timezone(self):
        response = self.client.post(
            self.transfer_url,
            self.transfer_data(
                campus_arrival_date="2025-10-02T09:15:29",
            ),
        )

        self.assertEqual(response.status_code, 302)

        destination = self.get_active_placement()

        # Tokyo is UTC+09:00. The same wall-clock time in
        # Shanghai would represent a different instant.
        self.assertEqual(
            destination.campus_arrival_date,
            datetime(
                2025, 10, 2, 0, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

        self.source.refresh_from_db()

        self.assertEqual(
            self.source.campus_arrival_date,
            self.source_arrival,
        )

    def test_transfer_accepts_classification_and_ignores_tampered_ownership_fields(self):
        response = self.client.post(
            self.transfer_url,
            self.transfer_data(
                student=self.other_student.pk,
                academic_year=self.other_year.pk,
                status="ENDED",
                end_date="2025-11-01",
            ),
        )

        self.assertEqual(response.status_code, 302)

        destination = self.get_active_placement()

        self.assertEqual(destination.student, self.student)
        self.assertEqual(destination.academic_year, self.other_year)
        self.source.refresh_from_db()
        self.assertEqual(self.source.academic_year, self.year)
        self.assertIsNone(destination.end_date)

        self.assertFalse(
            self.other_student.campus_assignments.exists(),
        )

    # ---------------------------------------------------------
    # INVALID DESTINATION AND EFFECTIVE DATE
    # ---------------------------------------------------------

    def test_same_campus_transfer_is_rejected(self):
        response = self.client.post(
            self.transfer_url,
            self.transfer_data(
                new_campus=self.campus.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "new_campus",
            response.context["form"].errors,
        )

        self.assert_source_unchanged()

    def test_inactive_destination_is_rejected(self):
        response = self.client.post(
            self.transfer_url,
            self.transfer_data(
                new_campus=self.inactive_campus.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "new_campus",
            response.context["form"].errors,
        )

        self.assert_source_unchanged()

    def test_transfer_date_must_follow_source_start_date(self):
        for invalid_date in (
            "2025-09-01",
            "2025-08-31",
        ):
            with self.subTest(start_date=invalid_date):
                response = self.client.post(
                    self.transfer_url,
                    self.transfer_data(
                        start_date=invalid_date,
                    ),
                )

                self.assertEqual(response.status_code, 200)

                self.assertIn(
                    "start_date",
                    response.context["form"].errors,
                )

                self.assert_source_unchanged()

    def test_future_destination_arrival_is_rejected(self):
        future_local = timezone.localtime(
            timezone.now() + timedelta(days=1),
            ZoneInfo(self.destination.timezone),
        )

        response = self.client.post(
            self.transfer_url,
            self.transfer_data(
                campus_arrival_date=future_local.strftime(
                    "%Y-%m-%dT%H:%M:%S",
                ),
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "campus_arrival_date",
            response.context["form"].errors,
        )

        self.assert_source_unchanged()

    def test_inactive_year_is_rejected_when_selected_but_does_not_block_transfer(self):
        data = self.transfer_data(academic_year=self.year.pk)

        # The form was opened before the year became inactive.
        AcademicYear.objects.filter(
            pk=self.year.pk,
        ).update(
            is_current=False,
            is_active=False,
        )

        response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn("academic_year", response.context["form"].errors)
        self.assert_source_unchanged()
        data.pop("academic_year")
        self.assertEqual(self.client.post(self.transfer_url, data).status_code, 302)
        self.assertIsNone(self.get_active_placement().academic_year_id)

    # ---------------------------------------------------------
    # STALE CONFIRMATION PROTECTION
    # ---------------------------------------------------------

    def test_missing_source_version_is_rejected(self):
        data = self.transfer_data()
        data.pop("expected_updated_at")

        response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "expected_updated_at",
            response.context["form"].errors,
        )

        self.assert_source_unchanged()

    def test_stale_transfer_after_arrival_correction_is_rejected(self):
        data = self.transfer_data()

        corrected_arrival = (
            self.source_arrival + timedelta(minutes=10)
        )

        corrected = CampusAssignmentService.record_arrival(
            actor=self.admin,
            assignment=self.source,
            campus_arrival_date=corrected_arrival,
        )

        response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "This campus placement has changed",
        )

        self.source.refresh_from_db()

        self.assertEqual(
            self.source.campus_arrival_date,
            corrected_arrival,
        )

        self.assertEqual(
            self.source.updated_at,
            corrected.updated_at,
        )

        self.assertEqual(
            self.get_active_placement(),
            self.source,
        )

    def test_replayed_transfer_cannot_transfer_new_placement(self):
        data = self.transfer_data()

        first_response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(first_response.status_code, 302)

        destination = self.get_active_placement()

        # Replay the original request with a different destination.
        # It must not act on the newly created active placement.
        data["new_campus"] = self.third_campus.pk

        second_response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(second_response.status_code, 200)

        self.assertTrue(
            second_response.context["form"].non_field_errors(),
        )

        self.assertEqual(
            self.get_active_placement(),
            destination,
        )

        self.assertEqual(
            StudentAssignCampus.objects
            .for_student(self.student)
            .count(),
            2,
        )

    def test_changed_destination_timezone_invalidates_confirmation(self):
        data = self.transfer_data(
            campus_arrival_date="2025-10-02T09:15:29",
        )

        Campus.objects.filter(
            pk=self.destination.pk,
        ).update(timezone="Asia/Shanghai")

        response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "new_campus",
            response.context["form"].errors,
        )

        self.assert_source_unchanged()

    def test_modified_timezone_snapshot_is_rejected(self):
        data = self.transfer_data()

        data["destination_timezone_snapshot"] += "-modified"

        response = self.client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "destination_timezone_snapshot",
            response.context["form"].errors,
        )

        self.assert_source_unchanged()

    def test_service_rechecks_destination_timezone_under_lock(self):
        original_timezone = self.destination.timezone

        Campus.objects.filter(
            pk=self.destination.pk,
        ).update(timezone="Asia/Shanghai")

        with self.assertRaises(ConflictError):
            CampusAssignmentService.transfer_student(
                actor=self.admin,
                student=self.student,
                new_campus=self.destination,
                academic_year=self.year,
                start_date=date(2025, 10, 1),
                expected_assignment_id=self.source.pk,
                expected_updated_at=self.source.updated_at,
                expected_destination_timezone=original_timezone,
            )

        self.assert_source_unchanged()

    # ---------------------------------------------------------
    # HISTORICAL PLACEMENTS
    # ---------------------------------------------------------

    def test_ended_placement_does_not_offer_transfer(self):
        CampusAssignmentService.end_assignment(
            actor=self.admin,
            assignment=self.source,
            end_date=date(2025, 10, 1),
        )

        response = self.client.get(self.detail_url)

        self.assertFalse(
            response.context["can_transfer_placement"],
        )

        self.assertNotContains(
            response,
            f'href="{self.transfer_url}"',
        )

        response = self.client.get(self.transfer_url)

        self.assertRedirects(
            response,
            self.detail_url,
        )

    # ---------------------------------------------------------
    # AUTHORIZATION AND REQUEST SECURITY
    # ---------------------------------------------------------

    def test_students_and_staff_cannot_transfer_placements(self):
        data = self.transfer_data()

        for actor in (
            self.student.user,
            self.other_student.user,
            self.staff,
        ):
            with self.subTest(actor=actor.pk):
                self.client.force_login(actor)

                self.assertEqual(
                    self.client.get(
                        self.transfer_url,
                    ).status_code,
                    403,
                )

                self.assertEqual(
                    self.client.post(
                        self.transfer_url,
                        data,
                    ).status_code,
                    403,
                )

        self.assert_source_unchanged()

    def test_student_detail_does_not_offer_transfer_action(self):
        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertFalse(
            response.context["can_transfer_placement"],
        )

        self.assertNotContains(
            response,
            f'href="{self.transfer_url}"',
        )

    def test_transfer_requires_csrf_protection(self):
        data = self.transfer_data()

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        response = client.post(
            self.transfer_url,
            data,
        )

        self.assertEqual(response.status_code, 403)

        self.assert_source_unchanged()
