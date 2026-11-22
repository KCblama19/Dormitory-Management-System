from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.db.models import QuerySet
from django.forms.forms import BaseForm
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import DetailView, FormView, ListView

from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import StaffPolicy
from apps.profiles.staff.forms.staff_forms import (
    CreateStaffForm,
    StaffBuildingForm,
    StaffDetailsForm,
    StaffRoleForm,
)
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService


class StaffAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Apply the StaffPolicy directory scope before loading profiles or forms."""

    def test_func(self) -> bool:
        return StaffPolicy.can_view_staff(self.request.user)

    def get_queryset(self) -> QuerySet[Staff]:
        actor = self.request.user
        staff = Staff.objects.select_related("user", "building", "gender")
        if StaffPolicy.is_global_admin(actor):
            return staff

        profile = StaffPolicy.active_staff_profile(actor)
        if profile is None:
            return staff.none()
        return staff.for_building(profile.building_id)

    def building_options(self) -> QuerySet[Building]:
        actor = self.request.user
        buildings = Building.objects.all()
        if StaffPolicy.is_global_admin(actor):
            return buildings

        profile = StaffPolicy.active_staff_profile(actor)
        if profile is None:
            return buildings.none()
        return buildings.filter(pk=profile.building_id)


class StaffListView(StaffAccessMixin, ListView):
    """List staff profiles within the actor's building scope."""

    template_name = "profiles/staff/list.html"
    context_object_name = "staff_members"
    paginate_by = 25

    def get_queryset(self) -> QuerySet[Staff]:
        staff = super().get_queryset().order_by("building_id", "last_name", "first_name", "pk")
        term = self.request.GET.get("q", "").strip()
        return staff.search(term) if term else staff


class StaffDetailView(StaffAccessMixin, DetailView):
    """Read a staff profile within the actor's building scope."""

    template_name = "profiles/staff/detail.html"
    context_object_name = "staff_member"

    def get_object(self, queryset=None) -> Staff:
        staff = super().get_object(queryset)
        if not StaffPolicy.can_view_staff(self.request.user, staff):
            raise HttpPermissionDenied
        return staff


class StaffFormView(StaffAccessMixin, FormView):
    """Validate a form and delegate the staff write to its service operation."""

    template_name = "profiles/staff/form.html"

    def form_valid(self, form: BaseForm) -> HttpResponse:
        try:
            staff = self.save_staff(form)
        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc
        except NotFoundError as exc:
            raise Http404(exc.message) from exc
        except (ConflictError, ValidationError) as exc:
            if isinstance(exc.message, dict):
                for field, errors in exc.message.items():
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, exc.message)
            return self.form_invalid(form)

        return redirect("profiles:staff-detail", pk=staff.pk)

    def save_staff(self, form: BaseForm) -> Staff:
        """Perform the concrete view's service operation."""
        raise NotImplementedError


class StaffCreateView(StaffFormView):
    """Create a profile for a provisioned staff account."""

    form_class = CreateStaffForm
    extra_context = {"title": "Add staff profile"}

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["buildings"] = self.building_options()
        return kwargs

    def save_staff(self, form: BaseForm) -> Staff:
        return StaffService.create_staff(actor=self.request.user, **form.cleaned_data)


class StaffTargetFormView(StaffFormView):
    """Load the target profile through the authorized directory scope."""

    @cached_property
    def staff_member(self) -> Staff:
        return get_object_or_404(self.get_queryset(), pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["staff_member"] = self.staff_member
        return context


class StaffUpdateView(StaffTargetFormView):
    """Update the personal information on a staff profile."""

    form_class = StaffDetailsForm
    extra_context = {"title": "Edit staff profile"}

    def test_func(self) -> bool:
        return super().test_func() and StaffPolicy.can_update_staff(
            self.request.user, self.staff_member
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.staff_member
        return kwargs

    def save_staff(self, form: BaseForm) -> Staff:
        return StaffService.update_staff(
            actor=self.request.user, staff=self.staff_member, **form.cleaned_data
        )


class StaffRoleView(StaffTargetFormView):
    """Set the operational role of a scoped profile."""

    form_class = StaffRoleForm
    extra_context = {"title": "Change staff role"}

    def test_func(self) -> bool:
        return super().test_func() and StaffPolicy.can_change_staff_role(
            self.request.user, self.staff_member
        )

    def get_initial(self) -> dict:
        return {"role": self.staff_member.role}

    def save_staff(self, form: BaseForm) -> Staff:
        return StaffService.change_role(
            actor=self.request.user, staff=self.staff_member, **form.cleaned_data
        )


class StaffPlacementView(StaffTargetFormView):
    """Assign or transfer a scoped profile to an authorized building."""

    form_class = StaffBuildingForm
    action: str = ""

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["buildings"] = self.building_options()
        return kwargs

    def get_initial(self) -> dict:
        return {"building": self.staff_member.building_id}

    def save_staff(self, form: BaseForm) -> Staff:
        building = form.cleaned_data["building"]
        if self.action == "assign":
            return StaffService.assign_staff_to_building(
                actor=self.request.user, staff=self.staff_member, building=building
            )
        return StaffService.transfer_staff(
            actor=self.request.user, staff=self.staff_member, new_building=building
        )


class StaffStatusView(StaffAccessMixin, View):
    """Activate or deactivate a scoped profile and its account."""

    action: str = ""
    operations = {
        "activate": (StaffService.activate_staff, "Staff profile activated."),
        "deactivate": (StaffService.deactivate_staff, "Staff profile deactivated."),
    }

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        staff = get_object_or_404(self.get_queryset(), pk=pk)
        operation, success_message = self.operations[self.action]

        try:
            operation(actor=request.user, staff=staff)
        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc
        except NotFoundError as exc:
            raise Http404(exc.message) from exc
        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))
        else:
            messages.success(request, success_message)

        return redirect("profiles:staff-detail", pk=staff.pk)
