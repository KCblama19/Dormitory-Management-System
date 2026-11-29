"""
Regression tests for the public housing portal.

I verify that the landing page uses the new public layout
and exposes valid entry points into the account workflows.
"""

from django.test import SimpleTestCase
from django.urls import reverse


class PublicLayoutTests(SimpleTestCase):
    """Verify the public landing page and its navigation."""

    def test_landing_page_uses_public_layout(self) -> None:
        """The landing page renders with functional account links."""
        response = self.client.get(reverse("landing_page"))

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(response, "landing_page.html")
        self.assertTemplateUsed(response, "layouts/public.html")
        self.assertTemplateUsed(response, "base.html")

        self.assertContains(
            response,
            f'href="{reverse("accounts:login")}"',
        )

        self.assertContains(
            response,
            f'href="{reverse("accounts:verify-credentials")}"',
        )

        # The migrated landing page must not depend on
        # the temporary compatibility stylesheet.
        self.assertNotContains(response, "css/legacy.css")