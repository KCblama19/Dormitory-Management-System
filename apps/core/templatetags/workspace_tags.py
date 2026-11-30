"""
Template helpers for the authenticated DMS workspace.

I use the existing authorization policies to determine how
the workspace should present itself to the current user.

These helpers control presentation only. Domain views,
policies, and services remain responsible for authorization.
"""
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

from django import template
from django.template import Context

from apps.core.policies.base import BasePolicy
from apps.core.policies import AccommodationPolicy, AcademicPolicy

register = template.Library()


@register.simple_tag(takes_context=True)
def get_workspace_navigation(context: Context) -> dict:
    """
    Prepare role-aware navigation context for the current request.

    I distinguish institutional account types from operational
    staff roles without duplicating the existing policy rules.

    Returns:
        A dictionary containing the workspace identity,
        assigned building, and available navigation sections.
    """
    request = context["request"]
    actor = request.user

    resolver_match = request.resolver_match
    current_view = (
        resolver_match.view_name if resolver_match else ""
    )

    navigation = {
        "role_label": "Limited workspace",
        "building": None,
        "is_overview": current_view == "accounts:dashboard",
        "show_academic_years": False,
        "academic_years_active": current_view.startswith(
            "profiles:academic-year-"
        ),
        "academic_years_current": (
            current_view == "profiles:academic-year-list"
        ),
        "show_universities": AccommodationPolicy.can_view_universities(actor),

        "universities_active": current_view.startswith(
            "university:university-"
        ),

        "universities_current": (
            current_view == "university:university-list"
        ),
        "show_degrees": AcademicPolicy.can_manage_academic_catalog(actor),

        "degrees_active": current_view.startswith(
            "profiles:degree-"
        ),

        "degrees_current": (
            current_view == "profiles:degree-list"
        ),
        
        "show_departments": AcademicPolicy.can_manage_academic_catalog(actor),

        "departments_active": current_view.startswith(
            "profiles:department-"
        ),

        "departments_current": (
            current_view == "profiles:department-list"
        ),
        "show_majors": AcademicPolicy.can_manage_academic_catalog(actor),

        "majors_active": current_view.startswith(
            "profiles:major-"
        ),

        "majors_current": (
            current_view == "profiles:major-list"
        ),
        
        "show_programs": AcademicPolicy.can_manage_academic_catalog(actor),

        "programs_active": current_view.startswith(
            "profiles:program-"
        ),

        "programs_current": (
            current_view == "profiles:program-list"
        ),
                "show_students": BasePolicy.is_global_admin(actor),

        "students_active": current_view.startswith(
            "profiles:student-"
        ),

        "students_current": (
            current_view == "profiles:student-list"
        ),
                "show_my_profile": (
            BasePolicy.is_student_account(actor)
            and getattr(actor, "student", None) is not None
        ),

        "my_profile_current": (
            current_view == "profiles:student-detail"
        ),

        "my_profile_active": current_view in {
            "profiles:student-self",
            "profiles:student-detail",
            "profiles:student-update",
        },
    }

    # I use the existing policies rather than checking Django's
    # is_staff flag, which represents Django admin access.
    if BasePolicy.is_global_admin(actor):
        navigation["role_label"] = "Global administrator"
        navigation["show_academic_years"] = True

    elif BasePolicy.is_building_manager(actor):
        navigation["role_label"] = "Building manager"
        navigation["building"] = BasePolicy.managed_building(actor)

    elif BasePolicy.is_building_staff(actor):
        navigation["role_label"] = "Building staff"
        navigation["building"] = BasePolicy.managed_building(actor)

    elif BasePolicy.is_student_account(actor):
        navigation["role_label"] = "Student"

    return navigation

@register.simple_tag
def get_workspace_date(building=None) -> dict:
    """
    Prepare the current date for the workspace topbar.

    I prefer the assigned building's campus timezone when
    one is available. Otherwise, I use the project's default
    timezone.

    This helper is for presentation only. Assignment and
    booking services remain responsible for calculating
    operational deadlines.

    Args:
        building: The building assigned to the current staff
            member, if applicable.

    Returns:
        A dictionary containing the local date, timezone
        name, and the source of the timezone configuration.
    """
    display_timezone = timezone.get_default_timezone()
    timezone_source = "Project default"

    # Building-level operations should display dates using
    # the local calendar of the associated campus.
    if building is not None:
        campus = getattr(building, "campus", None)
        campus_timezone = getattr(campus, "timezone", None)

        if campus_timezone:
            try:
                display_timezone = ZoneInfo(campus_timezone)
                timezone_source = "Campus timezone"

            except (ZoneInfoNotFoundError, ValueError):
                # I keep the workspace accessible if a campus
                # contains an invalid timezone configuration.
                # The interface identifies the fallback.
                timezone_source = "Project default (fallback)"

    return {
        "date": datetime.now(display_timezone).date(),
        "timezone": str(display_timezone),
        "source": timezone_source,
    }