
"""Workspace views for academic department management."""

from functools import partial

from django.contrib import messages
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import (
    PermissionDenied as HttpPermissionDenied,
)
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import FormView, ListView

from apps.profiles.views.dialogs import ProfileFormDialogMixin

from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.policies import AcademicPolicy
from apps.profiles.academic_catalog.department_service import (
    DepartmentService,
)
from apps.profiles.academic_catalog.forms import DepartmentDetailsForm
from apps.profiles.student.models.department import Department


class DepartmentAdminMixin(
    LoginRequiredMixin,
    UserPassesTestMixin,
):
    """Restrict department management to global administrators."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_manage_academic_catalog(
            self.request.user,
        )


class DepartmentListView(DepartmentAdminMixin, ListView):
    """Display a searchable and paginated department directory."""

    model = Department
    template_name = "profiles/academic_catalog/departments/list.html"
    context_object_name = "departments"
    paginate_by = 25

    @cached_property
    def search_term(self) -> str:
        return self.request.GET.get("q", "").strip()

    def get_queryset(self):
        # Count related majors without issuing a separate query
        # for each department displayed in the directory.
        departments = Department.objects.annotate(
            major_count=Count("majors"),
        )

        if self.search_term:
            departments = departments.search(self.search_term)

        return departments.order_by("code", "pk")

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["search_term"] = self.search_term
        return context


class DepartmentFormView(ProfileFormDialogMixin, DepartmentAdminMixin, FormView):
    """Validate department details and delegate persistence."""

    form_class = DepartmentDetailsForm
    dialog_directory = "profiles:department-list"
    dialog_size = "compact"
    template_name = "profiles/academic_catalog/departments/form.html"
    success_url = reverse_lazy("profiles:department-list")

    success_message = "Department saved successfully."

    def form_valid(self, form) -> HttpResponse:

        try:
            self.save_department(form)

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:

            # Preserve field-specific validation errors when the
            # service identifies a problem with submitted data.
            if isinstance(exc.message, dict):
                for field, errors in exc.message.items():
                    form.add_error(
                        field if field in form.fields else None,
                        errors,
                    )
            else:
                form.add_error(None, exc.message)

            return self.form_invalid(form)

        messages.success(self.request, self.success_message)

        return super().form_valid(form)

    def save_department(self, form) -> Department:
        """Implement persistence in the appropriate operation view."""
        raise NotImplementedError


class DepartmentCreateView(DepartmentFormView):
    """Create an academic department."""

    extra_context = {"title": "Add department"}
    success_message = "Department created successfully."

    def save_department(self, form) -> Department:

        return DepartmentService.create(
            actor=self.request.user,
            **form.cleaned_data,
        )


class DepartmentUpdateView(DepartmentFormView):
    """Edit an existing department."""

    extra_context = {"title": "Edit department"}
    success_message = "Department updated successfully."

    @cached_property
    def department(self) -> Department:
        return get_object_or_404(
            Department,
            pk=self.kwargs["pk"],
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.department
        return kwargs

    def save_department(self, form) -> Department:

        return DepartmentService.update(
            actor=self.request.user,
            department=self.department,
            **form.cleaned_data,
        )


class DepartmentStatusView(DepartmentAdminMixin, View):
    """Execute a department lifecycle operation."""

    action = ""

    operations = {
        "activate": (
            partial(DepartmentService.set_active, is_active=True),
            "Department activated successfully.",
        ),
        "deactivate": (
            partial(DepartmentService.set_active, is_active=False),
            "Department deactivated successfully.",
        ),
    }

    def post(self, request, pk: int) -> HttpResponse:

        department = get_object_or_404(Department, pk=pk)

        operation, success_message = self.operations[self.action]

        try:
            operation(
                actor=request.user,
                department=department,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(request, success_message)

        return redirect("profiles:department-list")


class DepartmentDeleteView(DepartmentStatusView):
    """Confirm permanent removal of an unused department."""

    action = "delete"

    operations = {
        "delete": (
            DepartmentService.delete,
            "Department deleted successfully.",
        ),
    }

    def get(self, request, pk: int) -> HttpResponse:

        department = get_object_or_404(Department, pk=pk)

        return render(
            request,
            "includes/delete_confirmation.html",
            {
                "resource_label": "department",
                "object_name": department.name,
                "parent_label": "Departments",
                "cancel_url": reverse(
                    "profiles:department-list",
                ),
                "blocked_reason": (
                    DepartmentService.deletion_block_reason(
                        department,
                    )
                ),
            },
        )
