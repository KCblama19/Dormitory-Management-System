
"""Workspace views for academic major management."""

from functools import partial

from django.contrib import messages
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import (
    PermissionDenied as HttpPermissionDenied,
)
from django.db.models import Count, Q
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
from apps.profiles.academic_catalog.forms import MajorDetailsForm
from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.student.models.major import Major


class MajorAdminMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Restrict major management to global administrators."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_manage_academic_catalog(
            self.request.user,
        )


class MajorListView(MajorAdminMixin, ListView):
    """Display searchable majors with their parent departments."""

    model = Major
    template_name = "profiles/academic_catalog/majors/list.html"
    context_object_name = "majors"
    paginate_by = 25

    @cached_property
    def search_term(self) -> str:
        return self.request.GET.get("q", "").strip()

    def get_queryset(self):

        # Load departments and program counts together to avoid
        # additional queries for individual directory rows.
        majors = Major.objects.select_related(
            "department",
        ).annotate(
            program_count=Count("programs"),
        )

        if self.search_term:
            majors = majors.filter(
                Q(code__icontains=self.search_term)
                | Q(name__icontains=self.search_term)
                | Q(department__code__icontains=self.search_term)
                | Q(department__name__icontains=self.search_term)
            )

        return majors.order_by("code", "pk")

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["search_term"] = self.search_term
        return context


class MajorFormView(ProfileFormDialogMixin, MajorAdminMixin, FormView):
    """Validate major details and delegate persistence."""

    form_class = MajorDetailsForm
    dialog_directory = "profiles:major-list"
    dialog_size = "compact"
    template_name = "profiles/academic_catalog/majors/form.html"
    success_url = reverse_lazy("profiles:major-list")

    success_message = "Major saved successfully."

    def form_valid(self, form) -> HttpResponse:

        try:
            self.save_major(form)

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

        messages.success(self.request, self.success_message)

        return super().form_valid(form)

    def save_major(self, form) -> Major:
        raise NotImplementedError


class MajorCreateView(MajorFormView):
    """Create a major under an existing active department."""

    extra_context = {"title": "Add major"}
    success_message = "Major created successfully."

    def save_major(self, form) -> Major:

        return MajorService.create(
            actor=self.request.user,
            **form.cleaned_data,
        )


class MajorUpdateView(MajorFormView):
    """Edit major details without modifying lifecycle status."""

    extra_context = {"title": "Edit major"}
    success_message = "Major updated successfully."

    @cached_property
    def major(self) -> Major:
        return get_object_or_404(
            Major,
            pk=self.kwargs["pk"],
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.major
        return kwargs

    def save_major(self, form) -> Major:

        return MajorService.update(
            actor=self.request.user,
            major=self.major,
            **form.cleaned_data,
        )


class MajorStatusView(MajorAdminMixin, View):
    """Execute a major lifecycle operation."""

    action = ""

    operations = {
        "activate": (
            partial(MajorService.set_active, is_active=True),
            "Major activated successfully.",
        ),
        "deactivate": (
            partial(MajorService.set_active, is_active=False),
            "Major deactivated successfully.",
        ),
    }

    def post(self, request, pk: int) -> HttpResponse:

        major = get_object_or_404(Major, pk=pk)

        operation, success_message = self.operations[self.action]

        try:
            operation(
                actor=request.user,
                major=major,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(request, success_message)

        return redirect("profiles:major-list")


class MajorDeleteView(MajorStatusView):
    """Confirm permanent removal of an unused academic major."""

    action = "delete"

    operations = {
        "delete": (
            MajorService.delete,
            "Major deleted successfully.",
        ),
    }

    def get(self, request, pk: int) -> HttpResponse:

        major = get_object_or_404(Major, pk=pk)

        return render(
            request,
            "includes/delete_confirmation.html",
            {
                "resource_label": "major",
                "object_name": major.name,
                "parent_label": "Majors",
                "cancel_url": reverse("profiles:major-list"),
                "blocked_reason": (
                    MajorService.deletion_block_reason(major)
                ),
            },
        )
