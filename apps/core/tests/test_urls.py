"""
Regression tests for the project's root URL configuration.

I verify application entry points and routing boundaries here
because these checks span multiple domain applications.
"""

from django.test import SimpleTestCase
from django.urls import resolve, reverse

from apps.assignments.views.views import AssignmentListView
from apps.bookings.views import (
    StaffBookingDetailView,
    StaffBookingPeriodListView,
)


class ProjectURLTests(SimpleTestCase):
    """Verify that important application routes are reachable."""

    def test_assignment_application_is_mounted(self) -> None:
        """
        Verify that the assignment directory is accessible
        through the project's root URL configuration.
        """
        url = reverse("assignments:assignment-list")
        resolved = resolve(url)

        self.assertEqual(resolved.view_name, "assignments:assignment-list")
        self.assertIs(resolved.func.view_class, AssignmentListView)

    def test_booking_period_route_is_not_shadowed(self) -> None:
        """
        Verify that booking periods and individual bookings
        resolve to their respective views.
        """
        # I check the explicit period route to prevent the dynamic
        # booking identifier from intercepting the request.
        period_url = reverse(
            "bookings:staff_booking_period_list",
            kwargs={"building_pk": "1"},
        )

        period_match = resolve(period_url)

        self.assertEqual(
            period_match.view_name,
            "bookings:staff_booking_period_list",
        )
        self.assertIs(
            period_match.func.view_class,
            StaffBookingPeriodListView,
        )

        # I also verify that the ordinary booking detail route
        # remains reachable after changing the URL ordering.
        booking_url = reverse(
            "bookings:staff_booking_detail",
            kwargs={"building_pk": "1", "pk": "123"},
        )

        booking_match = resolve(booking_url)

        self.assertEqual(
            booking_match.view_name,
            "bookings:staff_booking_detail",
        )
        self.assertIs(
            booking_match.func.view_class,
            StaffBookingDetailView,
        )