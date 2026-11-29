"""
Template helpers for the authenticated DMS workspace.

I use the existing authorization policies to determine how
the workspace should present itself to the current user.

These helpers control presentation only. Domain views,
policies, and services remain responsible for authorization.
"""

from django import template
from django.template import Context

from apps.core.policies.base import BasePolicy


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