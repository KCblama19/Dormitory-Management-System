
"""Integration and domain regression tests for academic programs."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender
from apps.profiles.academic_catalog.department_service import DepartmentService
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.enrollment_service import EnrollmentService


class ProgramManagementTests(TestCase):
    """Verify program management and enrollment integrity."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="program-admin@example.com",
            password="ProgramTestPassword123!",
        )

        cls.student_user = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )
        cls.student_user.is_claimed = True
        cls.student_user.save(update_fields=["is_claimed"])

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1995, 5, 10),
        )
        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.student = Student.objects.create(
            user=cls.student_user,
            student_id="PROG001",
            first_name="Test",
            last_name="Student",
            gender=gender,
            nationality="LR",
        )

        cls.department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        cls.major = Major.objects.create(
            code="SE",
            name="Software Engineering",
            department=cls.department,
        )

        cls.degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
            duration_years=4,
        )

        cls.inactive_degree = Degree.objects.create(
            code="MSC",
            name="Master of Science",
            academic_level=Degree.AcademicLevel.POSTGRADUATE,
            duration_years=3,
            is_active=False,
        )

        cls.year = AcademicYear.objects.create(
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
            is_current=True,
            is_active=True,
        )

        cls.program = ProgramService.create(
            actor=cls.admin,
            code="BSC-SE-EN",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=cls.degree,
            major=cls.major,
        )

    def setUp(self):
        self.list_url = reverse("profiles:program-list")
        self.create_url = reverse("profiles:program-create")

    def program_url(self, action: str) -> str:
        return reverse(
            f"profiles:program-{action}",
            args=[self.program.pk],
        )

    def program_data(self, **overrides) -> dict:
        """Return valid browser form data."""

        return {
            "code": "BSC-SE-ZH",
            "name": "Software Engineering Chinese",
            "program_type": Program.ProgramType.DEGREE,
            "instruction_language": Program.InstructionLanguage.CHINESE,
            "degree": self.degree.pk,
            "major": self.major.pk,
            **overrides,
        }

    def service_data(self, **overrides) -> dict:
        """Return validated domain service arguments."""

        return {
            "code": self.program.code,
            "name": self.program.name,
            "program_type": self.program.program_type,
            "instruction_language": self.program.instruction_language,
            "degree": self.degree,
            "major": self.major,
            **overrides,
        }

    def create_enrollment(self) -> StudentEnrollment:
        """Exercise the real enrollment service and catalog locking."""

        return EnrollmentService.create_enrollment(
            actor=self.admin,
            student=self.student,
            program=self.program,
            academic_year=self.year,
            start_date=date(2026, 9, 1),
            year_of_study=1,
        )

    # ---------------------------------------------------------
    # AUTHORIZATION
    # ---------------------------------------------------------

    def test_anonymous_user_is_redirected_to_login(self):

        response = self.client.get(self.list_url)

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.list_url}",
            fetch_redirect_response=False,
        )

    def test_non_admin_accounts_cannot_manage_programs(self):

        for account in (self.student_user, self.staff):
            self.client.force_login(account)

            for url in (
                self.list_url,
                self.create_url,
                self.program_url("update"),
                self.program_url("delete"),
            ):
                with self.subTest(account=account.account_type, url=url):
                    self.assertEqual(
                        self.client.get(url).status_code,
                        403,
                    )

            operations = (
                (self.create_url, self.program_data()),
                (self.program_url("update"), self.program_data()),
                (self.program_url("activate"), {}),
                (self.program_url("deactivate"), {}),
                (self.program_url("delete"), {}),
            )

            for url, data in operations:
                with self.subTest(account=account.account_type, url=url):
                    self.assertEqual(
                        self.client.post(url, data).status_code,
                        403,
                    )

            self.client.logout()

        self.program.refresh_from_db()

        self.assertTrue(self.program.is_active)
        self.assertEqual(Program.objects.count(), 1)

    def test_service_rejects_unauthorized_management(self):

        with self.assertRaises(PermissionDenied):
            ProgramService.create(
                actor=self.staff,
                **self.service_data(code="FORBIDDEN"),
            )

        with self.assertRaises(PermissionDenied):
            ProgramService.delete(
                actor=self.student_user,
                program=self.program,
            )

    # ---------------------------------------------------------
    # DIRECTORY
    # ---------------------------------------------------------

    def test_directory_uses_shared_workspace(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )

        self.assertTemplateUsed(
            response,
            "profiles/academic_catalog/programs/list.html",
        )

        self.assertContains(response, self.program.name)

    def test_directory_reports_effective_availability(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        program = response.context["programs"][0]

        self.assertTrue(program.is_available)

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        response = self.client.get(self.list_url)

        program = response.context["programs"][0]

        self.assertTrue(program.is_active)
        self.assertFalse(program.is_available)

        self.assertContains(
            response,
            "Unavailable for new enrollments",
        )

    def test_directory_counts_all_enrollments(self):

        enrollment = self.create_enrollment()

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 6, 30),
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(
            response.context["programs"][0].enrollment_count,
            1,
        )

    def test_search_by_program_and_catalog_details(self):

        self.client.force_login(self.admin)

        for term in (
            "BSC-SE-EN",
            "Software Engineering",
            "Bachelor of Science",
            "Computer Science",
        ):
            with self.subTest(term=term):
                response = self.client.get(
                    self.list_url,
                    {"q": term},
                )

                self.assertEqual(
                    response.context["paginator"].count,
                    1,
                )

        response = self.client.get(
            self.list_url,
            {"q": "nonexistent"},
        )

        self.assertContains(response, "No matching programs")

    def test_directory_empty_state(self):

        Program.objects.all().delete()

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertContains(response, "No programs yet")

    def test_directory_is_paginated(self):

        Program.objects.bulk_create([
            Program(
                code=f"LANG-{index:02d}",
                name=f"Language Program {index}",
                program_type=Program.ProgramType.LANGUAGE,
                instruction_language=Program.InstructionLanguage.CHINESE,
            )
            for index in range(25)
        ])

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.context["paginator"].count, 26)
        self.assertEqual(len(response.context["programs"]), 25)

        response = self.client.get(
            self.list_url,
            {"page": 2},
        )

        self.assertEqual(len(response.context["programs"]), 1)

    # ---------------------------------------------------------
    # PROGRAM CREATION AND VALIDATION
    # ---------------------------------------------------------

    def test_create_form_only_offers_available_catalog_records(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.create_url)

        self.assertTemplateUsed(
            response,
            "profiles/academic_catalog/programs/form.html",
        )

        form = response.context["form"]

        self.assertEqual(
            set(form.fields),
            {
                "code",
                "name",
                "program_type",
                "instruction_language",
                "degree",
                "major",
            },
        )

        self.assertFalse(
            form.fields["degree"].queryset.filter(
                pk=self.inactive_degree.pk,
            ).exists()
        )

    def test_admin_can_create_degree_program(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.program_data(),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        program = Program.objects.get(code="BSC-SE-ZH")

        self.assertEqual(program.degree_id, self.degree.pk)
        self.assertEqual(program.major_id, self.major.pk)
        self.assertTrue(program.is_active)

        self.assertContains(
            response,
            "Program created successfully.",
        )

    def test_degree_program_requires_degree_and_major(self):

        self.client.force_login(self.admin)

        for missing_field in ("degree", "major"):
            with self.subTest(field=missing_field):

                response = self.client.post(
                    self.create_url,
                    self.program_data(**{missing_field: ""}),
                )

                self.assertEqual(response.status_code, 200)

                self.assertIn(
                    missing_field,
                    response.context["form"].errors,
                )

        self.assertEqual(Program.objects.count(), 1)

    def test_language_program_can_omit_degree_and_major(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.program_data(
                code="LANG-ZH",
                name="Chinese Language",
                program_type=Program.ProgramType.LANGUAGE,
                degree="",
                major="",
            ),
        )

        self.assertRedirects(response, self.list_url)

        program = Program.objects.get(code="LANG-ZH")

        self.assertIsNone(program.degree_id)
        self.assertIsNone(program.major_id)

    def test_language_program_rejects_academic_relationships(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.program_data(
                program_type=Program.ProgramType.LANGUAGE,
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(Program.objects.count(), 1)

    def test_exchange_program_can_omit_degree_and_major(self):

        program = ProgramService.create(
            actor=self.admin,
            code="EXCHANGE-EN",
            name="Exchange Studies",
            program_type=Program.ProgramType.EXCHANGE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
        )

        self.assertIsNone(program.degree_id)
        self.assertIsNone(program.major_id)

    def test_duplicate_program_code_is_rejected(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.program_data(code=self.program.code),
        )

        self.assertIn("code", response.context["form"].errors)
        self.assertEqual(Program.objects.count(), 1)

    def test_service_rejects_inactive_degree(self):

        with self.assertRaises(ValidationError):
            ProgramService.create(
                actor=self.admin,
                **self.service_data(
                    code="MSC-SE",
                    degree=self.inactive_degree,
                ),
            )

    def test_service_rejects_major_under_inactive_department(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        with self.assertRaises(ValidationError):
            ProgramService.create(
                actor=self.admin,
                **self.service_data(code="BSC-NEW"),
            )

    # ---------------------------------------------------------
    # PROGRAM UPDATES
    # ---------------------------------------------------------

    def test_unused_program_can_change_academic_structure(self):

        program = ProgramService.update(
            actor=self.admin,
            program=self.program,
            **self.service_data(
                instruction_language=Program.InstructionLanguage.CHINESE,
            ),
        )

        self.assertEqual(
            program.instruction_language,
            Program.InstructionLanguage.CHINESE,
        )

    def test_referenced_program_cannot_change_academic_structure(self):

        self.create_enrollment()

        with self.assertRaises(ConflictError):
            ProgramService.update(
                actor=self.admin,
                program=self.program,
                **self.service_data(
                    instruction_language=Program.InstructionLanguage.CHINESE,
                ),
            )

        self.program.refresh_from_db()

        self.assertEqual(
            self.program.instruction_language,
            Program.InstructionLanguage.ENGLISH,
        )

    def test_edit_view_rejects_referenced_program_structure_change(self):

        self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.program_url("update"),
            self.program_data(code=self.program.code),
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "enrollment history cannot be changed",
        )

    def test_referenced_program_allows_name_and_code_corrections(self):

        self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.program_url("update"),
            self.program_data(
                code="BSC-SE-EN-NEW",
                name="Software Engineering Revised",
                instruction_language=Program.InstructionLanguage.ENGLISH,
            ),
        )

        self.assertRedirects(response, self.list_url)

        self.program.refresh_from_db()

        self.assertEqual(
            self.program.name,
            "Software Engineering Revised",
        )

        self.assertEqual(self.program.code, "BSC-SE-EN-NEW")
        self.assertTrue(self.program.is_active)

    def test_existing_inactive_catalog_relationship_can_be_retained(self):

        self.degree.is_active = False
        self.degree.save(update_fields=["is_active"])

        self.client.force_login(self.admin)

        response = self.client.get(
            self.program_url("update"),
        )

        self.assertTrue(
            response.context["form"].fields["degree"]
            .queryset.filter(pk=self.degree.pk).exists()
        )

        response = self.client.post(
            self.program_url("update"),
            self.program_data(
                code=self.program.code,
                name="Software Engineering Revised",
                instruction_language=Program.InstructionLanguage.ENGLISH,
            ),
        )

        self.assertRedirects(response, self.list_url)

    # ---------------------------------------------------------
    # STATUS AND ENROLLMENT INTEGRITY
    # ---------------------------------------------------------

    def test_status_operations_are_post_only(self):

        self.client.force_login(self.admin)

        for action in ("activate", "deactivate"):

            response = self.client.get(
                self.program_url(action),
            )

            self.assertEqual(response.status_code, 405)

    def test_activate_and_deactivate(self):

        self.client.force_login(self.admin)

        for action, expected in (
            ("deactivate", False),
            ("activate", True),
        ):
            response = self.client.post(
                self.program_url(action),
            )

            self.assertRedirects(response, self.list_url)

            self.program.refresh_from_db()

            self.assertEqual(self.program.is_active, expected)

    def test_activation_requires_available_catalog_records(self):

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        self.degree.is_active = False
        self.degree.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            ProgramService.set_active(
                actor=self.admin,
                program=self.program,
                is_active=True,
            )

        self.program.refresh_from_db()

        self.assertFalse(self.program.is_active)

    def test_deactivation_preserves_existing_enrollments(self):

        enrollment = self.create_enrollment()

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        enrollment.refresh_from_db()

        self.assertEqual(
            enrollment.enrollment_status,
            StudentEnrollment.EnrollmentStatus.ACTIVE,
        )

        self.assertEqual(
            enrollment.program_id,
            self.program.pk,
        )

    def test_new_enrollment_rejects_inactive_program(self):

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        with self.assertRaises(ValidationError):
            self.create_enrollment()

        self.assertFalse(
            StudentEnrollment.objects.filter(
                program=self.program,
            ).exists()
        )

    def test_new_enrollment_rejects_inactive_parent_catalog(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        with self.assertRaises(ValidationError):
            self.create_enrollment()

        self.assertFalse(
            StudentEnrollment.objects.filter(
                program=self.program,
            ).exists()
        )

    # ---------------------------------------------------------
    # PROTECTED DELETION
    # ---------------------------------------------------------

    def test_active_program_cannot_be_deleted(self):

        with self.assertRaises(ConflictError):
            ProgramService.delete(
                actor=self.admin,
                program=self.program,
            )

        self.assertTrue(
            Program.objects.filter(pk=self.program.pk).exists()
        )

    def test_delete_confirmation_does_not_remove_program(self):

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.program_url("delete"),
        )

        self.assertTemplateUsed(
            response,
            "includes/delete_confirmation.html",
        )

        self.assertTrue(
            Program.objects.filter(pk=self.program.pk).exists()
        )

    def test_admin_can_delete_unused_inactive_program(self):

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.program_url("delete"),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.assertFalse(
            Program.objects.filter(pk=self.program.pk).exists()
        )

        self.assertContains(
            response,
            "Program deleted successfully.",
        )

        # Deleting a program must not delete its catalog parents.
        self.assertTrue(
            Degree.objects.filter(pk=self.degree.pk).exists()
        )

        self.assertTrue(
            Major.objects.filter(pk=self.major.pk).exists()
        )

    def test_program_with_completed_enrollment_cannot_be_deleted(self):

        enrollment = self.create_enrollment()

        EnrollmentService.complete_enrollment(
            actor=self.admin,
            enrollment=enrollment,
            end_date=date(2027, 6, 30),
        )

        ProgramService.set_active(
            actor=self.admin,
            program=self.program,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.program_url("delete"),
            follow=True,
        )

        self.assertContains(
            response,
            "A program with enrollment history cannot be deleted.",
        )

        self.assertTrue(
            Program.objects.filter(pk=self.program.pk).exists()
        )

        self.assertTrue(
            StudentEnrollment.objects.filter(pk=enrollment.pk).exists()
        )

    # ---------------------------------------------------------
    # REQUEST SECURITY
    # ---------------------------------------------------------

    def test_management_posts_require_csrf(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operations = (
            (self.create_url, self.program_data()),
            (self.program_url("update"), self.program_data()),
            (self.program_url("activate"), {}),
            (self.program_url("deactivate"), {}),
            (self.program_url("delete"), {}),
        )

        for url, data in operations:
            with self.subTest(url=url):

                response = client.post(url, data)

                self.assertEqual(response.status_code, 403)
                
    def test_invalid_language_program_is_unavailable(self):

        # Bypass model validation deliberately to represent
        # malformed data written by an older integration.
        program = Program.objects.create(
            code="INVALID-LANG",
            name="Invalid Language Program",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
            degree=self.degree,
            major=self.major,
        )

        self.assertFalse(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

    def test_referenced_program_disables_academic_structure_fields(self):

        self.create_enrollment()

        self.client.force_login(self.admin)

        response = self.client.get(
            self.program_url("update"),
        )

        form = response.context["form"]

        for field_name in (
            "program_type",
            "instruction_language",
            "degree",
            "major",
        ):
            with self.subTest(field=field_name):
                self.assertTrue(
                    form.fields[field_name].disabled
                )

        self.assertFalse(form.fields["code"].disabled)
        self.assertFalse(form.fields["name"].disabled)

    def test_referenced_program_accepts_omitted_disabled_fields(self):

        self.create_enrollment()

        self.client.force_login(self.admin)

        # Browsers omit disabled fields when submitting forms.
        response = self.client.post(
            self.program_url("update"),
            {
                "code": self.program.code,
                "name": "Software Engineering Revised",
            },
        )

        self.assertRedirects(response, self.list_url)

        self.program.refresh_from_db()

        self.assertEqual(
            self.program.name,
            "Software Engineering Revised",
        )

        self.assertEqual(
            self.program.degree_id,
            self.degree.pk,
        )

        self.assertEqual(
            self.program.major_id,
            self.major.pk,
        )

        self.assertEqual(
            self.program.instruction_language,
            Program.InstructionLanguage.ENGLISH,
        )
        
    def test_directory_renders_program_without_optional_relationships(self):
        """Non-degree programs must render without invalid catalog URLs."""

        program = ProgramService.create(
            actor=self.admin,
            code="LANG-ZH",
            name="Chinese Language",
            program_type=Program.ProgramType.LANGUAGE,
            instruction_language=Program.InstructionLanguage.CHINESE,
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.list_url,
            {"q": program.code},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, program.name)
        self.assertContains(response, "Not applicable")

        self.assertIsNone(program.degree_id)
        self.assertIsNone(program.major_id)
        