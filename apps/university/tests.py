
"""Integration tests for university configuration."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accommodations.models import Campus
from apps.university.models import University
from apps.university.service import UniversityService


class UniversityManagementTests(TestCase):
    """Verify university operations through the authenticated workspace."""

    PASSWORD = "UniversityTestPassword123!"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            email="university-admin@example.com",
            password=cls.PASSWORD,
        )

        cls.student = User.objects.create_student(
            date_of_birth=date(2003, 6, 15),
            password=cls.PASSWORD,
        )
        cls.student.is_claimed = True
        cls.student.save(update_fields=["is_claimed"])

        cls.staff = User.objects.create_staff(
            date_of_birth=date(1995, 5, 10),
            password=cls.PASSWORD,
        )
        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.university = UniversityService.create_university(
            actor=cls.admin,
            code="TEST",
            name="Test University",
            website="https://example.com",
        )

    def setUp(self) -> None:
        self.list_url = reverse("university:university-list")
        self.create_url = reverse("university:university-create")

    def university_url(self, action: str) -> str:
        """Resolve an operation targeting the test university."""
        return reverse(
            f"university:university-{action}",
            args=[self.university.pk],
        )

    def university_data(self, **overrides) -> dict:
        """Provide valid university configuration fields."""
        return {
            "code": "NEW",
            "name": "New University",
            "website": "https://example.org",
            **overrides,
        }

    def create_campus(self, *, is_active: bool = True) -> Campus:
        """Create a dependent campus for lifecycle regression tests."""
        return Campus.objects.create(
            university=self.university,
            code="MAIN",
            name="Main Campus",
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
            is_active=is_active,
        )

    def test_anonymous_user_is_redirected_to_login(self) -> None:
        response = self.client.get(self.list_url)

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.list_url}",
            fetch_redirect_response=False,
        )

    def test_dialog_get_preserves_policy_and_full_page_route(self) -> None:
        url = self.university_url("update")
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(url, headers={"X-Workspace-Dialog": "1"}).status_code, 403)
        self.client.force_login(self.admin)
        fragment = self.client.get(url, headers={"X-Workspace-Dialog": "1"})
        self.assertTemplateUsed(fragment, "university/form_dialog.html")
        self.assertContains(fragment, self.university.name)
        self.assertContains(fragment, "csrfmiddlewaretoken")
        self.assertTemplateUsed(self.client.get(url), "university/form.html")

    def test_dialog_post_preserves_invalid_fields_and_forms_store_canonical_values(self) -> None:
        self.client.force_login(self.admin)
        url = f"{self.create_url}?dialog=1"
        response = self.client.post(url, self.university_data(name="Bound university", default_timezone="UTC+8"))
        self.assertTemplateUsed(response, "university/form_dialog.html")
        self.assertTrue(response.context["form"].has_error("default_timezone", "invalid_choice"))
        self.assertContains(response, 'value="Bound university"')
        self.assertFalse(University.objects.filter(name="Bound university").exists())

        response = self.client.post(url, self.university_data(default_timezone="Asia/Shanghai"))
        self.assertRedirects(response, self.list_url)
        self.assertEqual(University.objects.get(code="NEW").default_timezone, "Asia/Shanghai")

    def test_stale_delete_dialog_uses_existing_protection(self) -> None:
        self.client.force_login(self.admin)
        self.university.is_active = False
        self.university.save(update_fields=["is_active"])
        url = self.university_url("delete")
        response = self.client.get(url, headers={"X-Workspace-Dialog": "1"})
        self.assertTemplateUsed(response, "university/delete_dialog.html")
        self.assertContains(response, 'type="submit"')
        self.assertTrue(University.objects.filter(pk=self.university.pk).exists())

        self.create_campus(is_active=False)
        response = self.client.post(url, follow=True)
        self.assertContains(response, 'role="alert"')
        self.assertTrue(University.objects.filter(pk=self.university.pk).exists())

    def test_non_admin_accounts_cannot_manage_universities(self) -> None:
        for account in (self.student, self.staff):
            self.client.force_login(account)

            for url in (
                self.list_url,
                self.create_url,
                self.university_url("update"),
            ):
                with self.subTest(
                    account_type=account.account_type,
                    url=url,
                ):
                    self.assertEqual(
                        self.client.get(url).status_code,
                        403,
                    )

            for action in ("activate", "deactivate"):
                with self.subTest(
                    account_type=account.account_type,
                    action=action,
                ):
                    response = self.client.post(
                        self.university_url(action),
                    )
                    self.assertEqual(response.status_code, 403)

            response = self.client.post(
                self.create_url,
                self.university_data(),
            )
            self.assertEqual(response.status_code, 403)

            response = self.client.post(
                self.university_url("update"),
                self.university_data(),
            )
            self.assertEqual(response.status_code, 403)

            self.client.logout()

        self.university.refresh_from_db()

        self.assertTrue(self.university.is_active)
        self.assertEqual(self.university.name, "Test University")
        self.assertEqual(University.objects.count(), 1)

    def test_directory_uses_the_shared_workspace(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )
        self.assertTemplateUsed(
            response,
            "university/list.html",
        )

        self.assertContains(response, self.university.name)
        self.assertContains(response, "dms-table")
        self.assertContains(
            response,
            f'href="{self.create_url}"',
        )

    def test_directory_has_an_empty_state(self) -> None:
        University.objects.all().delete()

        self.client.force_login(self.admin)
        response = self.client.get(self.list_url)

        self.assertContains(response, "No universities yet")
        self.assertTemplateUsed(
            response,
            "includes/empty_state.html",
        )

    def test_create_form_uses_shared_components(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )
        self.assertTemplateUsed(
            response,
            "includes/form_field.html",
        )

        self.assertEqual(
            set(response.context["form"].fields),
            {"code", "name", "website", "default_timezone"},
        )

    def test_admin_can_create_a_university(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.university_data(code=" new "),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        university = University.objects.get(code="NEW")

        self.assertEqual(university.name, "New University")
        self.assertTrue(university.is_active)

        self.assertContains(
            response,
            "University created successfully.",
        )

    def test_duplicate_university_name_is_rejected(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.university_data(name=self.university.name),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "name",
            response.context["form"].errors,
        )
        self.assertEqual(University.objects.count(), 1)

    def test_invalid_website_is_rejected(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.university_data(website="not-a-valid-url"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "website",
            response.context["form"].errors,
        )
        self.assertEqual(University.objects.count(), 1)

    def test_update_form_loads_existing_details(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.get(
            self.university_url("update"),
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertEqual(
            form.initial["name"],
            self.university.name,
        )
        self.assertEqual(
            form.initial["code"],
            self.university.code,
        )

    def test_update_preserves_operational_status(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.university_url("update"),
            self.university_data(
                name="Updated University",
                is_active="",
            ),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.university.refresh_from_db()

        self.assertEqual(
            self.university.name,
            "Updated University",
        )
        self.assertTrue(self.university.is_active)

        self.assertContains(
            response,
            "University updated successfully.",
        )

    def test_status_operations_are_post_only(self) -> None:
        self.client.force_login(self.admin)

        for action in ("activate", "deactivate"):
            with self.subTest(action=action):
                response = self.client.get(
                    self.university_url(action),
                )
                self.assertEqual(response.status_code, 405)

        self.university.refresh_from_db()
        self.assertTrue(self.university.is_active)

    def test_admin_can_deactivate_a_university(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.university_url("deactivate"),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.university.refresh_from_db()
        self.assertFalse(self.university.is_active)

        self.assertContains(
            response,
            "University deactivated successfully.",
        )

    def test_admin_can_activate_a_university(self) -> None:
        UniversityService.deactivate_university(
            actor=self.admin,
            university=self.university,
        )

        self.client.force_login(self.admin)

        response = self.client.post(
            self.university_url("activate"),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.university.refresh_from_db()
        self.assertTrue(self.university.is_active)

    def test_active_campuses_prevent_deactivation(self) -> None:
        self.create_campus()

        self.client.force_login(self.admin)

        response = self.client.post(
            self.university_url("deactivate"),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.university.refresh_from_db()
        self.assertTrue(self.university.is_active)

        self.assertContains(
            response,
            "University cannot be deactivated",
        )

    def test_directory_hides_invalid_deactivation_action(self) -> None:
        self.create_campus()

        self.client.force_login(self.admin)
        response = self.client.get(self.list_url)

        self.assertNotContains(
            response,
            f'action="{self.university_url("deactivate")}"',
        )

        self.assertContains(
            response,
            "Active campuses exist",
        )

        university = response.context["universities"][0]

        self.assertEqual(university.campus_count, 1)
        self.assertEqual(university.active_campus_count, 1)

    def test_inactive_campuses_do_not_prevent_deactivation(self) -> None:
        self.create_campus(is_active=False)

        self.client.force_login(self.admin)

        response = self.client.post(
            self.university_url("deactivate"),
        )

        self.assertRedirects(response, self.list_url)

        self.university.refresh_from_db()
        self.assertFalse(self.university.is_active)

    def test_management_posts_require_csrf(self) -> None:
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operations = (
            (self.create_url, self.university_data()),
            (
                self.university_url("update"),
                self.university_data(),
            ),
            (self.university_url("activate"), {}),
            (self.university_url("deactivate"), {}),
        )

        for url, data in operations:
            with self.subTest(url=url):
                response = client.post(url, data)

                self.assertEqual(response.status_code, 403)

        self.university.refresh_from_db()

        self.assertTrue(self.university.is_active)
        self.assertEqual(self.university.name, "Test University")
        self.assertEqual(University.objects.count(), 1)
