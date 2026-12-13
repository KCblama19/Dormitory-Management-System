"""
Integration tests for administrative campus placement creation.

Verify authorization, student-scoped creation, academic reference
validation and campus-local arrival timestamp interpretation.
"""

from datetime import date, datetime, timedelta
from datetime import timezone as datetime_timezone
from zoneinfo import ZoneInfo

from django import forms
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.core.models.gender_model import Gender

from apps.profiles.student.forms.campus_assignment_forms import (
    CampusLocalArrivalField,
    localize_campus_arrival,
)

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.campus_assignment import StudentAssignCampus
from apps.profiles.student.models.student_models import Student

from apps.profiles.student.services.campus_assignment_service import (
    CampusAssignmentService,
)

from apps.university.models import University


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class CampusLocalArrivalTests(SimpleTestCase):
    """Verify local datetime interpretation without database fixtures."""

    def test_local_arrival_requires_date_and_time(self):
        field = CampusLocalArrivalField()

        with self.assertRaises(forms.ValidationError):
            field.clean("2025-09-02")

    def test_local_arrival_rejects_explicit_timezone_offsets(self):
        field = CampusLocalArrivalField()

        with self.assertRaises(forms.ValidationError):
            field.clean("2025-09-02T09:15:29+08:00")

    def test_campus_local_time_is_independent_of_project_timezone(self):
        campus = Campus(timezone="Asia/Shanghai")

        local_value = datetime(2025, 9, 2, 9, 15, 29)

        with timezone.override("America/New_York"):
            timestamp = localize_campus_arrival(
                local_value,
                campus,
            )

        self.assertEqual(
            timestamp.astimezone(datetime_timezone.utc),
            datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

    def test_invalid_campus_timezone_is_rejected(self):
        campus = Campus(timezone="Invalid/Timezone")

        with self.assertRaises(forms.ValidationError):
            localize_campus_arrival(
                datetime(2025, 9, 2, 9, 15, 29),
                campus,
            )

    def test_nonexistent_daylight_saving_time_is_rejected(self):
        campus = Campus(timezone="America/New_York")

        # 02:30 does not exist when clocks advance from 02:00
        # to 03:00 at the beginning of daylight-saving time.
        with self.assertRaises(forms.ValidationError):
            localize_campus_arrival(
                datetime(2025, 3, 9, 2, 30),
                campus,
            )

    def test_ambiguous_daylight_saving_time_is_rejected(self):
        campus = Campus(timezone="America/New_York")

        # 01:30 occurs twice when daylight-saving time ends.
        # Reject the ambiguous input rather than guessing.
        with self.assertRaises(forms.ValidationError):
            localize_campus_arrival(
                datetime(2025, 11, 2, 1, 30),
                campus,
            )


@override_settings(USE_TZ=True, TIME_ZONE="UTC")
class CampusPlacementCreationTests(TestCase):
    """Exercise the complete administrative creation workflow."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-creation@example.com",
            password="CampusCreationPassword123!",
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = cls.create_student(
            student_id="0000000001",
            first_name="Amara",
            last_name="Mensah",
        )

        cls.other_student = cls.create_student(
            student_id="0000000002",
            first_name="Daniel",
            last_name="Johnson",
        )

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
        )

        cls.other_campus = cls.create_campus(
            code="SECOND",
            name="Second Campus",
        )

        cls.inactive_campus = cls.create_campus(
            code="INACTIVE",
            name="Inactive Campus",
            is_active=False,
        )

        cls.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.later_year = AcademicYear.objects.create(
            name="2027/2028",
            start_date=date(2027, 9, 1),
            end_date=date(2028, 8, 31),
            is_active=True,
            is_current=False,
        )

        cls.inactive_year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=False,
            is_current=False,
        )

    @classmethod
    def create_student(
        cls,
        *,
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

    @classmethod
    def create_campus(cls, *, code, name, is_active=True):
        return Campus.objects.create(
            university=cls.university,
            code=code,
            name=name,
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
            is_active=is_active,
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.profile_url = reverse(
            "profiles:student-detail",
            args=[self.student.pk],
        )

        self.create_url = reverse(
            "profiles:student-campus-assignment-create",
            args=[self.student.pk],
        )

        self.global_create_url = reverse(
            "profiles:campus-assignment-create",
        )

    def placement_data(self, **overrides):
        """Return a valid placement creation request."""
        data = {
            "student": self.student.pk,
            "campus": self.campus.pk,
            "academic_year": self.year.pk,
            "start_date": "2026-09-01",
            "campus_arrival_date": "",
            "reason": "Initial academic placement",
        }

        data.update(overrides)

        return data

    def create_existing_placement(self):
        return CampusAssignmentService.assign_student(
            actor=self.admin,
            student=self.student,
            campus=self.campus,
            academic_year=self.year,
            start_date=self.year.start_date,
        )

    def assert_no_placements(self):
        self.assertFalse(
            StudentAssignCampus.objects.exists(),
        )

    # ---------------------------------------------------------
    # FORM PRESENTATION
    # ---------------------------------------------------------

    def test_admin_can_open_profile_scoped_creation(self):
        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/campus_assignments/create.html",
        )

        self.assertEqual(
            response.context["selected_student"],
            self.student,
        )

        form = response.context["form"]

        self.assertTrue(form.fields["student"].disabled)

        self.assertEqual(
            form.initial["student"],
            self.student.pk,
        )

        self.assertIsNone(form["academic_year"].value())
        self.assertFalse(form.fields["academic_year"].required)

    def test_global_creation_allows_student_selection(self):
        response = self.client.get(
            self.global_create_url,
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertFalse(
            form.fields["student"].disabled,
        )

        self.assertIsNone(
            response.context["selected_student"],
        )

        self.assertIn(
            self.other_student,
            form.fields["student"].queryset,
        )

    def test_only_active_academic_years_and_campuses_are_available(self):
        response = self.client.get(self.create_url)

        form = response.context["form"]

        self.assertCountEqual(
            list(form.fields["academic_year"].queryset),
            [self.year, self.later_year],
        )

        self.assertCountEqual(
            list(form.fields["campus"].queryset),
            [self.campus, self.other_campus],
        )

    def test_campus_selector_displays_campus_timezone(self):
        response = self.client.get(self.create_url)

        self.assertContains(
            response,
            "Main Campus (MAIN)",
        )

        self.assertContains(
            response,
            "Asia/Shanghai",
        )

    def test_creation_form_does_not_expose_lifecycle_fields(self):
        response = self.client.get(self.create_url)

        form = response.context["form"]

        self.assertNotIn("status", form.fields)
        self.assertNotIn("end_date", form.fields)

    # ---------------------------------------------------------
    # SUCCESSFUL CREATION
    # ---------------------------------------------------------

    def test_scoped_creation_creates_active_placement(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(),
        )

        self.assertRedirects(
            response,
            f"{self.profile_url}#campus-information",
        )

        placement = StudentAssignCampus.objects.get()

        self.assertEqual(placement.student, self.student)
        self.assertEqual(placement.campus, self.campus)
        self.assertEqual(placement.academic_year, self.year)

        self.assertEqual(
            placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertIsNone(placement.end_date)
        self.assertIsNone(placement.campus_arrival_date)

    def test_global_creation_uses_selected_student(self):
        response = self.client.post(
            self.global_create_url,
            self.placement_data(
                student=self.other_student.pk,
            ),
        )

        expected_url = reverse(
            "profiles:student-detail",
            args=[self.other_student.pk],
        )

        self.assertRedirects(
            response,
            f"{expected_url}#campus-information",
        )

        placement = StudentAssignCampus.objects.get()

        self.assertEqual(
            placement.student,
            self.other_student,
        )

    def test_scoped_creation_ignores_tampered_student_identifier(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(
                student=self.other_student.pk,
            ),
        )

        self.assertRedirects(
            response,
            f"{self.profile_url}#campus-information",
        )

        self.assertEqual(
            StudentAssignCampus.objects.get().student,
            self.student,
        )

    def test_scoped_creation_does_not_require_submitted_student_field(self):
        data = self.placement_data()

        data.pop("student")

        response = self.client.post(
            self.create_url,
            data,
        )

        self.assertRedirects(
            response,
            f"{self.profile_url}#campus-information",
        )

        self.assertEqual(
            StudentAssignCampus.objects.get().student,
            self.student,
        )

    def test_submitted_lifecycle_fields_cannot_override_initial_status(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(
                status="ENDED",
                end_date="2026-10-01",
            ),
        )

        self.assertRedirects(
            response,
            f"{self.profile_url}#campus-information",
        )

        placement = StudentAssignCampus.objects.get()

        self.assertEqual(
            placement.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertIsNone(placement.end_date)

    # ---------------------------------------------------------
    # ACADEMIC REFERENCE AND PLACEMENT VALIDATION
    # ---------------------------------------------------------

    def test_creation_rejects_inactive_campus(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(
                campus=self.inactive_campus.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "campus",
            response.context["form"].errors,
        )

        self.assert_no_placements()

    def test_creation_rejects_inactive_academic_year(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(
                academic_year=self.inactive_year.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "academic_year",
            response.context["form"].errors,
        )

        self.assert_no_placements()

    def test_duplicate_active_placement_is_rejected(self):
        original = self.create_existing_placement()

        response = self.client.post(
            self.create_url,
            self.placement_data(
                campus=self.other_campus.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context["form"].non_field_errors(),
        )

        self.assertEqual(
            StudentAssignCampus.objects.get(),
            original,
        )

    def test_later_academic_year_does_not_allow_overlapping_placement(self):
        """
        A new academic year must not permit a second campus placement
        while the student's existing placement remains open.
        """
        original = self.create_existing_placement()

        response = self.client.post(
            self.create_url,
            self.placement_data(
                campus=self.other_campus.pk,
                academic_year=self.later_year.pk,
                start_date="2027-09-01",
            ),
        )

        # The new academic year does not invalidate the existing
        # placement or authorize another overlapping placement.
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.context["form"].non_field_errors(),
        )

        self.assertEqual(
            self.student.campus_assignments.count(),
            1,
        )

        original.refresh_from_db()

        self.assertIsNone(original.end_date)
        self.assertEqual(
            original.status,
            StudentAssignCampus.AssignmentStatus.ACTIVE,
        )

        self.assertEqual(
            self.student.campus_assignments
            .covering_date(self.later_year.start_date)
            .get(),
            original,
        )

    def test_missing_start_date_is_rejected(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(start_date=""),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "start_date",
            response.context["form"].errors,
        )

        self.assert_no_placements()

    # ---------------------------------------------------------
    # ACTUAL ARRIVAL VALIDATION
    # ---------------------------------------------------------

    def test_arrival_is_saved_using_selected_campus_timezone(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(
                campus_arrival_date="2026-09-02T09:15:29",
            ),
        )

        self.assertRedirects(
            response,
            f"{self.profile_url}#campus-information",
        )

        placement = StudentAssignCampus.objects.get()

        self.assertEqual(
            placement.campus_arrival_date,
            datetime(
                2026, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

    def test_future_actual_arrival_is_rejected(self):
        future_local = timezone.localtime(
            timezone.now() + timedelta(days=1),
            ZoneInfo(self.campus.timezone),
        )

        response = self.client.post(
            self.create_url,
            self.placement_data(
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

        self.assert_no_placements()

    def test_date_only_actual_arrival_is_rejected(self):
        response = self.client.post(
            self.create_url,
            self.placement_data(
                campus_arrival_date="2026-09-02",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "campus_arrival_date",
            response.context["form"].errors,
        )

        self.assert_no_placements()

    # ---------------------------------------------------------
    # AUTHORIZATION AND REQUEST SECURITY
    # ---------------------------------------------------------

    def test_student_cannot_create_campus_placement(self):
        self.client.force_login(self.student.user)

        for url in (
            self.create_url,
            self.global_create_url,
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.get(url).status_code,
                    403,
                )

                self.assertEqual(
                    self.client.post(
                        url,
                        self.placement_data(),
                    ).status_code,
                    403,
                )

        self.assert_no_placements()

    def test_staff_cannot_create_campus_placement(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            self.create_url,
            self.placement_data(),
        )

        self.assertEqual(response.status_code, 403)

        self.assert_no_placements()

    def test_unknown_student_returns_not_found(self):
        url = reverse(
            "profiles:student-campus-assignment-create",
            args=[999999999],
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_creation_requires_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)

        client.force_login(self.admin)

        response = client.post(
            self.create_url,
            self.placement_data(),
        )

        self.assertEqual(response.status_code, 403)

        self.assert_no_placements()

    # ---------------------------------------------------------
    # STUDENT PROFILE INTEGRATION
    # ---------------------------------------------------------

    def test_admin_profile_contains_assign_campus_action(self):
        response = self.client.get(self.profile_url)

        self.assertContains(
            response,
            f'href="{self.create_url}"',
        )

        self.assertContains(response, "Assign campus")

    def test_student_profile_hides_assign_campus_action(self):
        self.client.force_login(self.student.user)

        response = self.client.get(self.profile_url)

        self.assertNotContains(
            response,
            self.create_url,
        )

    def test_scoped_creation_cancel_returns_to_student_profile(self):
        response = self.client.get(self.create_url)

        self.assertEqual(
            response.context["cancel_url"],
            f"{self.profile_url}#campus-information",
        )

    def test_creation_does_not_change_admission_or_housing_eligibility(self):
        original_admission = self.student.admission_status
        original_eligibility = self.student.eligibility_status

        response = self.client.post(
            self.create_url,
            self.placement_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.admission_status,
            original_admission,
        )

        self.assertEqual(
            self.student.eligibility_status,
            original_eligibility,
        )

        self.assertFalse(
            self.student.enrollments.exists(),
        )

    def test_creation_updates_current_campus_readiness(self):
        """
        Campus placement updates institutional readiness without
        creating an enrollment or implicitly authorizing a building.
        """
        response = self.client.post(
            self.create_url,
            self.placement_data(),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)

        checks = {
            check["key"]: check["passed"]
            for check in response.context[
                "profile_readiness"
            ]["checks"]
        }

        # The student now has an effective campus placement.
        self.assertTrue(checks["campus"])

        # Campus placement alone does not authorize a building.
        self.assertFalse(checks["building"])

        # Academic enrollment is independent of accommodation readiness.
        self.assertNotIn("enrollment", checks)
        self.assertFalse(self.student.enrollments.exists())

        self.assertEqual(
            response.context["current_campus_assignment"],
            StudentAssignCampus.objects.get(),
        )
