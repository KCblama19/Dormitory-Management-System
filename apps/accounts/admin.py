"""DMS account administration without duplicate student/staff identifiers."""

from django.contrib import admin

from apps.accounts.forms.admin_form import UserAdminForm
from apps.accounts.models import User
from apps.core.policies import AccountPolicy


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Inspect accounts and edit contact information through Django admin.

    An account must be provisioned with its domain profile, so the admin site
    does not provide a standalone add-user form. Account states and roles are
    shown read-only and modified only by domain services.
    """

    form = UserAdminForm
    list_display = (
        "username", "account_type", "student_identifier", "staff_identifier",
        "email", "accountStatus", "is_claimed", "is_active",
    )
    list_filter = ("account_type", "accountStatus", "is_claimed", "is_active")
    search_fields = (
        "username", "email", "student__student_id", "staff_profile__staff_id",
    )
    ordering = ("username",)
    readonly_fields = (
        "username", "account_type", "student_identifier", "staff_identifier",
        "accountStatus", "is_claimed", "is_active", "is_staff",
        "is_superuser", "last_login", "date_joined",
    )
    fields = (
        "username", "account_type", "student_identifier", "staff_identifier",
        "email", "phone_number", "date_of_birth",
        "accountStatus", "is_claimed", "is_active", "is_staff",
        "is_superuser", "last_login", "date_joined",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "student", "staff_profile",
        )

    @admin.display(description="Student ID")
    def student_identifier(self, obj):
        profile = getattr(obj, "student", None)
        return profile.student_id if profile is not None else "—"

    @admin.display(description="Staff ID")
    def staff_identifier(self, obj):
        profile = getattr(obj, "staff_profile", None)
        return profile.staff_id if profile is not None else "—"

    def has_module_permission(self, request):
        return AccountPolicy.is_global_admin(request.user)

    def has_view_permission(self, request, obj=None):
        return AccountPolicy.is_global_admin(request.user)

    def has_change_permission(self, request, obj=None):
        return AccountPolicy.is_global_admin(request.user)

    def has_add_permission(self, request):
        # Use create_user/import_profiles or createsuperuser instead.
        return False

    def has_delete_permission(self, request, obj=None):
        # Deleting accounts would erase identity and audit relationships.
        return False
