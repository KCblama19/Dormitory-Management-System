"""
Root URL configuration for the Dormitory Management System.

I keep application-specific routes within their respective
applications and use this configuration to expose their entry points.
"""

from django.contrib import admin
from django.urls import include, path

from .health import liveness, readiness
from .views import LandingPageView


urlpatterns = [
    path("health/live/", liveness, name="health-live"),
    path("health/ready/", readiness, name="health-ready"),
    # Public entry point
    path("", LandingPageView.as_view(), name="landing_page"),

    # Authentication and account management
    path("accounts/", include("apps.accounts.urls")),

    # Student, staff, and academic administration
    path("profiles/", include("apps.profiles.urls")),
    
    # Institutional configuration
    path("university/", include("apps.university.urls")),

    # Physical accommodation inventory
    path("accommodation/", include("apps.accommodations.urls")),

    # Allocation and accommodation lifecycle management
    path("assignments/", include("apps.assignments.urls")),

    # Student bookings and roommate management
    path("bookings/", include("apps.bookings.urls")),

    path("notifications/", include("apps.notifications.urls")),

    path("audit/", include("apps.core.audit.urls")),
    path("reports/", include("apps.reports.urls")),

    # Django administration
    path("admin/", admin.site.urls),
]
