from datetime import date
from types import SimpleNamespace

from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, ValidationError
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.services.academic_year_service import (
    AcademicYearService,
)

def actor(account_type: str) -> SimpleNamespace:
    """Supply the account attributes used by the project's authorization policy."""
    return SimpleNamespace(
        is_authenticated=True,
        is_active=True,
        accountStatus="ACTIVE",
        account_type=account_type,
    )


class AcademicYearServiceTests(TestCase):
    def setUp(self) -> None:
        self.admin = actor("ADMIN")
        self.previous = AcademicYearService.create(
            actor=self.admin,
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_current=True,
        )
        self.next_year = AcademicYearService.create(
            actor=self.admin,
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
        )

    def test_switch_clears_previous_current_year(self) -> None:
        AcademicYearService.set_current(actor=self.admin, academic_year=self.next_year)

        self.assertEqual(AcademicYear.objects.current().get().pk, self.next_year.pk)
        self.previous.refresh_from_db()
        self.assertFalse(self.previous.is_current)

    def test_stale_object_cannot_deactivate_the_current_year(self) -> None:
        AcademicYearService.set_current(actor=self.admin, academic_year=self.next_year)

        with self.assertRaises(ConflictError):
            AcademicYearService.deactivate(actor=self.admin, academic_year=self.next_year)

        self.next_year.refresh_from_db()
        self.assertTrue(self.next_year.is_current)
        self.assertTrue(self.next_year.is_active)

    def test_inactive_year_cannot_replace_the_current_year(self) -> None:
        AcademicYearService.deactivate(actor=self.admin, academic_year=self.next_year)

        with self.assertRaises(ValidationError):
            AcademicYearService.set_current(actor=self.admin, academic_year=self.next_year)

        self.assertEqual(AcademicYear.objects.current().get().pk, self.previous.pk)

    def test_create_inactive_current_year_rolls_back_creation(self) -> None:
        with self.assertRaises(ValidationError):
            AcademicYearService.create(
                actor=self.admin,
                name="2027/2028",
                start_date=date(2027, 9, 1),
                end_date=date(2028, 8, 31),
                is_active=False,
                is_current=True,
            )

        self.assertFalse(AcademicYear.objects.filter(name="2027/2028").exists())
        self.assertEqual(AcademicYear.objects.current().get().pk, self.previous.pk)



