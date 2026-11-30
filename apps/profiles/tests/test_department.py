
"""Integration and domain regression tests for department management."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, PermissionDenied
from apps.profiles.academic_catalog.department_service import (
    DepartmentService,
)
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program


class DepartmentManagementTests(TestCase):
    """Verify department operations through production URLs and services."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="department-admin@example.com",
            password="DepartmentTestPassword123!",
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

        cls.department = DepartmentService.create(
            actor=cls.admin,
            code="CS",
            name="Computer Science",
        )

    def setUp(self):

        self.list_url = reverse("profiles:department-list")
        self.create_url = reverse("profiles:department-create")

    def department_url(self, action: str) -> str:
        """Resolve a lifecycle or configuration operation."""

        return reverse(
            f"profiles:department-{action}",
            args=[self.department.pk],
        )

    def department_data(self, **overrides) -> dict:
        """Provide valid department configuration data."""

        return {
            "code": "EE",
            "name": "Electrical Engineering",
            **overrides,
        }

    def create_major(self, *, is_active=True) -> Major:
        """Create a major referencing the department under test."""

        return Major.objects.create(
            code="SE",
            name="Software Engineering",
            department=self.department,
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

    def test_non_admin_accounts_cannot_manage_departments(self):

        for account in (self.student, self.staff):

            self.client.force_login(account)

            read_urls = (
                self.list_url,
                self.create_url,
                self.department_url("update"),
                self.department_url("delete"),
            )

            for url in read_urls:
                with self.subTest(account=account.account_type, url=url):
                    self.assertEqual(
                        self.client.get(url).status_code,
                        403,
                    )

            operations = (
                (self.create_url, self.department_data()),
                (
                    self.department_url("update"),
                    self.department_data(),
                ),
                (self.department_url("activate"), {}),
                (self.department_url("deactivate"), {}),
                (self.department_url("delete"), {}),
            )

            for url, data in operations:
                with self.subTest(account=account.account_type, url=url):
                    self.assertEqual(
                        self.client.post(url, data).status_code,
                        403,
                    )

            self.client.logout()

        self.department.refresh_from_db()

        self.assertEqual(self.department.code, "CS")
        self.assertTrue(self.department.is_active)
        self.assertEqual(Department.objects.count(), 1)

    def test_service_requires_catalog_permission(self):

        with self.assertRaises(PermissionDenied):

            DepartmentService.create(
                actor=self.staff,
                **self.department_data(),
            )

    def test_service_rejects_unauthorized_deletion(self):

        with self.assertRaises(PermissionDenied):

            DepartmentService.delete(
                actor=self.student,
                department=self.department,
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
            "profiles/academic_catalog/departments/list.html",
        )

        self.assertContains(response, self.department.name)

    def test_directory_counts_associated_majors(self):

        self.create_major()

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        department = response.context["departments"][0]

        self.assertEqual(department.major_count, 1)

    def test_search_by_name_and_code(self):

        self.client.force_login(self.admin)

        for term in ("computer", "cs"):

            response = self.client.get(
                self.list_url,
                {"q": term},
            )

            self.assertContains(
                response,
                self.department.name,
            )

        response = self.client.get(
            self.list_url,
            {"q": "nonexistent"},
        )

        self.assertContains(
            response,
            "No matching departments",
        )

    def test_directory_empty_state(self):

        Department.objects.all().delete()

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertContains(response, "No departments yet")

    def test_directory_is_paginated(self):

        Department.objects.bulk_create(
            [
                Department(
                    code=f"DEP-{index:02d}",
                    name=f"Test Department {index}",
                )
                for index in range(25)
            ]
        )

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertTrue(response.context["is_paginated"])
        self.assertEqual(response.context["paginator"].count, 26)
        self.assertEqual(len(response.context["departments"]), 25)

        response = self.client.get(self.list_url, {"page": 2})

        self.assertEqual(len(response.context["departments"]), 1)

    # ---------------------------------------------------------
    # CREATE AND UPDATE
    # ---------------------------------------------------------

    def test_create_form_excludes_operational_status(self):

        self.client.force_login(self.admin)

        response = self.client.get(self.create_url)

        self.assertTemplateUsed(
            response,
            "profiles/academic_catalog/departments/form.html",
        )

        self.assertEqual(
            set(response.context["form"].fields),
            {"code", "name"},
        )

    def test_admin_can_create_department(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.department_data(),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        department = Department.objects.get(code="EE")

        self.assertTrue(department.is_active)

        self.assertEqual(
            department.name,
            "Electrical Engineering",
        )

        self.assertContains(
            response,
            "Department created successfully.",
        )

    def test_duplicate_department_code_is_rejected(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.department_data(code=self.department.code),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("code", response.context["form"].errors)
        self.assertEqual(Department.objects.count(), 1)

    def test_department_requires_name_and_code(self):

        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            {"name": "", "code": ""},
        )

        self.assertIn("name", response.context["form"].errors)
        self.assertIn("code", response.context["form"].errors)

    def test_update_form_loads_existing_details(self):

        self.client.force_login(self.admin)

        response = self.client.get(
            self.department_url("update"),
        )

        form = response.context["form"]

        self.assertEqual(form.initial["code"], "CS")

        self.assertEqual(
            form.initial["name"],
            "Computer Science",
        )

    def test_update_preserves_inactive_status(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.department_url("update"),
            self.department_data(
                code="CS",
                name="School of Computer Science",
                is_active="on",
            ),
        )

        self.assertRedirects(response, self.list_url)

        self.department.refresh_from_db()

        self.assertEqual(
            self.department.name,
            "School of Computer Science",
        )

        self.assertFalse(self.department.is_active)

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    def test_status_operations_are_post_only(self):

        self.client.force_login(self.admin)

        for action in ("activate", "deactivate"):

            response = self.client.get(
                self.department_url(action),
            )

            self.assertEqual(response.status_code, 405)

    def test_status_operations(self):

        self.client.force_login(self.admin)

        for action, expected in (
            ("deactivate", False),
            ("activate", True),
        ):

            response = self.client.post(
                self.department_url(action),
            )

            self.assertRedirects(response, self.list_url)

            self.department.refresh_from_db()

            self.assertEqual(
                self.department.is_active,
                expected,
            )

    def test_deactivation_preserves_related_academic_records(self):

        major = self.create_major()

        degree = Degree.objects.create(
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
            duration_years=4,
        )

        program = Program.objects.create(
            code="BSC-SE",
            name="Software Engineering",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            major=major,
            degree=degree,
        )

        self.assertTrue(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        major.refresh_from_db()
        program.refresh_from_db()

        # Availability changes without destroying or deactivating
        # the dependent academic records themselves.
        self.assertTrue(major.is_active)
        self.assertTrue(program.is_active)

        self.assertFalse(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

    # ---------------------------------------------------------
    # DELETION
    # ---------------------------------------------------------

    def test_active_department_cannot_be_deleted(self):

        with self.assertRaises(ConflictError):

            DepartmentService.delete(
                actor=self.admin,
                department=self.department,
            )

        self.assertTrue(
            Department.objects.filter(
                pk=self.department.pk,
            ).exists()
        )

    def test_delete_confirmation_does_not_remove_department(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.get(
            self.department_url("delete"),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "includes/delete_confirmation.html",
        )

        self.assertTrue(
            Department.objects.filter(
                pk=self.department.pk,
            ).exists()
        )

    def test_admin_can_delete_unused_inactive_department(self):

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.department_url("delete"),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.assertFalse(
            Department.objects.filter(
                pk=self.department.pk,
            ).exists()
        )

        self.assertContains(
            response,
            "Department deleted successfully.",
        )

    def test_department_with_inactive_major_cannot_be_deleted(self):

        major = self.create_major(is_active=False)

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.department_url("delete"),
            follow=True,
        )

        self.assertContains(
            response,
            "A department with associated majors cannot be deleted.",
        )

        self.assertTrue(
            Department.objects.filter(
                pk=self.department.pk,
            ).exists()
        )

        self.assertTrue(
            Major.objects.filter(pk=major.pk).exists()
        )

    def test_stale_instance_cannot_bypass_deletion_rules(self):

        # Preserve a stale inactive object while changing the
        # current database record back to active.
        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=False,
        )

        self.department.refresh_from_db()

        DepartmentService.set_active(
            actor=self.admin,
            department=self.department,
            is_active=True,
        )

        with self.assertRaises(ConflictError):

            DepartmentService.delete(
                actor=self.admin,
                department=self.department,
            )

        self.assertTrue(
            Department.objects.filter(
                pk=self.department.pk,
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
            (self.create_url, self.department_data()),
            (
                self.department_url("update"),
                self.department_data(),
            ),
            (self.department_url("activate"), {}),
            (self.department_url("deactivate"), {}),
            (self.department_url("delete"), {}),
        )

        for url, data in operations:
            with self.subTest(url=url):

                response = client.post(url, data)

                self.assertEqual(response.status_code, 403)
