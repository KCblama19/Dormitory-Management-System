from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import FormView, ListView
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy

from apps.profiles.views.dialogs import ProfileFormDialogMixin

from apps.profiles.student.models.enrollment import StudentEnrollment
from apps.profiles.student.models.campus_assignment import StudentAssignCampus

from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.profiles.student.forms.academic_year_forms import AcademicYearDetailsForm
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.services.academic_year_service import AcademicYearService


class AcademicYearAdminMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Restrict academic year pages to the actors allowed by AcademicPolicy."""

    def test_func(self) -> bool:
        return AcademicPolicy.can_view_academic_years(self.request.user)


class AcademicYearListView(AcademicYearAdminMixin, ListView):
    """Display academic years and their status."""

    model = AcademicYear
    template_name = "profiles/academic_year/list.html"
    context_object_name = "academic_years"
    
    def get_queryset(self):
        """Identify years containing academic or campus placement history."""

        return AcademicYear.objects.annotate(
            has_enrollments=Exists(
                StudentEnrollment.objects.filter(
                    academic_year_id=OuterRef("pk"),
                )
            ),
            has_campus_assignments=Exists(
                StudentAssignCampus.objects.filter(
                    academic_year_id=OuterRef("pk"),
                )
            ),
        )


class AcademicYearFormView(ProfileFormDialogMixin, AcademicYearAdminMixin, FormView):
    """Render an academic year form and delegate persistence to the service."""

    form_class = AcademicYearDetailsForm
    dialog_directory = "profiles:academic-year-list"
    dialog_size = "compact"
    template_name = "profiles/academic_year/form.html"
    success_url = reverse_lazy("profiles:academic-year-list")
    success_message = "Academic year saved successfully."

    def form_valid(
        self,
        form: AcademicYearDetailsForm,
    ) -> HttpResponse:
        """Save validated calendar details through the domain service."""

        try:
            self.save_year(form)

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            # Associate service validation errors with their form
            # fields whenever possible so the user can correct them.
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


    def save_year(self, form: AcademicYearDetailsForm) -> AcademicYear:
        """Persist the validated fields for the current operation."""
        raise NotImplementedError


class AcademicYearCreateView(AcademicYearFormView):
    """Create an active academic year from its name and dates."""
    
    extra_context = {"title": "Add academic year"}
    success_message = "Academic year created successfully."

    def test_func(self) -> bool:
        return AcademicPolicy.can_create_academic_year(self.request.user)

    def save_year(self, form: AcademicYearDetailsForm) -> AcademicYear:
        return AcademicYearService.create(actor=self.request.user, **form.cleaned_data)


class AcademicYearUpdateView(AcademicYearFormView):
    """Edit an academic year's name and dates."""

    extra_context = {"title": "Edit academic year"}
    success_message = "Academic year updated successfully."
    
    @cached_property
    def academic_year(self) -> AcademicYear:
        return get_object_or_404(AcademicYear, pk=self.kwargs["pk"])

    def test_func(self) -> bool:
        return super().test_func() and AcademicPolicy.can_update_academic_year(
            self.request.user, self.academic_year
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.academic_year
        return kwargs

    def save_year(self, form: AcademicYearDetailsForm) -> AcademicYear:
        return AcademicYearService.update(
            actor=self.request.user,
            academic_year=self.academic_year,
            **form.cleaned_data,
        )


class AcademicYearStatusView(AcademicYearAdminMixin, View):
    """Run the status operation selected by the URL configuration."""

    action: str = ""
    operations = {
        "activate": (AcademicYearService.activate, "Academic year activated."),
        "deactivate": (AcademicYearService.deactivate, "Academic year deactivated."),
        "set-current": (AcademicYearService.set_current, "Current academic year updated."),
    }

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        year = get_object_or_404(AcademicYear, pk=pk)
        operation, success_message = self.operations[self.action]

        try:
            operation(actor=request.user, academic_year=year)
        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc
        except NotFoundError as exc:
            raise Http404(exc.message) from exc
        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))
        else:
            messages.success(request, success_message)

        return redirect("profiles:academic-year-list")

class AcademicYearDeleteView(AcademicYearStatusView):
    """Confirm permanent removal of an unused academic year."""

    action = "delete"

    operations = {
        "delete": (
            AcademicYearService.delete,
            "Academic year deleted successfully.",
        ),
    }

    def get(self, request, pk: int) -> HttpResponse:
        year = get_object_or_404(AcademicYear, pk=pk)

        blocked_reason = ""

        if year.is_current:
            blocked_reason = (
                "The current academic year cannot be deleted."
            )

        elif year.is_active:
            blocked_reason = (
                "Deactivate the academic year before deleting it."
            )

        elif (
            year.student_enrollments.exists()
            or year.campus_assignments.exists()
        ):
            blocked_reason = (
                "This academic year contains academic "
                "or campus placement history."
            )
        elif year.student_admission_references.exists():
            blocked_reason = "This academic year is recorded as a student admission cohort."

        return render(
            request,
            "includes/delete_confirmation.html",
            {
                "resource_label": "academic year",
                "object_name": year.name,
                "parent_label": "Academic years",
                "cancel_url": reverse(
                    "profiles:academic-year-list"
                ),
                "blocked_reason": blocked_reason,
            },
        )