class AcademicYearViewTests(TestCase):
    """
    Verify academic year workflows through the production URLs,
    authentication backend, forms, templates and domain service.
    """

    PASSWORD = "AcademicYearTestPassword123!"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            email="academic-admin@example.com",
            password=cls.PASSWORD,
        )

        # Claimed non-admin accounts are sufficient for testing
        # the academic policy, which denies access by account type.
        cls.staff = User.objects.create_staff(
            date_of_birth=date(1995, 5, 10),
            password=cls.PASSWORD,
        )
        cls.staff.is_claimed = True
        cls.staff.save(update_fields=["is_claimed"])

        cls.student = User.objects.create_student(
            date_of_birth=date(2003, 6, 15),
            password=cls.PASSWORD,
        )
        cls.student.is_claimed = True
        cls.student.save(update_fields=["is_claimed"])

        cls.current_year = AcademicYearService.create(
            actor=cls.admin,
            name="2025/2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 8, 31),
            is_current=True,
        )

        cls.year = AcademicYearService.create(
            actor=cls.admin,
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
        )

        cls.inactive_year = AcademicYearService.create(
            actor=cls.admin,
            name="2024/2025",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 8, 31),
            is_active=False,
        )

    def setUp(self) -> None:
        self.list_url = reverse(
            "profiles:academic-year-list"
        )
        self.create_url = reverse(
            "profiles:academic-year-create"
        )

    def year_url(
        self,
        action: str,
        year: AcademicYear,
    ) -> str:
        """Resolve a named operation for an academic year."""
        return reverse(
            f"profiles:academic-year-{action}",
            args=[year.pk],
        )

    def year_data(self, **overrides) -> dict:
        """Prepare valid calendar details for form submissions."""
        return {
            "name": "2027/2028",
            "start_date": "2027-09-01",
            "end_date": "2028-08-31",
            **overrides,
        }

    # ---------------------------------------------------------
    # ACCESS CONTROL
    # ---------------------------------------------------------

    def test_anonymous_list_redirects_to_login(self) -> None:
        response = self.client.get(self.list_url)

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={self.list_url}",
            fetch_redirect_response=False,
        )

    def test_non_admins_cannot_access_management_pages(self) -> None:
        urls = (
            self.list_url,
            self.create_url,
            self.year_url("update", self.year),
        )

        for account in (self.staff, self.student):
            self.client.force_login(account)

            for url in urls:
                with self.subTest(
                    account_type=account.account_type,
                    url=url,
                ):
                    response = self.client.get(url)

                    self.assertEqual(response.status_code, 403)

            self.client.logout()

    def test_non_admins_cannot_submit_management_operations(self) -> None:
        operations = (
            (self.create_url, self.year_data()),
            (
                self.year_url("update", self.year),
                self.year_data(),
            ),
            (self.year_url("set-current", self.year), {}),
            (self.year_url("deactivate", self.year), {}),
            (
                self.year_url("activate", self.inactive_year),
                {},
            ),
        )

        for account in (self.staff, self.student):
            self.client.force_login(account)

            for url, data in operations:
                with self.subTest(
                    account_type=account.account_type,
                    url=url,
                ):
                    response = self.client.post(url, data)

                    self.assertEqual(response.status_code, 403)

            self.client.logout()

        self.year.refresh_from_db()
        self.inactive_year.refresh_from_db()

        self.assertEqual(self.year.name, "2026/2027")
        self.assertTrue(self.year.is_active)
        self.assertFalse(self.year.is_current)
        self.assertFalse(self.inactive_year.is_active)

        self.assertEqual(AcademicYear.objects.count(), 3)

    # ---------------------------------------------------------
    # DIRECTORY AND PRESENTATION
    # ---------------------------------------------------------

    def test_admin_can_render_the_academic_year_list(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "profiles/academic_year/list.html",
        )
        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )
        self.assertTemplateUsed(
            response,
            "includes/status.html",
        )

        self.assertContains(response, self.current_year.name)
        self.assertContains(response, self.year.name)
        self.assertContains(response, self.inactive_year.name)

        self.assertContains(response, "dms-table")
        self.assertContains(response, "Add academic year")

        self.assertContains(response, 'data-tone="info"')
        self.assertContains(response, 'data-tone="success"')
        self.assertContains(response, 'data-tone="neutral"')

    def test_list_displays_only_relevant_status_actions(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        # An active non-current year can become current
        # or be deactivated.
        self.assertContains(
            response,
            f'action="{self.year_url("set-current", self.year)}"',
        )
        self.assertContains(
            response,
            f'action="{self.year_url("deactivate", self.year)}"',
        )

        # An inactive year can be activated, but cannot
        # become current directly.
        self.assertContains(
            response,
            f'action="{self.year_url("activate", self.inactive_year)}"',
        )
        self.assertNotContains(
            response,
            f'action="{self.year_url("set-current", self.inactive_year)}"',
        )

        # The current year cannot be deactivated.
        self.assertNotContains(
            response,
            f'action="{self.year_url("deactivate", self.current_year)}"',
        )

    def test_empty_directory_displays_the_creation_action(self) -> None:
        AcademicYear.objects.all().delete()

        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "includes/empty_state.html",
        )

        self.assertContains(
            response,
            "No academic years yet",
        )
        self.assertContains(
            response,
            f'href="{self.create_url}"',
        )

    # ---------------------------------------------------------
    # CREATE AND UPDATE
    # ---------------------------------------------------------

    def test_create_form_uses_shared_workspace_components(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )
        self.assertTemplateUsed(
            response,
            "profiles/academic_year/form.html",
        )
        self.assertTemplateUsed(
            response,
            "includes/form_field.html",
        )

        form = response.context["form"]

        self.assertEqual(
            set(form.fields),
            {"name", "start_date", "end_date"},
        )

    def test_admin_can_create_an_academic_year(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.year_data(),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        year = AcademicYear.objects.get(name="2027/2028")

        self.assertTrue(year.is_active)
        self.assertFalse(year.is_current)

        self.assertEqual(year.start_date, date(2027, 9, 1))
        self.assertEqual(year.end_date, date(2028, 8, 31))

        self.assertContains(
            response,
            "Academic year created successfully.",
        )

    def test_missing_dates_are_reported_by_the_form(self) -> None:
        self.client.force_login(self.admin)

        data = self.year_data()
        del data["start_date"]

        response = self.client.post(
            self.create_url,
            data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "start_date",
            response.context["form"].errors,
        )

        self.assertFalse(
            AcademicYear.objects.filter(
                name="2027/2028"
            ).exists()
        )

    def test_invalid_date_range_is_rejected(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.year_data(end_date="2027-08-31"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "end_date",
            response.context["form"].errors,
        )

        self.assertFalse(
            AcademicYear.objects.filter(
                name="2027/2028"
            ).exists()
        )

    def test_duplicate_academic_year_name_is_rejected(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            self.year_data(name=self.year.name),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "name",
            response.context["form"].errors,
        )

        self.assertEqual(
            AcademicYear.objects.filter(
                name=self.year.name
            ).count(),
            1,
        )

    def test_edit_form_loads_existing_calendar_details(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.get(
            self.year_url("update", self.year)
        )

        self.assertEqual(response.status_code, 200)

        form = response.context["form"]

        self.assertEqual(
            form.initial["name"],
            self.year.name,
        )
        self.assertEqual(
            form.initial["start_date"],
            self.year.start_date,
        )
        self.assertEqual(
            form.initial["end_date"],
            self.year.end_date,
        )

    def test_edit_form_preserves_status_fields(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.year_url("update", self.year),
            self.year_data(
                name="2026/2027 revised",
                start_date="2026-09-07",
                end_date="2027-08-31",

                # Unexpected lifecycle fields must not be
                # accepted by the calendar details form.
                is_active="",
                is_current="on",
            ),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.year.refresh_from_db()

        self.assertEqual(
            self.year.name,
            "2026/2027 revised",
        )
        self.assertEqual(
            self.year.start_date,
            date(2026, 9, 7),
        )

        self.assertTrue(self.year.is_active)
        self.assertFalse(self.year.is_current)

        self.assertContains(
            response,
            "Academic year updated successfully.",
        )

    # ---------------------------------------------------------
    # STATUS OPERATIONS
    # ---------------------------------------------------------

    def test_status_operations_reject_get_requests(self) -> None:
        self.client.force_login(self.admin)

        operations = (
            ("activate", self.inactive_year),
            ("deactivate", self.year),
            ("set-current", self.year),
        )

        for action, year in operations:
            with self.subTest(action=action):
                response = self.client.get(
                    self.year_url(action, year)
                )

                self.assertEqual(response.status_code, 405)

        self.year.refresh_from_db()
        self.inactive_year.refresh_from_db()

        self.assertTrue(self.year.is_active)
        self.assertFalse(self.year.is_current)
        self.assertFalse(self.inactive_year.is_active)

    def test_admin_can_activate_an_inactive_year(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.year_url("activate", self.inactive_year),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.inactive_year.refresh_from_db()

        self.assertTrue(self.inactive_year.is_active)
        self.assertFalse(self.inactive_year.is_current)

        self.assertContains(
            response,
            "Academic year activated.",
        )

    def test_admin_can_deactivate_a_non_current_year(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.year_url("deactivate", self.year),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.year.refresh_from_db()

        self.assertFalse(self.year.is_active)

        self.assertContains(
            response,
            "Academic year deactivated.",
        )

    def test_admin_can_switch_the_current_year(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.year_url("set-current", self.year),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.year.refresh_from_db()
        self.current_year.refresh_from_db()

        self.assertTrue(self.year.is_current)
        self.assertFalse(self.current_year.is_current)

        self.assertEqual(
            AcademicYear.objects.filter(
                is_current=True
            ).count(),
            1,
        )

        self.assertContains(
            response,
            "Current academic year updated.",
        )

    def test_current_year_cannot_be_deactivated(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.year_url("deactivate", self.current_year),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.current_year.refresh_from_db()

        self.assertTrue(self.current_year.is_current)
        self.assertTrue(self.current_year.is_active)

        self.assertContains(
            response,
            "The current academic year cannot be deactivated.",
        )

    def test_inactive_year_cannot_become_current(self) -> None:
        self.client.force_login(self.admin)

        response = self.client.post(
            self.year_url("set-current", self.inactive_year),
            follow=True,
        )

        self.assertRedirects(response, self.list_url)

        self.inactive_year.refresh_from_db()
        self.current_year.refresh_from_db()

        self.assertFalse(self.inactive_year.is_current)
        self.assertTrue(self.current_year.is_current)

        self.assertContains(
            response,
            "Only an active academic year can become current.",
        )

    # ---------------------------------------------------------
    # HTTP SECURITY
    # ---------------------------------------------------------

    def test_management_posts_require_csrf_protection(self) -> None:
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)

        operations = (
            (self.create_url, self.year_data()),
            (
                self.year_url("update", self.year),
                self.year_data(),
            ),
            (self.year_url("activate", self.inactive_year), {}),
            (self.year_url("deactivate", self.year), {}),
            (self.year_url("set-current", self.year), {}),
        )

        for url, data in operations:
            with self.subTest(url=url):
                response = client.post(url, data)

                self.assertEqual(response.status_code, 403)

        self.year.refresh_from_db()
        self.inactive_year.refresh_from_db()

        self.assertEqual(AcademicYear.objects.count(), 3)
        self.assertTrue(self.year.is_active)
        self.assertFalse(self.year.is_current)
        self.assertFalse(self.inactive_year.is_active)
