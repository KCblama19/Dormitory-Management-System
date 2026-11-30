
"""Integration and domain regression tests for major management."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.profiles.academic_catalog.department_service import (
    DepartmentService,
)
from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program


class MajorManagementTests(TestCase):
    """Verify major workflows and departmental relationship rules."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="major-admin@example.com",
            password="MajorTestPassword123!",
        )

        cls.student = User.objects.create_student(
            date_of_birth=date(2003, 4, 8),
        )
        cls.student.is_claimed = True
        cls.student.save(update_fields=["is_claimed"])

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1995, 5, 10),
        )
        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        cls.other_department = Department.objects.create(
            code="EE",
            name="Electrical Engineering",
        )

        cls.inactive_department = Department.objects.create(
            code="BUS",
            name="Business Administration",
            is_active=False,
        )

        cls.major = MajorService.create(
            actor=cls.admin,
            code="SE",
            name="Software Engineering",
            department=cls.department,
        )

    def setUp(self):

        self.list_url = reverse("profiles:major-list")
        self.create_url = reverse("profiles:major-create")

    def major_url(self, action: str) -> str:

        return reverse(
            f"profiles:major-{action}",
            args=[self.major.pk],
        )

    def major_data(self, **overrides) -> dict:
        """Provide valid major configuration data."""

        return {
            "code": "AI",
            "name": "Artificial Intelligence",
            "department": self.department.pk,
            **overrides,
        }

    def create_program(self, *, is_active=True) -> Program:
        """Create a dependent program for lifecycle tests."""

        degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
            duration_years=4,
        )

        return Program.objects.create(
            code="BSC-SE",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=degree,
            major=self.major,
            is_active=is_active,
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

    def test_non_admin_cannot_manage_majors(self):

        for account in (self.student, self.staff):

            self.client.force_login(account)

            read_urls = (
                self.list_url,
                self.create_url,
                self.major_url("update"),
                self.major_url("delete"),
            )

            for url in read_urls:
                with self.subTest(account=account.account_type, url=url):

                    response = self.client.get(url)

                    self.assertEqual(response.status_code, 403)

            operations = (
                (self.create_url, self.major_data()),
                (self.major_url("update"), self.major_data()),
                (self.major_url("activate"), {}),
                (self.major_url("deactivate"), {}),
                (self.major_url("delete"), {}),
            )

            for url, data in operations:
                with self.subTest(account=account.account_type, url=url):

                    response = self.client.post(url, data)

                    self.assertEqual(response.status_code, 403)

            self.client.logout()

        self.assertEqual(Major.objects.count(), 1)

        self.major.refresh_from_db()

        self.assertEqual(self.major.code, "SE")
        self.assertTrue(self.major.is_active)

    def test_service_enforces_authorization(self):

        with self.assertRaises(PermissionDenied):

            MajorService.create(
                actor=self.staff,
                code="AI",
                name="Artificial Intelligence",
                department=self.department,
            )

        with self.assertRaises(PermissionDenied):

            MajorService.delete(
                actor=self.student,
                major=self.major,
            )

    # ---------------------------------------------------------
    # DIRECTORY
    # ---------------------------------------------------------

    def test_directory_uses_shared_workspace(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )

        self.assertTemplateUsed(
            response,
            "profiles/academic_catalog/majors/list.html",
        )

        self.assertContains(response, self.major.name)
        self.assertContains(response, self.department.name)

    def test_directory_counts_programs(self):

        self.create_program(is_active=False)

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        major = response.context["majors"][0]

        # Both active and inactive programs must count as references.
        self.assertEqual(major.program_count, 1)

    def test_search_by_major_and_department(self):

        self.client.force_login(self.admin)

        for term in (
            "software",
            "SE",
            "Computer Science",
            "CS",
        ):
            with self.subTest(term=term):

                response = self.client.get(
                    self.list_url,
                    {"q": term},
                )

                self.assertContains(response, self.major.name)

        response = self.client.get(
            self.list_url,
            {"q": "nonexistent"},
        )

        self.assertContains(response, "No matching majors")

    def test_directory_empty_state(self):

        Major.objects.all().delete()

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertContains(response, "No majors yet")

    def test_directory_is_paginated(self):

        Major.objects.bulk_create(
            [
                Major(
                    code=f"MAJ-{index:02d}",
                    name=f"Test Major {index}",
                    department=self.department,
                )
                for index in range(25)
            ]
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertTrue(response.context["is_paginated"])
        self.assertEqual(response.context["paginator"].count, 26)
        self.assertEqual(len(response.context["majors"]), 25)

        response = self.client.get(
            self.list_url,
            {"page": 2},
        )

        self.assertEqual(len(response.context["majors"]), 1)

    # ---------------------------------------------------------
    # CREATE
    # ---------------------------------------------------------

    def test_create_form_only_offers_active_departments(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.create_url)

        self.assertTemplateUsed(
            response,
            "profiles/academic_catalog/majors/form.html",
        )

        form = response.context["form"]

        self.assertEqual(
            set(form.fields),
            {"code", "name", "department"},
        )

        department_ids = set(
            form.fields["department"].queryset.values_list(
                "pk",
                flat=True,
            )
        )

        self.assertIn(self.department.pk, department_ids)
        self.assertIn(self.other_department.pk, department_ids)

        self.assertNotIn(
            self.inactive_department.pk,
            department_ids,
        )

    def test_admin_can_create_major(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.major_data(),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        major = Major.objects.get(code="AI")

        self.assertTrue(major.is_active)
        self.assertEqual(major.department_id, self.department.pk)

        self.assertContains(
            response,
            "Major created successfully.",
        )

    def test_create_rejects_inactive_department(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.major_data(
                department=self.inactive_department.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("department", response.context["form"].errors)
        self.assertEqual(Major.objects.count(), 1)

    def test_service_rejects_stale_department_state(self):

        # Keep a stale active instance while changing the database
        # record to inactive through the department service.
        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        with self.assertRaises(ValidationError):

            MajorService.create(
                actor=self.admin,
                code="AI",
                name="Artificial Intelligence",
                department=self.department,
            )

        self.assertEqual(Major.objects.count(), 1)

    def test_duplicate_major_code_is_rejected(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.major_data(code=self.major.code),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("code", response.context["form"].errors)

        self.assertEqual(Major.objects.count(), 1)

    def test_duplicate_name_in_same_department_is_rejected(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.major_data(name=self.major.name),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)

        self.assertEqual(Major.objects.count(), 1)

    def test_same_name_in_different_departments_is_allowed(self):

        major = MajorService.create(
            actor=self.admin,
            code="SE-EE",
            name=self.major.name,
            department=self.other_department,
        )

        self.assertEqual(
            major.department_id,
            self.other_department.pk,
        )

        self.assertEqual(Major.objects.count(), 2)

    # ---------------------------------------------------------
    # UPDATE
    # ---------------------------------------------------------

    def test_admin_can_move_unused_major(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("update"),
            self.major_data(
                code=self.major.code,
                name=self.major.name,
                department=self.other_department.pk,
            ),
        )

        self.assertRedirects(response, self.list_url)

        self.major.refresh_from_db()

        self.assertEqual(
            self.major.department_id,
            self.other_department.pk,
        )

    def test_referenced_major_cannot_change_department(self):

        program = self.create_program(is_active=False)

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("update"),
            self.major_data(
                code=self.major.code,
                name=self.major.name,
                department=self.other_department.pk,
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "cannot be moved to another department",
        )

        self.major.refresh_from_db()

        self.assertEqual(
            self.major.department_id,
            self.department.pk,
        )

        self.assertTrue(
            Program.objects.filter(pk=program.pk).exists()
        )

    def test_service_rejects_move_to_inactive_department(self):

        with self.assertRaises(ValidationError):

            MajorService.update(
                actor=self.admin,
                major=self.major,
                code=self.major.code,
                name=self.major.name,
                department=self.inactive_department,
            )

        self.major.refresh_from_db()

        self.assertEqual(
            self.major.department_id,
            self.department.pk,
        )

    def test_existing_inactive_department_can_be_retained(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.major_url("update"),
        )

        self.assertTrue(
            response.context["form"]
            .fields["department"]
            .queryset.filter(pk=self.department.pk)
            .exists()
        )

        response = self.client.post(
            self.major_url("update"),
            self.major_data(
                code=self.major.code,
                name="Software Engineering Revised",
            ),
        )

        self.assertRedirects(response, self.list_url)

        self.major.refresh_from_db()

        self.assertEqual(
            self.major.name,
            "Software Engineering Revised",
        )

        self.assertEqual(
            self.major.department_id,
            self.department.pk,
        )

    def test_update_preserves_inactive_status(self):

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("update"),
            self.major_data(
                code=self.major.code,
                name="Software Engineering Revised",
                is_active="on",
            ),
        )

        self.assertRedirects(response, self.list_url)

        self.major.refresh_from_db()

        self.assertFalse(self.major.is_active)

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    def test_status_operations_are_post_only(self):

        self.client.force_login(self.admin)

        for action in ("activate", "deactivate"):

            response = self.client.get(self.major_url(action))

            self.assertEqual(response.status_code, 405)

    def test_activate_and_deactivate(self):

        self.client.force_login(self.admin)

        for action, expected_status in (
            ("deactivate", False),
            ("activate", True),
        ):

            response = self.client.post(self.major_url(action))

            self.assertRedirects(response, self.list_url)

            self.major.refresh_from_db()

            self.assertEqual(
                self.major.is_active,
                expected_status,
            )

    def test_activation_requires_active_parent_department(self):

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("activate"),
            follow=True,
        )

        self.assertContains(response, "Select an active department.")

        self.major.refresh_from_db()

        self.assertFalse(self.major.is_active)

    def test_directory_explains_inactive_parent_department(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertContains(response, "Department inactive")

        self.assertContains(
            response,
            "Unavailable for new enrollments",
        )

        self.major.refresh_from_db()

        self.assertTrue(self.major.is_active)

    def test_major_deactivation_preserves_associated_programs(self):

        program = self.create_program()

        self.assertTrue(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        program.refresh_from_db()

        self.assertTrue(program.is_active)

        self.assertFalse(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

    # ---------------------------------------------------------
    # DELETION
    # ---------------------------------------------------------

    def test_active_major_cannot_be_deleted(self):

        with self.assertRaises(ConflictError):

            MajorService.delete(
                actor=self.admin,
                major=self.major,
            )

        self.assertTrue(
            Major.objects.filter(pk=self.major.pk).exists()
        )

    def test_get_confirmation_does_not_delete_major(self):

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.major_url("delete"),
        )

        self.assertTemplateUsed(
            response,
            "includes/delete_confirmation.html",
        )

        self.assertTrue(
            Major.objects.filter(pk=self.major.pk).exists()
        )

    def test_unused_inactive_major_can_be_deleted(self):

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("delete"),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.assertFalse(
            Major.objects.filter(pk=self.major.pk).exists()
        )

        self.assertContains(
            response,
            "Major deleted successfully.",
        )

    def test_major_referenced_by_inactive_program_cannot_be_deleted(self):

        program = self.create_program(is_active=False)

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("delete"),
            follow=True,
        )

        self.assertContains(response, "cannot be deleted.")

        self.assertTrue(
            Major.objects.filter(pk=self.major.pk).exists()
        )

        self.assertTrue(
            Program.objects.filter(pk=program.pk).exists()
        )

    def test_stale_inactive_major_cannot_bypass_deletion_rules(self):

        stale_major = MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=False,
        )

        MajorService.set_active(
            actor=self.admin,
            major=self.major,
            is_active=True,
        )

        with self.assertRaises(ConflictError):

            MajorService.delete(
                actor=self.admin,
                major=stale_major,
            )

        self.assertTrue(
            Major.objects.filter(
                pk=self.major.pk,
                is_active=True,
            ).exists()
        )

    # ---------------------------------------------------------
    # REQUEST SECURITY
    # ---------------------------------------------------------

    def test_management_posts_require_csrf(self):

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operations = (
            (self.create_url, self.major_data()),
            (self.major_url("update"), self.major_data()),
            (self.major_url("activate"), {}),
            (self.major_url("deactivate"), {}),
            (self.major_url("delete"), {}),
        )

        for url, data in operations:
            with self.subTest(url=url):

                response = client.post(url, data)

                self.assertEqual(response.status_code, 403)
                
    def test_referenced_major_disables_department_field(self):

        self.create_program()

        self.client.force_login(self.admin)

        response = self.client.get(
            self.major_url("update"),
        )

        form = response.context["form"]

        self.assertTrue(
            form.fields["department"].disabled
        )

        self.assertFalse(form.fields["name"].disabled)
        self.assertFalse(form.fields["code"].disabled)

    def test_referenced_major_accepts_omitted_department_field(self):

        self.create_program()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.major_url("update"),
            {
                "code": self.major.code,
                "name": "Software Engineering Revised",
            },
        )

        self.assertRedirects(response, self.list_url)

        self.major.refresh_from_db()

        self.assertEqual(
            self.major.department_id,
            self.department.pk,
        )

        self.assertEqual(
            self.major.name,
            "Software Engineering Revised",
        )