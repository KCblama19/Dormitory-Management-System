"""
Template helpers for the authenticated DMS workspace.

I use the existing authorization policies to determine how
the workspace should present itself to the current user.

These helpers control presentation only. Domain views,
policies, and services remain responsible for authorization.
"""
from datetime import datetime, timezone as datetime_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

from django import template
from django.template import Context
from django.urls import reverse

from apps.core.policies.base import BasePolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.core.timezones import compact_utc_offset
from apps.core.policies import (
    AccommodationPolicy,
    AcademicPolicy,
    StaffPolicy,
)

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
    
    staff_profile = StaffPolicy.staff_profile(actor)

    own_staff_detail = (
        staff_profile is not None
        and current_view == "profiles:staff-detail"
        and resolver_match is not None
        and resolver_match.kwargs.get("pk")
        == getattr(staff_profile, "pk", None)
    )

    staff_self_route = current_view == "profiles:staff-self"

    admin = AccommodationPolicy.is_global_admin(actor)
    assigned_building = AccommodationPolicy.managed_building(actor)
    accommodation_links = []

    if admin:
        accommodation_links.extend([
            ("Campuses", "campus-list", "campus-", "bi-buildings", ()),
            ("Buildings", "building-list", "building-", "bi-building", ()),
        ])
    elif AccommodationPolicy.can_view_building(actor, assigned_building):
        accommodation_links.append((
            "My building", "building-detail", "building-", "bi-building", (assigned_building.pk,),
        ))

    if accommodation_links:
        accommodation_links.extend([
            ("Floors", "floor-list", "floor-", "bi-layers", ()),
            ("Rooms", "room-list", "room-", "bi-door-closed", ()),
            ("Beds", "bed-list", "bed-", "bi-inboxes", ()),
        ])

    if AccommodationPolicy.can_view_bed_configurations(actor):
        accommodation_links.append((
            "Bed configurations", "bed-configuration-list", "bed-configuration-", "bi-sliders", (),
        ))

    accommodation = []
    for label, route, prefix, icon, args in accommodation_links:
        name = f"accommodation:{route}"
        accommodation.append({
            "label": label,
            "url": reverse(name, args=args),
            "icon": icon,
            "active": current_view.startswith(f"accommodation:{prefix}"),
            "current": current_view == name,
        })

    inventory = accommodation.copy()

    if admin or AccommodationPolicy.can_view_building(actor, assigned_building):
        accommodation.append({
            "label": "Allocations",
            "url": reverse("assignments:allocation-request-list"),
            "icon": "bi-diagram-3",
            "active": current_view.startswith("assignments:") and "allocation" in current_view,
            "current": current_view == "assignments:allocation-request-list",
        })
        assignment_label = "Assignments"
    elif BasePolicy.is_student_account(actor) and getattr(actor, "student", None):
        assignment_label = "My accommodation"
    else:
        assignment_label = ""
    if assignment_label:
        accommodation.append({
            "label": assignment_label,
            "url": reverse("assignments:assignment-list"),
            "icon": "bi-journal-check",
            "active": current_view.startswith("assignments:assignment-"),
            "current": current_view == "assignments:assignment-list",
        })
    if AssignmentPolicy.can_access_reception(actor):
        accommodation.append({
            "label": "Reception",
            "url": reverse("assignments:reception"),
            "icon": "bi-door-open",
            "active": current_view == "assignments:reception",
            "current": current_view == "assignments:reception",
        })

    if admin:
        booking_route, args = "staff_booking_entry", ()
    elif BookingPolicy.works_in_building(actor, assigned_building):
        booking_route, args = "staff_booking_queue", (assigned_building.pk,)
    elif BookingPolicy.is_student_account(actor) and getattr(actor, "student", None):
        booking_route, args = "student_booking_list", ()
    else:
        booking_route, args = None, ()

    if booking_route:
        prefix = "staff_booking_" if booking_route.startswith("staff") else "student_"
        accommodation.append({
            "label": "Bookings",
            "url": reverse(f"bookings:{booking_route}", args=args),
            "icon": "bi-calendar-check",
            "active": (
                current_view.startswith(f"bookings:{prefix}")
                and "roommate_group" not in current_view
            ),
            "current": current_view == f"bookings:{booking_route}",
        })

    navigation = {
        "inventory": inventory,
        "operations": accommodation[len(inventory):],
        "accommodation": accommodation,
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
        "imports_active": current_view.startswith("profiles:import-"),

        "students_active": (
            current_view.startswith("profiles:student-")
            and current_view not in {
                "profiles:student-enrollment-create",
                "profiles:student-campus-assignment-create",
            }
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
        "roommate_groups_current": (
            current_view == "bookings:student_roommate_group_list"
        ),
        "roommate_groups_active": current_view.startswith(
            "bookings:student_roommate_group_"
        ),
        "show_staff": StaffPolicy.can_view_staff(actor),

        "staff_active": (
            current_view.startswith("profiles:staff-")
            and not own_staff_detail
            and not staff_self_route
        ),
        "staff_current": (
            current_view == "profiles:staff-list"
        ),
        "show_my_staff_profile": staff_profile is not None,

        "my_staff_profile_current": own_staff_detail,

        "my_staff_profile_active": staff_self_route or own_staff_detail,
        
        "show_enrollments": (
            AcademicPolicy.can_view_enrollment(actor)
        ),

        "enrollments_current": (
            current_view == "profiles:enrollment-list"
        ),

        "enrollments_active": (
            current_view.startswith("profiles:enrollment-")
            or current_view == "profiles:student-enrollment-create"
        ),
        
        "show_campus_placements": (
            AcademicPolicy.can_view_campus_assignment(actor)
        ),

        "campus_placements_current": (
            current_view == "profiles:campus-assignment-list"
        ),

        "campus_placements_active": (
            current_view.startswith("profiles:campus-assignment-")
            or current_view
            == "profiles:student-campus-assignment-create"
        ),
        
    }

    # I use the existing policies rather than checking Django's
    # is_staff flag, which represents Django admin access.
    if BasePolicy.is_global_admin(actor):
        navigation["role_label"] = "Global administrator"
        navigation["show_academic_years"] = True

    elif assigned_building and BasePolicy.is_building_manager(actor):
        navigation["role_label"] = "Building manager"
        navigation["building"] = BasePolicy.managed_building(actor)
        navigation["display_name"] = getattr(staff_profile, "full_name", "")

    elif assigned_building and BasePolicy.is_building_staff(actor):
        navigation["role_label"] = "Building staff"
        navigation["building"] = BasePolicy.managed_building(actor)
        navigation["display_name"] = getattr(staff_profile, "full_name", "")

    elif BasePolicy.is_student_account(actor) and getattr(actor, "student", None):
        navigation["role_label"] = "Student"
        navigation["display_name"] = getattr(actor.student, "full_name", "")
        navigation["student_campus"] = getattr(actor.student, "current_campus", None)

    return navigation


@register.simple_tag(takes_context=True)
def get_workspace_scope_date(context: Context, navigation: dict) -> dict:
    """Choose the page's campus before falling back to the actor's workspace."""
    campus = context.get("workspace_campus") or context.get("campus")
    if not hasattr(campus, "timezone"):
        campus = None
    building = context.get("building") or navigation["building"]
    return get_workspace_date(building, campus, navigation.get("student_campus"))


@register.simple_tag
def get_workspace_date(building=None, campus=None, student_campus=None) -> dict:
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
    if not campus and building is not None:
        campus = getattr(building, "campus", None)
    campus = campus or student_campus

    if campus is not None:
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

    now = datetime.now(display_timezone)
    return {
        "date": now.date(),
        "timezone": str(display_timezone),
        "offset": compact_utc_offset(display_timezone, now),
        "source": timezone_source,
    }


@register.filter
def timezone_offset(zone: str) -> str:
    """Format a stored timezone for a workspace label."""
    try:
        return compact_utc_offset(zone) if zone else "Timezone unavailable"
    except (ValueError, ZoneInfoNotFoundError):
        return "Timezone unavailable"
    
@register.simple_tag
def format_campus_arrival(
    value: datetime | None,
    campus,
) -> str:
    """
    Format an actual arrival timestamp in its campus timezone.

    Formatting is performed here so Django's template timezone
    conversion cannot inadvertently change the displayed timezone.

    Invalid campus timezone configuration falls back to UTC.
    Naive timestamps are displayed without inventing a timezone.
    """

    if value is None:
        return "Not recorded"

    if timezone.is_naive(value):
        return (
            f"{value:%d %b %Y, %H:%M:%S} "
            "(Timezone unspecified)"
        )

    timezone_name = getattr(campus, "timezone", None)

    try:
        if not timezone_name:
            raise ValueError("Campus timezone is missing.")

        campus_timezone = ZoneInfo(timezone_name)
        fallback = ""

    except (ZoneInfoNotFoundError, ValueError, TypeError):
        campus_timezone = datetime_timezone.utc
        fallback = " fallback"

    local_value = timezone.localtime(
        value,
        timezone=campus_timezone,
    )

    return (
        f"{local_value:%d %b %Y, %H:%M:%S} "
        f"({compact_utc_offset(campus_timezone, value)}{fallback})"
    )
   
@register.simple_tag
def history_page_url(
    request,
    page_parameter: str,
    page_number: int,
    section_id: str,
) -> str:
    """
    Build a history pagination URL without losing other query parameters.

    Each history section controls its own page parameter while
    preserving the state of the other sections.
    """

    parameters = request.GET.copy()
    parameters[page_parameter] = str(page_number)

    return f"?{parameters.urlencode()}#{section_id}" 


@register.simple_tag
def can_view_accommodation_building(actor, building):
    return building is not None and AccommodationPolicy.can_view_building(actor, building)
