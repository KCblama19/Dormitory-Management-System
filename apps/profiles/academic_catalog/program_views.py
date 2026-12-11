
"""Workspace views for academic program management."""

from functools import partial

from django.contrib import messages
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import (
    PermissionDenied as HttpPermissionDenied,
)
from django.db.models import Count, Exists, OuterRef, Q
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
from apps.profiles.academic_catalog.forms import ProgramDetailsForm
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.student.models.program import Program


class ProgramAdminMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Restrict program management to global administrators."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_manage_academic_catalog(
            self.request.user,
        )


class ProgramListView(ProgramAdminMixin, ListView):
    """Display academic programs and their effective availability."""

    model = Program
    template_name = "profiles/academic_catalog/programs/list.html"
    context_object_name = "programs"
    paginate_by = 25

    @cached_property
    def search_term(self) -> str:
        return self.request.GET.get("q", "").strip()

    def get_queryset(self):
        # Reuse the authoritative enrollment availability queryset
        # instead of reproducing its business rules in the view.
        available_programs = (
            Program.objects.available_for_enrollment()
            .filter(pk=OuterRef("pk"))
        )

        programs = Program.objects.select_related(
            "degree",
            "major",
            "major__department",
        ).annotate(
            enrollment_count=Count("student_enrollments"),
            is_available=Exists(available_programs),
        )

        if self.search_term:
            programs = programs.filter(
                Q(code__icontains=self.search_term)
                | Q(name__icontains=self.search_term)
                | Q(degree__name__icontains=self.search_term)
                | Q(degree__code__icontains=self.search_term)
                | Q(major__name__icontains=self.search_term)
                | Q(major__code__icontains=self.search_term)
                | Q(major__department__name__icontains=self.search_term)
            )

        return programs.order_by("code", "pk")

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["search_term"] = self.search_term
        return context


class ProgramFormView(ProfileFormDialogMixin, ProgramAdminMixin, FormView):
    """Validate program details and delegate persistence."""

    form_class = ProgramDetailsForm
    dialog_directory = "profiles:program-list"
    dialog_size = "compact"
    template_name = "profiles/academic_catalog/programs/form.html"
    success_url = reverse_lazy("profiles:program-list")

    success_message = "Program saved successfully."

    def form_valid(self, form) -> HttpResponse:

        try:
            self.save_program(form)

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

    def save_program(self, form) -> Program:
        raise NotImplementedError


class ProgramCreateView(ProgramFormView):
    """Create an academic program."""

    extra_context = {"title": "Add program"}
    success_message = "Program created successfully."

    def save_program(self, form) -> Program:
        return ProgramService.create(
            actor=self.request.user,
            **form.cleaned_data,
        )


class ProgramUpdateView(ProgramFormView):
    """Edit an existing academic program."""

    extra_context = {"title": "Edit program"}
    success_message = "Program updated successfully."

    @cached_property
    def program(self) -> Program:
        return get_object_or_404(
            Program,
            pk=self.kwargs["pk"],
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.program
        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["has_enrollment_history"] = (
            self.program.student_enrollments.exists()
        )
        return context

    def save_program(self, form) -> Program:
        return ProgramService.update(
            actor=self.request.user,
            program=self.program,
            **form.cleaned_data,
        )


class ProgramStatusView(ProgramAdminMixin, View):
    """Execute an authorized program lifecycle operation."""

    action = ""

    operations = {
        "activate": (
            partial(ProgramService.set_active, is_active=True),
            "Program activated successfully.",
        ),
        "deactivate": (
            partial(ProgramService.set_active, is_active=False),
            "Program deactivated successfully.",
        ),
    }

    def post(self, request, pk: int) -> HttpResponse:

        program = get_object_or_404(Program, pk=pk)

        operation, success_message = self.operations[self.action]

        try:
            operation(
                actor=request.user,
                program=program,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            error = exc.message

            if isinstance(error, dict):
                error = " ".join(
                    str(message)
                    for field_errors in error.values()
                    for message in (
                        [field_errors]
                        if isinstance(field_errors, str)
                        else field_errors
                    )
                )

            messages.error(request, str(error))

        else:
            messages.success(request, success_message)

        return redirect("profiles:program-list")


class ProgramDeleteView(ProgramStatusView):
    """Confirm permanent removal of an unused academic program."""

    action = "delete"

    operations = {
        "delete": (
            ProgramService.delete,
            "Program deleted successfully.",
        ),
    }

    def get(self, request, pk: int) -> HttpResponse:

        program = get_object_or_404(Program, pk=pk)

        return render(
            request,
            "includes/delete_confirmation.html",
            {
                "resource_label": "program",
                "object_name": program.name,
                "parent_label": "Programs",
                "cancel_url": reverse("profiles:program-list"),
                "blocked_reason": (
                    ProgramService.deletion_block_reason(program)
                ),
            },
        )
