from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied as HttpPermissionDenied
from django.db.models import Count, Q, QuerySet
from django.forms.forms import BaseForm
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import DetailView, FormView, ListView

from apps.accounts.models import User
from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import StaffPolicy
from apps.profiles.staff.forms.staff_forms import (
    CreateStaffForm,
    StaffBuildingForm,
    StaffDetailsForm,
    StaffRoleForm,
    StaffDirectoryFilterForm,
)
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService


class StaffAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Apply the StaffPolicy directory scope before loading profiles or forms."""

    def test_func(self) -> bool:
        return StaffPolicy.can_view_staff(self.request.user)

    def get_queryset(self) -> QuerySet[Staff]:
        actor = self.request.user
        staff = Staff.objects.select_related(
            "user",
            "gender",
            "building",
            "building__campus",
            "building__campus__university",
        )
        if StaffPolicy.is_global_admin(actor):
            return staff

        profile = StaffPolicy.active_staff_profile(actor)
        if profile is None:
            return staff.none()
        return staff.for_building(profile.building_id)

    def building_options(self) -> QuerySet[Building]:
        actor = self.request.user
        buildings = Building.objects.select_related("campus").order_by(
            "campus__name",
            "name",
            "pk",
        )
        if StaffPolicy.is_global_admin(actor):
            return buildings

        profile = StaffPolicy.active_staff_profile(actor)
        if profile is None:
            return buildings.none()
        return buildings.filter(pk=profile.building_id)


class StaffListView(StaffAccessMixin, ListView):
    """Display a searchable directory within the actor's building scope."""

    template_name = "profiles/staff/list.html"
    context_object_name = "staff_members"
    paginate_by = 25

    @cached_property
    def directory_scope(self) -> QuerySet[Staff]:
        """Keep one authoritative queryset for results and summary metrics."""

        return super().get_queryset()

    @cached_property
    def filter_form(self) -> StaffDirectoryFilterForm:
        return StaffDirectoryFilterForm(
            self.request.GET,
            buildings=self.building_options(),
        )

    def get_queryset(self) -> QuerySet[Staff]:
        staff = self.directory_scope.order_by(
            "building_id",
            "last_name",
            "first_name",
            "pk",
        )

        # Invalid filters must not broaden the directory results.
        if not self.filter_form.is_valid():
            return staff.none()

        filters = self.filter_form.cleaned_data

        if filters["q"]:
            staff = staff.search(
                filters["q"],
                include_username=False,
            )

        if filters["role"]:
            staff = staff.filter(role=filters["role"])

        if filters["building"]:
            staff = staff.for_building(filters["building"])

        if filters["status"]:
            staff = staff.filter(status=filters["status"])

        if filters["account_status"]:
            staff = staff.filter(
                user__accountStatus=filters["account_status"],
            )

        if filters["claim_status"]:
            staff = staff.filter(
                user__is_claimed=(
                    filters["claim_status"] == "claimed"
                ),
            )
            
        return staff

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)

        # Summary metrics describe the actor's entire authorized
        # directory, independently of the currently selected filters.
        context["staff_summary"] = self.directory_scope.aggregate(
            total=Count("pk"),
            managers=Count(
                "pk",
                filter=Q(role=Staff.Role.BUILDING_MANAGER),
            ),
            active=Count(
                "pk",
                filter=Q(
                    status=Staff.Status.ACTIVE,
                    user__accountStatus=User.AccountStatus.ACTIVE,
                    user__is_active=True,
                ),
            ),
        )

        context["filter_form"] = self.filter_form

        context["has_filters"] = any(
            self.request.GET.get(name)
            for name in self.filter_form.fields
        )

        context["managed_building"] = (
            None
            if StaffPolicy.is_global_admin(self.request.user)
            else StaffPolicy.managed_building(self.request.user)
        )
        
        actor = self.request.user

        # Evaluate editing permissions only for records on the
        # current page. The directory already loads their buildings.
        for staff_member in context["staff_members"]:
            staff_member.can_edit_identity = (
                StaffPolicy.can_correct_staff_identity(
                    actor,
                    staff_member,
                )
            )
        

        return context
    
class StaffDetailView(StaffAccessMixin, DetailView):
    """Display an authorized staff profile, including self-service access."""

    template_name = "profiles/staff/detail.html"
    context_object_name = "staff_member"

    def test_func(self) -> bool:
        return (
            StaffPolicy.can_view_staff(self.request.user)
            or StaffPolicy.is_staff_account(self.request.user)
        )

    def get_queryset(self) -> QuerySet[Staff]:
        actor = self.request.user

        # Administrators and managers retain their existing directory scope.
        if StaffPolicy.can_view_staff(actor):
            return super().get_queryset()

        # Ordinary staff can retrieve only their own profile.
        return (
            Staff.objects.with_user_and_building()
            .select_related("gender")
            .filter(user_id=actor.pk)
        )

    def get_object(self, queryset=None) -> Staff:
        staff = super().get_object(queryset)
        actor = self.request.user

        if not (
            StaffPolicy.can_view_staff(actor, staff)
            or StaffPolicy.can_view_own_staff_profile(actor, staff)
        ):
            raise HttpPermissionDenied

        return staff

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        actor = self.request.user

        context["can_browse_staff"] = StaffPolicy.can_view_staff(actor)

        context["is_own_staff_profile"] = (
            StaffPolicy.can_view_own_staff_profile(actor, self.object)
        )
        
        context["can_edit_staff"] = (
            StaffPolicy.can_correct_staff_identity(
                actor,
                self.object,
            )
        )

        return context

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

class StaffSelfView(LoginRequiredMixin, View):
    """Redirect a staff member to their own institutional profile."""

    http_method_names = ["get", "head", "options"]

    def get(self, request: HttpRequest) -> HttpResponse:
        if not StaffPolicy.is_staff_account(request.user):
            raise HttpPermissionDenied

        staff = get_object_or_404(
            Staff.objects.only("pk"),
            user_id=request.user.pk,
        )

        return redirect("profiles:staff-detail", pk=staff.pk)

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
    """Correct institutional staff information within the actor's authority."""

    template_name = "profiles/staff/edit.html"
    form_class = StaffDetailsForm
    extra_context = {"title": "Edit staff profile"}

    def test_func(self) -> bool:
        return (
            super().test_func()
            and StaffPolicy.can_correct_staff_identity(
                self.request.user,
                self.staff_member,
            )
        )

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.staff_member
        return kwargs

    def save_staff(self, form: BaseForm) -> Staff:
        """Persist validated corrections through the domain service."""

        staff = StaffService.update_staff(
            actor=self.request.user,
            staff=self.staff_member,
            **form.cleaned_data,
        )

        messages.success(
            self.request,
            "Staff profile updated successfully.",
        )

        return staff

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
