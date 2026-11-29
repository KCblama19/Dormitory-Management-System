"""
Integration tests for the authenticated workspace.

I verify the complete request and template rendering process
using a real institutional account rather than mocked
navigation context.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


User = get_user_model()


class WorkspaceLayoutTests(TestCase):
    """Verify authenticated workspace access and rendering."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            email="workspace-admin@example.com",
            password="WorkspaceTestPassword123!",
        )

    def test_anonymous_user_is_redirected_to_login(self) -> None:
        """Unauthenticated users cannot access the workspace."""

        dashboard_url = reverse("accounts:dashboard")
        login_url = reverse("accounts:login")

        response = self.client.get(dashboard_url)

        self.assertRedirects(
            response,
            f"{login_url}?next={dashboard_url}",
            fetch_redirect_response=False,
        )

    def test_admin_workspace_renders_successfully(self) -> None:
        """An administrator receives the new authenticated layout."""

        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("accounts:dashboard")
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "accounts/dashboard.html",
        )
        self.assertTemplateUsed(
            response,
            "layouts/workspace.html",
        )
        self.assertTemplateUsed(
            response,
            "includes/sidebar.html",
        )
        self.assertTemplateUsed(
            response,
            "includes/breadcrumbs.html",
        )
        self.assertTemplateUsed(
            response,
            "includes/workspace_date.html",
        )

        self.assertContains(
            response,
            "Global administrator",
        )

        self.assertContains(
            response,
            f'href="{reverse("profiles:academic-year-list")}"',
        )

        # The new workspace must remain independent of the
        # temporary compatibility layout and stylesheet.
        self.assertNotContains(response, "css/legacy.css")