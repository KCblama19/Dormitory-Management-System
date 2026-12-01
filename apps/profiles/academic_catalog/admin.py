from django.contrib import admin
from django.http import HttpRequest

from apps.core.policies import AcademicPolicy
from apps.profiles.student.models.degree import Degree
from apps.profiles.student.models.department import Department
from apps.profiles.student.models.major import Major
from apps.profiles.student.models.program import Program


class AcademicCatalogAdmin(admin.ModelAdmin):
    """
    Provide read-only academic catalog inspection in Django admin.

    All operational changes must use the dedicated workspace,
    which delegates writes to the academic catalog services.
    """

    actions = None

    def has_module_permission(self, request: HttpRequest) -> bool:
        return AcademicPolicy.is_global_admin(request.user)

    def has_view_permission(
        self,
        request: HttpRequest,
        obj=None,
    ) -> bool:
        return AcademicPolicy.is_global_admin(request.user)

    def has_add_permission(
        self,
        request: HttpRequest,
    ) -> bool:
        return False

    def has_change_permission(
        self,
        request: HttpRequest,
        obj=None,
    ) -> bool:
        return False

    def has_delete_permission(
        self,
        request: HttpRequest,
        obj=None,
    ) -> bool:
        return False
    
class DegreeAdmin(AcademicCatalogAdmin):
    list_display = ("code", "name", "academic_level", "duration_years", "is_active")
    list_filter = ("academic_level", "is_active")
    search_fields = ("code", "name")


class DepartmentAdmin(AcademicCatalogAdmin):
    list_display = ("code", "name", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")


class MajorAdmin(AcademicCatalogAdmin):
    list_display = ("code", "name", "department", "is_active")
    list_filter = ("is_active", "department")
    list_select_related = ("department",)
    search_fields = ("code", "name", "department__code", "department__name")


class ProgramAdmin(AcademicCatalogAdmin):
    list_display = ("code", "name", "program_type", "instruction_language", "is_active")
    list_filter = ("is_active", "program_type", "instruction_language")
    search_fields = ("code", "name", "major__code", "major__name", "degree__code")


def register_academic_catalog(site: admin.AdminSite = admin.site) -> None:
    """Register the four catalog models with the project's admin site."""
    site.register(Degree, DegreeAdmin)
    site.register(Department, DepartmentAdmin)
    site.register(Major, MajorAdmin)
    site.register(Program, ProgramAdmin)
