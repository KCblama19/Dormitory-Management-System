
"""Integration tests for the academic degree directory and lifecycle."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import PermissionDenied
from apps.profiles.academic_catalog.degree_service import DegreeService
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program


class DegreeManagementTests(TestCase):
    """Verify academic qualifications through production URLs."""

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            email="degree-admin@example.com",
            password="DegreeTestPassword123!",
        )

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1995, 5, 10),
        )

        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.degree = DegreeService.create(
            actor=cls.admin,
            code="BSC",
            name="Bachelor of Science",
            academic_level=Degree.AcademicLevel.UNDERGRADUATE,
            duration_years=4,
        )

    def setUp(self):
        self.list_url = reverse("profiles:degree-list")
        self.create_url = reverse("profiles:degree-create")

    def degree_url(self, action):
        return reverse(
            f"profiles:degree-{action}",
            args=[self.degree.pk],
        )

    def degree_data(self, **overrides):
        return {
            "code": "MSC",
            "name": "Master of Science",
            "academic_level": Degree.AcademicLevel.POSTGRADUATE,
            "duration_years": 3,
            **overrides,
        }

    def test_admin_can_render_degree_directory(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )

        self.assertContains(response, self.degree.name)
        self.assertContains(response, "Add degree")

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.list_url)

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.list_url}",
            fetch_redirect_response=False,
        )

    def test_staff_cannot_manage_degrees(self):
        self.client.force_login(self.staff)

        for url in (
            self.list_url,
            self.create_url,
            self.degree_url("update"),
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.get(url).status_code,
                    403,
                )

        operations = (
            (self.create_url, self.degree_data()),
            (self.degree_url("update"), self.degree_data()),
            (self.degree_url("activate"), {}),
            (self.degree_url("deactivate"), {}),
            (self.degree_url("delete"), {}),
        )

        for url, data in operations:
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.post(url, data).status_code,
                    403,
                )

        self.degree.refresh_from_db()

        self.assertEqual(self.degree.code, "BSC")
        self.assertTrue(self.degree.is_active)
        self.assertEqual(Degree.objects.count(), 1)

    def test_service_independently_enforces_permission(self):
        with self.assertRaises(PermissionDenied):

            DegreeService.create(
                actor=self.staff,
                code="MSC",
                name="Master of Science",
                academic_level=Degree.AcademicLevel.POSTGRADUATE,
            )

    def test_search_by_name_and_code(self):
        self.client.force_login(self.admin)

        for term in ("bachelor", "bsc"):

            response = self.client.get(
                self.list_url,
                {"q": term},
            )

            self.assertContains(
                response,
                self.degree.name,
            )

        response = self.client.get(
            self.list_url,
            {"q": "nonexistent"},
        )

        self.assertContains(
            response,
            "No matching degrees",
        )

    def test_empty_directory(self):
        Degree.objects.all().delete()

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertContains(response, "No degrees yet")

    def test_create_form_excludes_operational_status(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.create_url)

        self.assertEqual(
            set(response.context["form"].fields),
            {
                "code",
                "name",
                "academic_level",
                "duration_years",
            },
        )

    def test_admin_can_create_degree(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.degree_data(),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        degree = Degree.objects.get(code="MSC")

        self.assertTrue(degree.is_active)
        self.assertEqual(degree.duration_years, 3)

        self.assertContains(
            response,
            "Degree created successfully.",
        )

    def test_duration_is_optional(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.degree_data(duration_years=""),
        )

        self.assertRedirects(response, self.list_url)

        degree = Degree.objects.get(code="MSC")

        self.assertIsNone(degree.duration_years)

    def test_duplicate_code_is_rejected(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.degree_data(code=self.degree.code),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "code",
            response.context["form"].errors,
        )

        self.assertEqual(Degree.objects.count(), 1)

    def test_update_preserves_status(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.degree_url("update"),
            self.degree_data(
                code="BSC",
                name="Bachelor of Science Revised",
                academic_level=Degree.AcademicLevel.UNDERGRADUATE,
                duration_years=5,
                is_active="",
            ),
        )

        self.assertRedirects(response, self.list_url)

        self.degree.refresh_from_db()

        self.assertEqual(self.degree.duration_years, 5)
        self.assertTrue(self.degree.is_active)

    def test_status_operations_are_post_only(self):
        self.client.force_login(self.admin)

        for action in ("activate", "deactivate"):

            response = self.client.get(
                self.degree_url(action)
            )

            self.assertEqual(response.status_code, 405)

    def test_status_operations(self):
        self.client.force_login(self.admin)

        for action, expected_status in (
            ("deactivate", False),
            ("activate", True),
        ):

            response = self.client.post(
                self.degree_url(action),
            )

            self.assertRedirects(response, self.list_url)

            self.degree.refresh_from_db()

            self.assertEqual(
                self.degree.is_active,
                expected_status,
            )

    def test_deactivation_preserves_program_but_blocks_new_enrollment(self):
        department = Department.objects.create(
            code="CS",
            name="Computer Science",
        )

        major = Major.objects.create(
            code="CS",
            name="Computer Science",
            department=department,
        )

        program = Program.objects.create(
            code="BSC-CS",
            name="Computer Science",
            program_type=Program.ProgramType.DEGREE,
            instruction_language=Program.InstructionLanguage.ENGLISH,
            degree=self.degree,
            major=major,
        )

        self.assertTrue(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

        DegreeService.set_active(
            actor=self.admin,
            degree=self.degree,
            is_active=False,
        )

        program.refresh_from_db()

        self.assertTrue(program.is_active)

        self.assertFalse(
            Program.objects.available_for_enrollment()
            .filter(pk=program.pk)
            .exists()
        )

    def test_management_posts_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operations = (
            (self.create_url, self.degree_data()),
            (self.degree_url("update"), self.degree_data()),
            (self.degree_url("activate"), {}),
            (self.degree_url("deactivate"), {}),
        )

        for url, data in operations:

            with self.subTest(url=url):

                response = client.post(url, data)

                self.assertEqual(response.status_code, 403)
