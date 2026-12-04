"""Verify enrollment directory search, authorization and navigation."""

from datetime import date

from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from apps.accounts.models import User
from apps.core.models.gender_model import Gender

from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.enrollment_service import EnrollmentService


class EnrollmentDirectoryTests(TestCase):
    """Exercise the directory using real academic records and accounts."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="enrollment-directory@example.com",
            password="EnrollmentTestPassword123!",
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

        cls.program = ProgramService.create(
            actor=cls.admin,
            code="EXCHANGE-EN",
            name="International Exchange",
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

        cls.current_enrollment = EnrollmentService.create_enrollment(
            actor=cls.admin,
            student=cls.student,
            program=cls.program,
            academic_year=cls.current_year,
            start_date=date(2026, 9, 1),
            year_of_study=1,
        )

        cls.other_enrollment = EnrollmentService.create_enrollment(
            actor=cls.admin,
            student=cls.other_student,
            program=cls.program,
            academic_year=cls.current_year,
            start_date=date(2026, 9, 1),
            year_of_study=1,
            is_primary=False,
        )

        cls.historical_enrollment = EnrollmentService.create_enrollment(
            actor=cls.admin,
            student=cls.student,
            program=cls.language_program,
            academic_year=cls.previous_year,
            start_date=date(2025, 9, 1),
            end_date=date(2026, 6, 30),
            enrollment_status=(
                StudentEnrollment.EnrollmentStatus.COMPLETED
            ),
            is_primary=False,
        )

        # Historical records must remain searchable even after
        # the associated program becomes unavailable.
        ProgramService.set_active(
            actor=cls.admin,
            program=cls.language_program,
            is_active=False,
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
            gender=cls.gender,
            nationality="LR",
        )

    def setUp(self):
        self.client.force_login(self.admin)

        self.list_url = reverse(
            "profiles:enrollment-list",
        )

        self.create_url = reverse(
            "profiles:enrollment-create",
        )

    def get_records(self, **filters):
        """Return the response and its paginated enrollment records."""
        response = self.client.get(
            self.list_url,
            filters,
        )

        self.assertEqual(response.status_code, 200)

        return response, list(response.context["enrollments"])

    # ---------------------------------------------------------
    # AUTHORIZATION AND PRESENTATION
    # ---------------------------------------------------------

    def test_admin_can_view_all_enrollment_records(self):
        response, records = self.get_records()

        self.assertTemplateUsed(
            response,
            "profiles/enrollments/list.html",
        )

        self.assertCountEqual(
            records,
            [
                self.current_enrollment,
                self.other_enrollment,
                self.historical_enrollment,
            ],
        )

        self.assertEqual(
            response.context["paginator"].count,
            3,
        )

        self.assertContains(response, self.create_url)

    def test_student_can_only_view_own_enrollments(self):
        self.client.force_login(self.student.user)

        response, records = self.get_records()

        self.assertCountEqual(
            records,
            [
                self.current_enrollment,
                self.historical_enrollment,
            ],
        )

        self.assertEqual(
            response.context["title"],
            "My enrollments",
        )

        self.assertNotContains(
            response,
            self.other_student.full_name,
        )

        self.assertNotContains(
            response,
            self.create_url,
        )

    def test_student_search_cannot_expose_another_student(self):
        self.client.force_login(self.student.user)

        response, records = self.get_records(
            q=self.other_student.student_id,
        )

        self.assertEqual(records, [])

        self.assertContains(
            response,
            "No matching enrollments",
        )

    def test_staff_cannot_access_enrollment_directory(self):
        self.client.force_login(self.staff)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403)

    def test_anonymous_directory_access_redirects_to_login(self):
        self.client.logout()

        response = self.client.get(self.list_url)

        self.assertRedirects(
            response,
            (
                f"{reverse('accounts:login')}"
                f"?next={self.list_url}"
            ),
            fetch_redirect_response=False,
        )

    def test_student_does_not_receive_correction_actions(self):
        self.client.force_login(self.student.user)

        response, _ = self.get_records()

        detail_url = reverse(
            "profiles:enrollment-detail",
            args=[self.current_enrollment.pk],
        )

        update_url = reverse(
            "profiles:enrollment-update",
            args=[self.current_enrollment.pk],
        )

        self.assertContains(response, detail_url)
        self.assertNotContains(response, update_url)

    # ---------------------------------------------------------
    # SEARCH AND FILTERING
    # ---------------------------------------------------------

    def test_search_supports_full_student_names(self):
        _, records = self.get_records(
            q="Amara Mensah",
        )

        self.assertCountEqual(
            records,
            [
                self.current_enrollment,
                self.historical_enrollment,
            ],
        )

    def test_search_preserves_leading_zeroes_in_student_identifier(self):
        _, records = self.get_records(
            q=self.other_student.student_id,
        )

        self.assertEqual(
            records,
            [self.other_enrollment],
        )

    def test_search_supports_program_names(self):
        _, records = self.get_records(
            q="International Exchange",
        )

        self.assertCountEqual(
            records,
            [
                self.current_enrollment,
                self.other_enrollment,
            ],
        )

    def test_search_supports_program_codes(self):
        _, records = self.get_records(
            q="LANG-ZH",
        )

        self.assertEqual(
            records,
            [self.historical_enrollment],
        )

    def test_search_combines_student_and_program_words(self):
        _, records = self.get_records(
            q="Amara Exchange",
        )

        self.assertEqual(
            records,
            [self.current_enrollment],
        )

    def test_directory_filters_by_academic_year(self):
        _, records = self.get_records(
            academic_year=self.current_year.pk,
        )

        self.assertCountEqual(
            records,
            [
                self.current_enrollment,
                self.other_enrollment,
            ],
        )

    def test_directory_filters_by_program(self):
        _, records = self.get_records(
            program=self.language_program.pk,
        )

        self.assertEqual(
            records,
            [self.historical_enrollment],
        )

    def test_directory_filters_by_enrollment_status(self):
        _, records = self.get_records(
            enrollment_status="COMPLETED",
        )

        self.assertEqual(
            records,
            [self.historical_enrollment],
        )

    def test_directory_filters_by_primary_designation(self):
        _, primary_records = self.get_records(
            primary="primary",
        )

        self.assertEqual(
            primary_records,
            [self.current_enrollment],
        )

        _, non_primary_records = self.get_records(
            primary="non-primary",
        )

        self.assertCountEqual(
            non_primary_records,
            [
                self.other_enrollment,
                self.historical_enrollment,
            ],
        )

    def test_combined_filters_are_applied_together(self):
        _, records = self.get_records(
            academic_year=self.current_year.pk,
            program=self.program.pk,
            enrollment_status="ACTIVE",
            primary="non-primary",
            q="Daniel",
        )

        self.assertEqual(
            records,
            [self.other_enrollment],
        )

    def test_invalid_filter_does_not_return_unfiltered_records(self):
        response, records = self.get_records(
            enrollment_status="INVALID",
        )

        self.assertEqual(records, [])

        self.assertIn(
            "enrollment_status",
            response.context["filter_form"].errors,
        )

        self.assertContains(
            response,
            "Invalid filter values",
        )

    # ---------------------------------------------------------
    # HISTORICAL RECORDS AND FILTER CHOICES
    # ---------------------------------------------------------

    def test_inactive_academic_references_remain_searchable(self):
        response, records = self.get_records(
            academic_year=self.previous_year.pk,
            program=self.language_program.pk,
        )

        self.assertEqual(
            records,
            [self.historical_enrollment],
        )

        self.assertContains(response, "Inactive program")
        self.assertContains(response, "Inactive academic year")

    def test_student_filter_choices_are_limited_to_own_records(self):
        self.client.force_login(self.other_student.user)

        response, _ = self.get_records()

        form = response.context["filter_form"]

        self.assertEqual(
            list(form.fields["program"].queryset),
            [self.program],
        )

        self.assertEqual(
            list(form.fields["academic_year"].queryset),
            [self.current_year],
        )

    def test_student_cannot_filter_using_unrelated_program(self):
        self.client.force_login(self.other_student.user)

        response, records = self.get_records(
            program=self.language_program.pk,
        )

        self.assertEqual(records, [])

        self.assertIn(
            "program",
            response.context["filter_form"].errors,
        )

    # ---------------------------------------------------------
    # PAGINATION AND NAVIGATION
    # ---------------------------------------------------------

    def test_pagination_preserves_search_and_filter_parameters(self):
        # Create additional valid secondary records directly.
        # This test concerns directory pagination, not creation.
        StudentEnrollment.objects.bulk_create([
            StudentEnrollment(
                student=self.student,
                program=self.program,
                academic_year=self.current_year,
                start_date=date(2026, 9, 1),
                year_of_study=1,
                is_primary=False,
            )
            for _ in range(26)
        ])

        response, first_page = self.get_records(
            q="Amara",
            enrollment_status="ACTIVE",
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
        self.assertContains(response, "enrollment_status=ACTIVE")

        response, second_page = self.get_records(
            q="Amara",
            enrollment_status="ACTIVE",
            page=2,
        )

        self.assertEqual(len(second_page), 2)

        self.assertFalse(
            {record.pk for record in first_page}
            & {record.pk for record in second_page},
        )

    def test_admin_receives_enrollment_navigation(self):
        response, _ = self.get_records()

        self.assertContains(
            response,
            f'href="{self.list_url}"',
        )

        self.assertContains(response, "Enrollments")

    def test_student_receives_personal_enrollment_navigation(self):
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

        self.assertContains(response, "My enrollments")

    def test_global_creation_cancel_returns_to_enrollment_directory(self):
        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.context["cancel_url"],
            self.list_url,
        )

        self.assertEqual(
            response.context["cancel_label"],
            "Enrollments",
        )

    # ---------------------------------------------------------
    # RECORD RETENTION
    # ---------------------------------------------------------

    def test_enrollment_has_no_workspace_deletion_route(self):
        with self.assertRaises(NoReverseMatch):
            reverse(
                "profiles:enrollment-delete",
                args=[self.current_enrollment.pk],
            )

    def test_enrollment_detail_does_not_accept_post_mutations(self):
        detail_url = reverse(
            "profiles:enrollment-detail",
            args=[self.current_enrollment.pk],
        )

        response = self.client.post(
            detail_url,
            {"action": "delete"},
        )

        self.assertEqual(response.status_code, 405)

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=self.current_enrollment.pk,
            ).exists(),
        )

    def test_historical_enrollment_protects_referenced_program(self):
        with self.assertRaises(ProtectedError):
            self.language_program.delete()

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=self.historical_enrollment.pk,
            ).exists(),
        )

    def test_historical_enrollment_protects_referenced_academic_year(self):
        with self.assertRaises(ProtectedError):
            self.previous_year.delete()

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=self.historical_enrollment.pk,
            ).exists(),
        )

    def test_enrollment_protects_referenced_student(self):
        with self.assertRaises(ProtectedError):
            self.student.delete()

        self.assertTrue(
            StudentEnrollment.objects.filter(
                pk=self.current_enrollment.pk,
            ).exists(),
        )