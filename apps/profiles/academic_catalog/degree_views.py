
"""Workspace views for academic degree management."""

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
from django.shortcuts import (
    get_object_or_404,
    redirect,
    render,
)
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
from apps.profiles.academic_catalog.degree_service import DegreeService
from apps.profiles.academic_catalog.forms import DegreeDetailsForm
from apps.profiles.student.models.degree import Degree


class DegreeAdminMixin(
    LoginRequiredMixin,
    UserPassesTestMixin,
):
    """Restrict catalog management to authorized administrators."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_manage_academic_catalog(
            self.request.user,
        )


class DegreeListView(DegreeAdminMixin, ListView):
    """Display searchable academic qualifications."""

    model = Degree
    template_name = "profiles/academic_catalog/degrees/list.html"
    context_object_name = "degrees"

    paginate_by = 25

    @cached_property
    def search_term(self) -> str:
        return self.request.GET.get("q", "").strip()

    def get_queryset(self):
        degrees = Degree.objects.annotate(
            program_count=Count("programs"),
        )

        if self.search_term:
            degrees = degrees.search(self.search_term)

        return degrees.order_by(
            "academic_level",
            "code",
            "pk",
        )

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["search_term"] = self.search_term
        return context


class DegreeFormView(ProfileFormDialogMixin, DegreeAdminMixin, FormView):
    """Validate input and delegate persistence to DegreeService."""

    form_class = DegreeDetailsForm
    dialog_directory = "profiles:degree-list"
    dialog_size = "compact"
    template_name = "profiles/academic_catalog/degrees/form.html"
    success_url = reverse_lazy("profiles:degree-list")

    success_message = "Degree saved successfully."

    def form_valid(self, form) -> HttpResponse:

        try:
            self.save_degree(form)

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:

            if isinstance(exc.message, dict):
                for field, errors in exc.message.items():
                    form.add_error(
                        field if field in form.fields else None,
                        errors,
                    )
            else:
                form.add_error(None, exc.message)

            return self.form_invalid(form)

        messages.success(
            self.request,
            self.success_message,
        )

        return super().form_valid(form)

    def save_degree(self, form) -> Degree:
        raise NotImplementedError


class DegreeCreateView(DegreeFormView):
    """Create an academic degree."""

    extra_context = {"title": "Add degree"}
    success_message = "Degree created successfully."

    def save_degree(self, form) -> Degree:

        return DegreeService.create(
            actor=self.request.user,
            **form.cleaned_data,
        )


class DegreeUpdateView(DegreeFormView):
    """Edit an existing academic degree."""

    extra_context = {"title": "Edit degree"}
    success_message = "Degree updated successfully."

    @cached_property
    def degree(self) -> Degree:
        return get_object_or_404(
            Degree,
            pk=self.kwargs["pk"],
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.degree
        return kwargs

    def save_degree(self, form) -> Degree:

        return DegreeService.update(
            actor=self.request.user,
            degree=self.degree,
            **form.cleaned_data,
        )


class DegreeStatusView(DegreeAdminMixin, View):
    """Execute the operation configured by the corresponding URL."""

    action = ""

    operations = {
        "activate": (
            partial(
                DegreeService.set_active,
                is_active=True,
            ),
            "Degree activated successfully.",
        ),
        "deactivate": (
            partial(
                DegreeService.set_active,
                is_active=False,
            ),
            "Degree deactivated successfully.",
        ),
    }

    def post(self, request, pk: int) -> HttpResponse:

        degree = get_object_or_404(Degree, pk=pk)

        operation, success_message = self.operations[self.action]

        try:
            operation(
                actor=request.user,
                degree=degree,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(request, success_message)

        return redirect("profiles:degree-list")


class DegreeDeleteView(DegreeStatusView):
    """Confirm permanent removal of an unused academic degree."""

    action = "delete"

    operations = {
        "delete": (
            DegreeService.delete,
            "Degree deleted successfully.",
        ),
    }

    def get(self, request, pk: int) -> HttpResponse:

        degree = get_object_or_404(Degree, pk=pk)

        blocked_reason = ""

        if degree.is_active:
            blocked_reason = (
                "Deactivate the degree before deleting it."
            )

        elif degree.programs.exists():
            blocked_reason = (
                "This degree is referenced by academic programs."
            )

        return render(
            request,
            "includes/delete_confirmation.html",
            {
                "resource_label": "degree",
                "object_name": degree.name,
                "parent_label": "Degrees",
                "cancel_url": reverse("profiles:degree-list"),
                "blocked_reason": blocked_reason,
            },
        )
