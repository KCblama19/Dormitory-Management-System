"""
Integration tests for campus placement details and arrival corrections.

Verify authorized reads, campus-local datetime interpretation,
historical record preservation and stale-submission protection.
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
class CampusPlacementArrivalTests(TestCase):
    """Exercise real campus placement and arrival workflows."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-arrival@example.com",
            password="CampusArrivalPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student(
            "0000000001",
            "Amara",
            "Mensah",
        )

        cls.other_student = cls.create_student(
            "0000000002",
            "Daniel",
            "Johnson",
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

        cls.placement = CampusAssignmentService.assign_student(
            actor=cls.admin,
            student=cls.student,
            campus=cls.campus,
            academic_year=cls.year,
            start_date=cls.year.start_date,
            reason="Initial campus placement",
        )

    @classmethod
    def create_student(
        cls,
        student_id,
        first_name,
        last_name,
    ):
        user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )

        user.is_claimed = True
        user.save(update_fields=["is_claimed"])

        return Student.objects.create(
            user=user,
            student_id=student_id,
            first_name=first_name,
            last_name=last_name,
            nationality="LR",
            gender=cls.gender,
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.detail_url = reverse(
            "profiles:campus-assignment-detail",
            args=[self.placement.pk],
        )

        self.arrival_url = reverse(
            "profiles:campus-assignment-arrival",
            args=[self.placement.pk],
        )

        self.profile_url = reverse(
            "profiles:student-detail",
            args=[self.student.pk],
        )

    def arrival_data(self, **overrides):
        """Build a submission with the latest confirmation values."""
        self.placement.refresh_from_db()

        data = {
            "campus_arrival_date": "2025-09-02T09:15:29",
            "expected_updated_at": (
                self.placement.updated_at.isoformat()
            ),
            "expected_campus_timezone": (
                self.placement.campus.timezone
            ),
        }

        data.update(overrides)

        return data

    def record_existing_arrival(self):
        """Store an existing arrival through the real service."""
        return CampusAssignmentService.record_arrival(
            actor=self.admin,
            assignment=self.placement,
            campus_arrival_date=datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

    # ---------------------------------------------------------
    # DETAIL PRESENTATION AND AUTHORIZATION
    # ---------------------------------------------------------

    def test_admin_can_view_placement_details(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/campus_assignments/detail.html",
        )

        self.assertContains(response, self.student.full_name)
        self.assertContains(response, self.campus.name)
        self.assertContains(response, self.year.name)
        self.assertContains(response, "Record arrival")

        self.assertTrue(
            response.context["can_record_arrival"],
        )

        self.assertTrue(
            response.context["is_current_placement"],
        )

    def test_student_can_view_own_placement(self):
        self.client.force_login(self.student.user)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            response.context["can_record_arrival"],
        )

        self.assertNotContains(
            response,
            f'href="{self.arrival_url}"',
        )

    def test_student_cannot_view_another_students_placement(self):
        self.client.force_login(
            self.other_student.user,
        )

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 404)

    def test_staff_cannot_view_academic_placement(self):
        self.client.force_login(self.staff)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 403)

    def test_student_profile_contains_placement_detail_link(self):
        for actor in (
            self.admin,
            self.student.user,
        ):
            with self.subTest(actor=actor.pk):
                self.client.force_login(actor)

                response = self.client.get(
                    self.profile_url,
                )

                self.assertContains(
                    response,
                    f'href="{self.detail_url}"',
                )

                self.assertContains(
                    response,
                    "View campus placement for Main Campus",
                )

    def test_detail_displays_arrival_in_campus_timezone(self):
        self.record_existing_arrival()

        response = self.client.get(self.detail_url)

        self.assertContains(response, "09:15:29")
        self.assertContains(response, "Asia/Shanghai")
        self.assertContains(response, "UTC+0800")
        self.assertContains(response, "Correct arrival")

    # ---------------------------------------------------------
    # ARRIVAL FORM INITIALIZATION
    # ---------------------------------------------------------

    def test_arrival_form_contains_required_confirmation(self):
        response = self.client.get(self.arrival_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/campus_assignments/arrival.html",
        )

        form = response.context["form"]

        self.assertEqual(
            form.initial["expected_updated_at"],
            self.placement.updated_at.isoformat(),
        )

        self.assertEqual(
            form.initial["expected_campus_timezone"],
            self.campus.timezone,
        )

        self.assertEqual(
            form.initial["campus_arrival_date"],
            "",
        )

    def test_existing_arrival_is_initialized_in_local_time(self):
        self.record_existing_arrival()

        # The administrator's current timezone must not influence
        # the local time used by the selected campus.
        with timezone.override("America/New_York"):
            response = self.client.get(
                self.arrival_url,
            )

        form = response.context["form"]

        self.assertEqual(
            form.initial["campus_arrival_date"],
            "2025-09-02T09:15:29",
        )

        self.assertEqual(
            response.context["title"],
            "Correct campus arrival",
        )

    # ---------------------------------------------------------
    # ARRIVAL RECORDING AND CORRECTION
    # ---------------------------------------------------------

    def test_recording_arrival_preserves_placement_information(self):
        original = (
            StudentAssignCampus.objects
            .filter(pk=self.placement.pk)
            .values()
            .get()
        )

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        updated = (
            StudentAssignCampus.objects
            .filter(pk=self.placement.pk)
            .values()
            .get()
        )

        self.assertEqual(
            updated["campus_arrival_date"],
            datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

        # Only the arrival timestamp and its record version
        # may change during an actual arrival correction.
        for field, value in original.items():
            if field in {
                "campus_arrival_date",
                "updated_at",
            }:
                continue

            self.assertEqual(
                updated[field],
                value,
                f"Unexpected change to {field}",
            )

    def test_existing_arrival_can_be_corrected(self):
        self.record_existing_arrival()

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(
                campus_arrival_date="2025-09-02T10:30:45",
            ),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.campus_arrival_date,
            datetime(
                2025, 9, 2, 2, 30, 45,
                tzinfo=datetime_timezone.utc,
            ),
        )

    def test_unchanged_arrival_does_not_rewrite_version(self):
        placement = self.record_existing_arrival()

        original_version = placement.updated_at

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.updated_at,
            original_version,
        )

    # ---------------------------------------------------------
    # INVALID ARRIVAL INPUT
    # ---------------------------------------------------------

    def test_missing_arrival_is_rejected(self):
        response = self.client.post(
            self.arrival_url,
            self.arrival_data(
                campus_arrival_date="",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "campus_arrival_date",
            response.context["form"].errors,
        )

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

    def test_date_without_clock_time_is_rejected(self):
        response = self.client.post(
            self.arrival_url,
            self.arrival_data(
                campus_arrival_date="2025-09-02",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "campus_arrival_date",
            response.context["form"].errors,
        )

    def test_future_actual_arrival_is_rejected(self):
        future_local = timezone.localtime(
            timezone.now() + timedelta(days=1),
            ZoneInfo(self.campus.timezone),
        )

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(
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

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

    # ---------------------------------------------------------
    # HISTORICAL PLACEMENT CORRECTIONS
    # ---------------------------------------------------------

    def test_ended_placement_arrival_can_be_corrected(self):
        CampusAssignmentService.end_assignment(
            actor=self.admin,
            assignment=self.placement,
            end_date=date(2025, 10, 1),
        )

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ENDED,
        )

        self.assertEqual(
            self.placement.end_date,
            date(2025, 10, 1),
        )

        self.assertIsNotNone(
            self.placement.campus_arrival_date,
        )

    def test_transferred_placement_arrival_can_be_corrected(self):
        destination = CampusAssignmentService.transfer_student(
            actor=self.admin,
            student=self.student,
            new_campus=self.destination,
            academic_year=self.year,
            start_date=date(2025, 10, 1),
            expected_assignment_id=self.placement.pk,
        )

        destination_version = destination.updated_at

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.placement.refresh_from_db()
        destination.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        )

        self.assertEqual(
            self.placement.end_date,
            destination.start_date,
        )

        self.assertIsNotNone(
            self.placement.campus_arrival_date,
        )

        self.assertIsNone(
            destination.campus_arrival_date,
        )

        self.assertEqual(
            destination.updated_at,
            destination_version,
        )

    def test_inactive_campus_remains_available_for_arrival_correction(self):
        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(is_active=False)

        response = self.client.post(
            self.arrival_url,
            self.arrival_data(),
        )

        self.assertRedirects(
            response,
            self.detail_url,
        )

        self.placement.refresh_from_db()

        self.assertIsNotNone(
            self.placement.campus_arrival_date,
        )

        response = self.client.get(self.detail_url)

        self.assertContains(
            response,
            "This campus is inactive",
        )

    # ---------------------------------------------------------
    # STALE SUBMISSION PROTECTION
    # ---------------------------------------------------------

    def test_missing_confirmation_version_is_rejected(self):
        data = self.arrival_data()

        data.pop("expected_updated_at")

        response = self.client.post(
            self.arrival_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "expected_updated_at",
            response.context["form"].errors,
        )

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

    def test_missing_timezone_confirmation_is_rejected(self):
        data = self.arrival_data()

        data.pop("expected_campus_timezone")

        response = self.client.post(
            self.arrival_url,
            data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "expected_campus_timezone",
            response.context["form"].errors,
        )

    def test_stale_arrival_correction_cannot_overwrite_newer_arrival(self):
        stale_data = self.arrival_data(
            campus_arrival_date="2025-09-02T10:30:00",
        )

        newer = self.record_existing_arrival()

        response = self.client.post(
            self.arrival_url,
            stale_data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["form"].non_field_errors(),
        )

        self.assertContains(
            response,
            "This campus placement has changed",
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.campus_arrival_date,
            newer.campus_arrival_date,
        )

        self.assertEqual(
            self.placement.updated_at,
            newer.updated_at,
        )

    def test_arrival_form_becomes_stale_after_placement_ends(self):
        stale_data = self.arrival_data()

        CampusAssignmentService.end_assignment(
            actor=self.admin,
            assignment=self.placement,
            end_date=date(2025, 10, 1),
        )

        response = self.client.post(
            self.arrival_url,
            stale_data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["form"].non_field_errors(),
        )

        self.placement.refresh_from_db()

        self.assertEqual(
            self.placement.status,
            StudentAssignCampus.AssignmentStatus.ENDED,
        )

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

    def test_changed_campus_timezone_invalidates_arrival_form(self):
        stale_data = self.arrival_data()

        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(timezone="Asia/Tokyo")

        response = self.client.post(
            self.arrival_url,
            stale_data,
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["form"].non_field_errors(),
        )

        self.assertContains(
            response,
            "The campus timezone has changed",
        )

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

    def test_service_revalidates_timezone_under_lock(self):
        original_version = self.placement.updated_at
        original_timezone = self.campus.timezone

        # Simulate a configuration change after form validation
        # but before the domain service acquires its locks.
        Campus.objects.filter(
            pk=self.campus.pk,
        ).update(timezone="Asia/Tokyo")

        with self.assertRaises(ConflictError):
            CampusAssignmentService.record_arrival(
                actor=self.admin,
                assignment=self.placement,
                campus_arrival_date=datetime(
                    2025, 9, 2, 1, 15, 29,
                    tzinfo=datetime_timezone.utc,
                ),
                expected_updated_at=original_version,
                expected_campus_timezone=original_timezone,
            )

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

        self.assertEqual(
            self.placement.updated_at,
            original_version,
        )

    # ---------------------------------------------------------
    # REQUEST SECURITY
    # ---------------------------------------------------------

    def test_students_and_staff_cannot_record_arrival(self):
        for actor in (
            self.student.user,
            self.other_student.user,
            self.staff,
        ):
            with self.subTest(actor=actor.pk):
                self.client.force_login(actor)

                self.assertEqual(
                    self.client.get(
                        self.arrival_url,
                    ).status_code,
                    403,
                )

                self.assertEqual(
                    self.client.post(
                        self.arrival_url,
                        self.arrival_data(),
                    ).status_code,
                    403,
                )

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )

    def test_arrival_correction_requires_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)

        client.force_login(self.admin)

        response = client.post(
            self.arrival_url,
            self.arrival_data(),
        )

        self.assertEqual(response.status_code, 403)

        self.placement.refresh_from_db()

        self.assertIsNone(
            self.placement.campus_arrival_date,
        )