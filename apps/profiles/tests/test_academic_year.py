from datetime import date
from types import SimpleNamespace

from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.test import RequestFactory, TestCase, override_settings
from django.urls import include, path, resolve, reverse

from apps.core.exceptions import ConflictError, ValidationError
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.services.academic_year_service import AcademicYearService

urlpatterns = [path("profiles/", include("apps.profiles.urls"))]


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


@override_settings(ROOT_URLCONF=__name__, LOGIN_URL="/accounts/login/")
class AcademicYearViewTests(TestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()
        self.admin = actor("ADMIN")
        self.year = AcademicYearService.create(
            actor=self.admin,
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 8, 31),
        )

    def test_anonymous_list_redirects_to_login(self) -> None:
        url = reverse("profiles:academic-year-list")
        request = self.factory.get(url)
        request.user = AnonymousUser()

        response = resolve(url).func(request)

        self.assertRedirects(
            response,
            f"/accounts/login/?next={url}",
            fetch_redirect_response=False,
        )

    def test_staff_cannot_view_the_academic_year_list(self) -> None:
        url = reverse("profiles:academic-year-list")
        request = self.factory.get(url)
        request.user = actor("STAFF")

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request)

    def test_staff_cannot_set_the_current_year(self) -> None:
        url = reverse("profiles:academic-year-set-current", args=[self.year.pk])
        request = self.factory.post(url)
        request.user = actor("STAFF")

        with self.assertRaises(HttpPermissionDenied):
            resolve(url).func(request, pk=self.year.pk)

        self.year.refresh_from_db()
        self.assertFalse(self.year.is_current)

    def test_admin_can_render_the_academic_year_list(self) -> None:
        url = reverse("profiles:academic-year-list")
        request = self.factory.get(url)
        request.user = self.admin

        response = resolve(url).func(request).render()

        self.assertContains(response, self.year.name)

    def test_missing_dates_are_reported_by_the_form(self) -> None:
        url = reverse("profiles:academic-year-create")
        request = self.factory.post(url, {"name": "2027/2028", "end_date": "2028-08-31"})
        request.user = self.admin

        response = resolve(url).func(request)

        self.assertIn("start_date", response.context_data["form"].errors)
        self.assertFalse(AcademicYear.objects.filter(name="2027/2028").exists())

    def test_edit_form_preserves_status_fields(self) -> None:
        url = reverse("profiles:academic-year-update", args=[self.year.pk])
        request = self.factory.post(
            url,
            {
                "name": "2026/2027 revised",
                "start_date": "2026-09-07",
                "end_date": "2027-08-31",
                "is_active": "",
                "is_current": "on",
            },
        )
        request.user = self.admin

        response = resolve(url).func(request, pk=self.year.pk)

        self.assertEqual(response.status_code, 302)
        self.year.refresh_from_db()
        self.assertEqual(self.year.start_date, date(2026, 9, 7))
        self.assertTrue(self.year.is_active)
        self.assertFalse(self.year.is_current)

    def test_status_action_rejects_get_and_accepts_admin_post(self) -> None:
        url = reverse("profiles:academic-year-set-current", args=[self.year.pk])
        view = resolve(url).func
        request = self.factory.get(url)
        request.user = self.admin

        self.assertEqual(view(request, pk=self.year.pk).status_code, 405)
        self.year.refresh_from_db()
        self.assertFalse(self.year.is_current)

        request = self.factory.post(url)
        request.user = self.admin
        request._messages = CookieStorage(request)

        response = view(request, pk=self.year.pk)

        self.assertRedirects(
            response, reverse("profiles:academic-year-list"), fetch_redirect_response=False
        )
        self.year.refresh_from_db()
        self.assertTrue(self.year.is_current)
