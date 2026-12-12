"""Views for university configuration and operational status."""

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
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import FormView, ListView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy

from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from apps.core.policies import AccommodationPolicy
from apps.university.forms import UniversityDetailsForm
from apps.university.models import University
from apps.university.service import UniversityService


class UniversityAdminMixin(
    LoginRequiredMixin,
    UserPassesTestMixin,
):
    """Restrict institutional configuration to authorized administrators."""

    def test_func(self) -> bool:
        return AccommodationPolicy.can_view_universities(
            self.request.user,
        )


class UniversityListView(UniversityAdminMixin, ListView):
    """Display universities and their current operational status."""

    model = University
    template_name = "university/list.html"
    context_object_name = "universities"

    def get_queryset(self):
        # Retrieve campus counts in the same query rather than
        # issuing additional queries for every university row.
        universities = (
            University.objects.annotate(
                campus_count=Count("campuses"),
                active_campus_count=Count(
                    "campuses",
                    filter=Q(campuses__is_active=True),
                ),
            )
            .order_by("name", "pk")
        )
        query = self.request.GET.get("q", "").strip()
        if query:
            universities = universities.filter(Q(name__icontains=query) | Q(code__icontains=query))
        return universities


class UniversityFormView(UniversityAdminMixin, FormView):
    """Validate university details and delegate persistence to the service."""

    form_class = UniversityDetailsForm
    template_name = "university/form.html"
    success_url = reverse_lazy("university:university-list")

    success_message = "University saved successfully."

    def get_template_names(self):
        if self.request.headers.get("X-Workspace-Dialog") == "1":
            return ["university/form_dialog.html"]
        return super().get_template_names()

    def form_invalid(self, form):
        if self.request.GET.get("dialog") != "1":
            return super().form_invalid(form)
        directory = UniversityListView()
        directory.setup(self.request)
        return render(self.request, "university/list.html", {
            **self.get_context_data(form=form),
            "universities": directory.get_queryset(),
            "reopen_university_form": True,
        })

    def form_valid(
        self,
        form: UniversityDetailsForm,
    ) -> HttpResponse:
        try:
            self.save_university(form)

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            form.add_error(None, exc.message)
            return self.form_invalid(form)

        messages.success(
            self.request,
            self.success_message,
        )

        return super().form_valid(form)

    def save_university(
        self,
        form: UniversityDetailsForm,
    ) -> University:
        """Persist details for the selected operation."""
        raise NotImplementedError


class UniversityCreateView(UniversityFormView):
    """Create an active university."""

    extra_context = {"title": "Add university"}
    success_message = "University created successfully."

    def test_func(self) -> bool:
        return AccommodationPolicy.can_create_university(
            self.request.user,
        )

    def save_university(
        self,
        form: UniversityDetailsForm,
    ) -> University:
        return UniversityService.create_university(
            actor=self.request.user,
            **form.cleaned_data,
        )


class UniversityUpdateView(UniversityFormView):
    """Edit university details while preserving operational status."""

    extra_context = {"title": "Edit university"}
    success_message = "University updated successfully."

    @cached_property
    def university(self) -> University:
        return get_object_or_404(
            University,
            pk=self.kwargs["pk"],
        )

    def test_func(self) -> bool:
        return (
            super().test_func()
            and AccommodationPolicy.can_update_university(
                self.request.user,
                self.university,
            )
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.university
        return kwargs

    def save_university(
        self,
        form: UniversityDetailsForm,
    ) -> University:
        return UniversityService.update_university(
            actor=self.request.user,
            university=self.university,
            **form.cleaned_data,
        )


class UniversityStatusView(UniversityAdminMixin, View):
    """Perform an authorized university status operation."""

    action: str = ""

    operations = {
        "activate": (
            UniversityService.activate_university,
            "University activated successfully.",
        ),
        "deactivate": (
            UniversityService.deactivate_university,
            "University deactivated successfully.",
        ),
    }

    def post(self, request, pk: int) -> HttpResponse:
        university = get_object_or_404(
            University,
            pk=pk,
        )

        operation, success_message = self.operations[self.action]

        try:
            operation(
                actor=request.user,
                university=university,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(request, success_message)

        return redirect("university:university-list")

class UniversityDeleteView(UniversityStatusView):
    """Confirm and permanently remove an unused university."""

    action = "delete"

    operations = {
        "delete": (
            UniversityService.delete_university,
            "University deleted successfully.",
        ),
    }

    def get(self, request, pk: int) -> HttpResponse:
        university = get_object_or_404(
            University,
            pk=pk,
        )

        blocked_reason = ""

        if university.is_active:
            blocked_reason = (
                "Deactivate the university before deleting it."
            )

        elif university.campuses.exists():
            blocked_reason = (
                "A university with associated campuses "
                "cannot be deleted."
            )

        template_name = (
            "university/delete_dialog.html"
            if request.headers.get("X-Workspace-Dialog") == "1"
            else "includes/delete_confirmation.html"
        )
        return render(
            request,
            template_name,
            {
                "resource_label": "university",
                "object_name": university.name,
                "parent_label": "Universities",
                "cancel_url": reverse(
                    "university:university-list"
                ),
                "blocked_reason": blocked_reason,
            },
        )
