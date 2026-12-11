"""
Integration tests for campus placement directory management.

Verify search, filtering, ownership boundaries, historical reference
visibility, pagination and workspace navigation.
"""

from datetime import date, datetime, timedelta
from datetime import timezone as datetime_timezone

from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from apps.accounts.models import User
from apps.accommodations.models import Campus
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


class CampusPlacementDirectoryTests(TestCase):
    """Exercise the directory using real institutional records."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="campus-directory@example.com",
            password="CampusDirectoryPassword123!",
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

        cls.empty_student = cls.create_student(
            student_id="0000000003",
            first_name="Sarah",
            last_name="Williams",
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

        cls.old_campus = cls.create_campus(
            code="OLD",
            name="Old Campus",
            is_active=False,
        )

        cls.other_campus = cls.create_campus(
            code="NORTH",
            name="North Campus",
        )

        cls.current_year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_active=True,
            is_current=True,
        )

        cls.previous_year = AcademicYear.objects.create(
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_active=False,
            is_current=False,
        )

        cls.current_placement = CampusAssignmentService.assign_student(
            actor=cls.admin,
            student=cls.student,
            campus=cls.campus,
            academic_year=cls.current_year,
            start_date=date(2026, 10, 1),
            campus_arrival_date=datetime(
                2025, 9, 2, 1, 15, 29,
                tzinfo=datetime_timezone.utc,
            ),
        )

        cls.other_placement = CampusAssignmentService.assign_student(
            actor=cls.admin,
            student=cls.other_student,
            campus=cls.other_campus,
            academic_year=cls.current_year,
            start_date=date(2026, 9, 1),
        )

        # Seed valid historical fixtures directly. Directory tests
        # should not depend on recreating old lifecycle operations
        # against references that are already inactive.
        cls.transferred_placement = StudentAssignCampus.objects.create(
            student=cls.student,
            campus=cls.old_campus,
            academic_year=cls.current_year,
            start_date=date(2026, 9, 1),
            end_date=date(2026, 10, 1),
            status=StudentAssignCampus.AssignmentStatus.TRANSFERRED,
        )

        cls.ended_placement = StudentAssignCampus.objects.create(
            student=cls.student,
            campus=cls.old_campus,
            academic_year=cls.previous_year,
            start_date=date(2025, 9, 1),
            end_date=date(2026, 6, 30),
            status=StudentAssignCampus.AssignmentStatus.ENDED,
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

        self.list_url = reverse(
            "profiles:campus-assignment-list",
        )

        self.create_url = reverse(
            "profiles:campus-assignment-create",
        )

        self.detail_url = reverse(
            "profiles:campus-assignment-detail",
            args=[self.current_placement.pk],
        )

    def get_records(self, **filters):
        """Retrieve the directory and its authorized page records."""
        response = self.client.get(
            self.list_url,
            filters,
        )

        self.assertEqual(response.status_code, 200)

        return response, list(
            response.context["campus_assignments"],
        )

    # ---------------------------------------------------------
    # DIRECTORY PRESENTATION AND RECORD SCOPE
    # ---------------------------------------------------------

    def test_admin_directory_contains_all_placement_records(self):
        response, records = self.get_records()

        self.assertTemplateUsed(
            response,
            "profiles/campus_assignments/list.html",
        )

        self.assertCountEqual(
            records,
            [
                self.current_placement,
                self.other_placement,
                self.transferred_placement,
                self.ended_placement,
            ],
        )

        self.assertEqual(
            response.context["title"],
            "Campus placements",
        )

        self.assertContains(
            response,
            f'href="{self.create_url}"',
        )

    def test_student_directory_contains_only_own_records(self):
        self.client.force_login(self.student.user)

        response, records = self.get_records()

        self.assertCountEqual(
            records,
            [
                self.current_placement,
                self.transferred_placement,
                self.ended_placement,
            ],
        )

        self.assertEqual(
            response.context["title"],
            "My campus placements",
        )

        self.assertNotContains(
            response,
            self.other_student.full_name,
        )

        self.assertNotContains(
            response,
            f'href="{self.create_url}"',
        )

    def test_staff_cannot_access_directory(self):
        self.client.force_login(self.staff)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403)

    def test_anonymous_directory_access_requires_login(self):
        self.client.logout()

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 302)

        self.assertIn(
            "next=",
            response.url,
        )

    def test_student_without_placements_receives_empty_state(self):
        self.client.force_login(self.empty_student.user)

        response, records = self.get_records()

        self.assertEqual(records, [])

        self.assertContains(
            response,
            "No campus placement records",
        )

    # ---------------------------------------------------------
    # SEARCH
    # ---------------------------------------------------------

    def test_search_by_student_identifier(self):
        _, records = self.get_records(
            q=self.other_student.student_id,
        )

        self.assertEqual(
            records,
            [self.other_placement],
        )

    def test_search_by_full_student_name(self):
        _, records = self.get_records(
            q="amara mensah",
        )

        self.assertCountEqual(
            records,
            [
                self.current_placement,
                self.transferred_placement,
                self.ended_placement,
            ],
        )

    def test_search_by_campus_name_or_code(self):
        for term in ("North Campus", "NORTH"):
            with self.subTest(term=term):
                _, records = self.get_records(q=term)

                self.assertEqual(
                    records,
                    [self.other_placement],
                )

    def test_search_matches_combined_student_and_campus_words(self):
        _, records = self.get_records(
            q="Amara MAIN",
        )

        self.assertEqual(
            records,
            [self.current_placement],
        )

    def test_search_cannot_expose_another_students_records(self):
        self.client.force_login(self.student.user)

        _, records = self.get_records(
            q=self.other_student.student_id,
        )

        self.assertEqual(records, [])

    def test_unmatched_search_displays_filtered_empty_state(self):
        response, records = self.get_records(
            q="Nonexistent campus",
        )

        self.assertEqual(records, [])

        self.assertContains(
            response,
            "No matching campus placements",
        )

        self.assertContains(response, "Reset filters")

    # ---------------------------------------------------------
    # FILTER VALIDATION
    # ---------------------------------------------------------

    def test_filter_by_academic_year(self):
        _, records = self.get_records(
            academic_year=self.previous_year.pk,
        )

        self.assertEqual(
            records,
            [self.ended_placement],
        )

    def test_filter_by_inactive_campus(self):
        _, records = self.get_records(
            campus=self.old_campus.pk,
        )

        self.assertCountEqual(
            records,
            [
                self.transferred_placement,
                self.ended_placement,
            ],
        )

    def test_filter_by_each_placement_status(self):
        cases = (
            (
                "ACTIVE",
                [
                    self.current_placement,
                    self.other_placement,
                ],
            ),
            (
                "ENDED",
                [self.ended_placement],
            ),
            (
                "TRANSFERRED",
                [self.transferred_placement],
            ),
        )

        for status, expected in cases:
            with self.subTest(status=status):
                _, records = self.get_records(
                    status=status,
                )

                self.assertCountEqual(
                    records,
                    expected,
                )

    def test_combined_filters_narrow_results(self):
        _, records = self.get_records(
            q="Amara",
            academic_year=self.current_year.pk,
            campus=self.old_campus.pk,
            status="TRANSFERRED",
        )

        self.assertEqual(
            records,
            [self.transferred_placement],
        )

    def test_invalid_filters_do_not_return_unfiltered_records(self):
        cases = (
            ("campus", 999999999),
            ("academic_year", 999999999),
            ("status", "DELETED"),
            ("q", "x" * 201),
        )

        for field, value in cases:
            with self.subTest(field=field):
                response, records = self.get_records(
                    **{field: value},
                )

                self.assertEqual(records, [])

                self.assertIn(
                    field,
                    response.context["filter_form"].errors,
                )

                self.assertContains(
                    response,
                    "Invalid filter values",
                )

    def test_admin_filters_include_inactive_references(self):
        response, _ = self.get_records()

        form = response.context["filter_form"]

        self.assertIn(
            self.previous_year,
            form.fields["academic_year"].queryset,
        )

        self.assertIn(
            self.old_campus,
            form.fields["campus"].queryset,
        )

    def test_student_filter_choices_are_ownership_scoped(self):
        self.client.force_login(self.student.user)

        response, _ = self.get_records()

        form = response.context["filter_form"]

        self.assertCountEqual(
            list(form.fields["campus"].queryset),
            [self.campus, self.old_campus],
        )

        self.assertCountEqual(
            list(form.fields["academic_year"].queryset),
            [self.current_year, self.previous_year],
        )

        self.assertNotIn(
            self.other_campus,
            form.fields["campus"].queryset,
        )

    def test_student_cannot_filter_using_another_students_campus(self):
        self.client.force_login(self.student.user)

        response, records = self.get_records(
            campus=self.other_campus.pk,
        )

        self.assertEqual(records, [])

        self.assertIn(
            "campus",
            response.context["filter_form"].errors,
        )

    # ---------------------------------------------------------
    # HISTORICAL PRESENTATION
    # ---------------------------------------------------------

    def test_historical_references_are_visibly_identified(self):
        response, _ = self.get_records()

        self.assertContains(response, "Campus inactive")

        self.assertContains(
            response,
            "Inactive academic year",
        )

        self.assertContains(response, "Transferred")
        self.assertContains(response, "Ended")

    def test_arrival_is_displayed_in_campus_local_time(self):
        response, _ = self.get_records()

        self.assertContains(response, "09:15:29")
        self.assertContains(response, "UTC+0800")

    def test_directory_uses_deterministic_record_ordering(self):
        _, records = self.get_records()

        expected = sorted(
            records,
            key=lambda item: (
                item.academic_year.start_date,
                item.start_date,
                item.pk,
            ),
            reverse=True,
        )

        self.assertEqual(records, expected)

    # ---------------------------------------------------------
    # PAGINATION
    # ---------------------------------------------------------

    def test_pagination_preserves_filters_and_record_order(self):
        # Additional closed records avoid violating the one-active
        # placement per student and academic year constraint.
        StudentAssignCampus.objects.bulk_create([
            StudentAssignCampus(
                student=self.student,
                campus=self.old_campus,
                academic_year=self.previous_year,
                start_date=date(2025, 10, 1) + timedelta(days=index),
                end_date=date(2025, 10, 2) + timedelta(days=index),
                status=StudentAssignCampus.AssignmentStatus.ENDED,
            )
            for index in range(26)
        ])

        response, first_page = self.get_records(
            q="Amara",
            status="ENDED",
        )

        self.assertEqual(len(first_page), 25)

        self.assertEqual(
            response.context["paginator"].count,
            27,
        )

        self.assertTrue(
            response.context["page_obj"].has_next(),
        )

        self.assertContains(response, "q=Amara")
        self.assertContains(response, "status=ENDED")

        _, second_page = self.get_records(
            q="Amara",
            status="ENDED",
            page=2,
        )

        self.assertEqual(len(second_page), 2)

        self.assertFalse(
            {record.pk for record in first_page}
            & {record.pk for record in second_page},
        )

    # ---------------------------------------------------------
    # WORKSPACE AND RESOURCE NAVIGATION
    # ---------------------------------------------------------

    def test_admin_receives_campus_placement_navigation(self):
        response, _ = self.get_records()

        self.assertContains(
            response,
            f'href="{self.list_url}"',
        )

        self.assertNotContains(
            response,
            "My campus placements",
        )

    def test_student_receives_personal_campus_navigation(self):
        self.client.force_login(self.student.user)

        response = self.client.get(
            reverse(
                "profiles:student-detail",
                args=[self.student.pk],
            ),
        )

        self.assertContains(
            response,
            f'href="{self.list_url}"',
        )

        self.assertContains(
            response,
            "My campus placements",
        )

    def test_global_creation_cancel_returns_to_directory(self):
        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["cancel_url"],
            self.list_url,
        )

        self.assertEqual(
            response.context["cancel_label"],
            "Campus placements",
        )

    def test_detail_links_back_to_role_appropriate_directory(self):
        for actor, label in (
            (self.admin, "Campus placements"),
            (self.student.user, "My campus placements"),
        ):
            with self.subTest(actor=actor.pk):
                self.client.force_login(actor)

                response = self.client.get(
                    self.detail_url,
                )

                self.assertEqual(response.status_code, 200)

                self.assertEqual(
                    response.context["campus_directory_url"],
                    self.list_url,
                )

                self.assertEqual(
                    response.context["campus_directory_label"],
                    label,
                )

    # ---------------------------------------------------------
    # HISTORICAL RECORD RETENTION
    # ---------------------------------------------------------

    def test_placement_has_no_workspace_deletion_route(self):
        with self.assertRaises(NoReverseMatch):
            reverse(
                "profiles:campus-assignment-delete",
                args=[self.ended_placement.pk],
            )

    def test_detail_does_not_accept_post_mutations(self):
        response = self.client.post(
            self.detail_url,
            {"action": "delete"},
        )

        self.assertEqual(response.status_code, 405)

        self.assertTrue(
            StudentAssignCampus.objects.filter(
                pk=self.current_placement.pk,
            ).exists(),
        )

    def test_historical_placement_protects_referenced_campus(self):
        with self.assertRaises(ProtectedError):
            self.old_campus.delete()

        self.assertTrue(
            StudentAssignCampus.objects.filter(
                pk=self.ended_placement.pk,
            ).exists(),
        )

    def test_historical_placement_protects_referenced_academic_year(self):
        with self.assertRaises(ProtectedError):
            self.previous_year.delete()

        self.assertTrue(
            StudentAssignCampus.objects.filter(
                pk=self.ended_placement.pk,
            ).exists(),
        )