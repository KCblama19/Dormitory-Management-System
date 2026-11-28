"""
Regression tests for profile URL configuration.

I verify that every registered profile route resolves back
to its intended named URL and view.

This prevents different resources from accidentally sharing
the same URL path.
"""

from django.test import SimpleTestCase, override_settings
from django.urls import include, path, resolve, reverse

from apps.profiles.urls import urlpatterns as profile_urlpatterns


urlpatterns = [
    path("profiles/", include("apps.profiles.urls")),
]


@override_settings(ROOT_URLCONF=__name__)
class ProfileURLTests(SimpleTestCase):
    """Verify that all profile routes are independently reachable."""

    def test_profile_routes_resolve_to_their_intended_views(self) -> None:
        """
        Reverse and resolve every named profile URL.

        I compare the original route with the resolved route
        to detect paths that are shadowed by an earlier pattern.
        """
        for pattern in profile_urlpatterns:
            route_name = f"profiles:{pattern.name}"

            # The current profile detail and operation routes
            # use an integer primary key to identify their target.
            kwargs = (
                {"pk": 1}
                if "pk" in pattern.pattern.converters
                else {}
            )

            with self.subTest(route=route_name):
                url = reverse(route_name, kwargs=kwargs)
                resolved = resolve(url)

                # I check the route name because reverse() alone
                # cannot detect conflicting incoming URL patterns.
                self.assertEqual(
                    resolved.view_name,
                    route_name,
                )

                # I also verify that Django dispatches the request
                # to the class-based view registered for this route.
                self.assertIs(
                    resolved.func.view_class,
                    pattern.callback.view_class,
                )