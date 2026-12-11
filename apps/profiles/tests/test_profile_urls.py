
"""
Regression tests for profile URL configuration.

Verify that every registered profile route can be reversed
and resolved to its intended named URL and view.

These checks help detect conflicting URL paths, missing
route parameters and incorrect view registrations.
"""

from uuid import UUID

from django.test import SimpleTestCase, override_settings
from django.urls import include, path, resolve, reverse

from apps.profiles.urls import urlpatterns as profile_urlpatterns


urlpatterns = [
    path("profiles/", include("apps.profiles.urls")),
]


@override_settings(ROOT_URLCONF=__name__)
class ProfileURLTests(SimpleTestCase):
    """Verify that all profile routes are independently reachable."""

    # Representative values for dynamic URL parameters.
    # Extend this mapping when new parameterized routes are introduced.
    URL_PARAMETER_VALUES = {
        "pk": 1,
        "student_pk": 1,
        "action": "accept",
        "batch_id": UUID("2514eff1-1cd8-497c-b246-b40b13fc37f2"),
        "upload_id": UUID("4d250dec-5fa5-4936-8b6a-5f473da4438f"),
        "kind": "students",
        "file_format": "xlsx",
        "report_type": "summary",
    }

    def get_route_kwargs(self, pattern) -> dict:
        """Build valid keyword arguments for the registered URL pattern."""

        kwargs = {}

        for parameter_name in pattern.pattern.converters:

            # An unrecognized parameter requires an explicit test value.
            # Failing here provides a clearer explanation than allowing
            # reverse() to fail with incomplete keyword arguments.
            self.assertIn(
                parameter_name,
                self.URL_PARAMETER_VALUES,
                msg=(
                    f"No test value configured for URL parameter "
                    f"'{parameter_name}' in route '{pattern.name}'."
                ),
            )

            kwargs[parameter_name] = (
                self.URL_PARAMETER_VALUES[parameter_name]
            )

        return kwargs

    def test_profile_routes_resolve_to_their_intended_views(self) -> None:
        """
        Reverse and resolve every named profile URL.

        Compare the registered route with the resolved route
        to detect paths shadowed by earlier URL patterns.
        """

        for pattern in profile_urlpatterns:

            route_name = f"profiles:{pattern.name}"

            with self.subTest(route=route_name):

                kwargs = self.get_route_kwargs(pattern)

                url = reverse(
                    route_name,
                    kwargs=kwargs,
                )

                resolved = resolve(url)

                # Successful reversal does not guarantee that the
                # incoming request matches the intended URL pattern.
                self.assertEqual(
                    resolved.view_name,
                    route_name,
                )

                # Verify the actual URL callback for both view styles.
                self.assertIs(resolved.func, pattern.callback)

                # Ensure that every supplied route parameter reaches
                # the resolved view with its expected value.
                self.assertEqual(
                    resolved.kwargs,
                    kwargs,
                )
