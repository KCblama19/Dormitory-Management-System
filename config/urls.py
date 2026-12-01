"""
Root URL configuration for the Dormitory Management System.

I keep application-specific routes within their respective
applications and use this configuration to expose their entry points.
"""

from django.contrib import admin
from django.urls import include, path

from .views import LandingPageView


urlpatterns = [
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

    # Django administration
    path("admin/", admin.site.urls),
]