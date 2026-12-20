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
from django.urls import reverse
from dataclasses import asdict
from django.shortcuts import render
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables

from apps.profiles.views.dialogs import ProfileFormDialogMixin

from apps.profiles.provisioning.service import IdentityProvisioningService

from apps.accounts.models import User
from apps.accommodations.models import Building
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies import StaffPolicy
from apps.profiles.staff.forms.staff_forms import (
    StaffProvisioningForm,
    StaffDetailsForm,
    StaffDirectoryFilterForm,
    ConfirmedStaffRoleForm,
    ConfirmedStaffTransferForm,
    StaffLifecycleConfirmationForm,
    DeleteStaffIdentityForm,
)
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.provisioning.views import (
    credential_management_context,
    render_credential_receipt,
)

from apps.profiles.staff.services.staff_service import (
    StaffService,
    StaffStatusSnapshot,
)


def staff_transfer_destinations(staff: Staff) -> QuerySet[Building]:
    """Return active destination buildings, excluding the current one."""

    return (
        Building.objects.select_related("campus")
        .filter(is_active=True)
        .exclude(pk=staff.building_id)
        .order_by("campus__name", "name", "pk")
    )

STAFF_STATUS_ACTIONS = {
    "activate": {
        "label": "Activate staff",
        "icon": "bi-unlock",
        "modal_id": "staffActivateModal",
        "button_class": "btn-primary",
        "trigger_class": "btn-outline-primary",
        "description": (
            "Activate the staff profile and unlock its "
            "authentication account."
        ),
    },
    "deactivate": {
        "label": "Deactivate staff",
        "icon": "bi-lock",
        "modal_id": "staffDeactivateModal",
        "button_class": "btn-danger",
        "trigger_class": "btn-outline-secondary",
        "description": (
            "Deactivate operational staff access and lock "
            "the linked authentication account."
        ),
    },
    "suspend": {
        "label": "Suspend staff",
        "icon": "bi-slash-circle",
        "modal_id": "staffSuspendModal",
        "button_class": "btn-danger",
        "trigger_class": "btn-outline-danger",
        "description": (
            "Suspend operational and authentication access. "
            "The suspension must be resolved through restoration, "
            "not ordinary activation."
        ),
    },
    "restore": {
        "label": "Restore staff",
        "icon": "bi-arrow-counterclockwise",
        "modal_id": "staffRestoreModal",
        "button_class": "btn-primary",
        "trigger_class": "btn-outline-primary",
        "description": (
            "Remove the suspension and restore the staff profile "
            "and linked authentication account to active status."
        ),
    },
}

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
        
        staff = self.object

        context["can_manage_staff_responsibility"] = (
            StaffPolicy.can_change_staff_role(actor, staff)
        )

        if context["can_manage_staff_responsibility"]:
            expected_state = {
                "expected_role": staff.role,
                "expected_building_id": staff.building_id,
            }

            context["role_form"] = ConfirmedStaffRoleForm(
                initial={
                    **expected_state,
                    "role": staff.role,
                },
                auto_id="id_staff_role_%s",
            )

            context["transfer_form"] = ConfirmedStaffTransferForm(
                buildings=staff_transfer_destinations(staff),
                current_campus_id=staff.building.campus_id if staff.building_id else None,
                initial=expected_state,
                auto_id="id_staff_transfer_%s",
            )
            
        account = staff.user

        context["can_manage_staff_status"] = (
            StaffPolicy.can_manage_staff_status(actor, staff)
        )

        context["staff_status_consistent"] = (
            StaffService.status_is_consistent(staff, account)
        )

        context["staff_status_actions"] = []

        if context["can_manage_staff_status"]:

            snapshot = StaffStatusSnapshot.from_staff(
                staff,
                account,
            )

            initial = asdict(snapshot)

            initial["expected_is_active"] = (
                "1" if account.is_active else "0"
            )

            for key, configuration in STAFF_STATUS_ACTIONS.items():

                if not StaffService.can_transition_status(
                    staff=staff,
                    account=account,
                    action=key,
                ):
                    continue

                _, target_profile_status = (
                    StaffService.STATUS_TRANSITIONS[key]
                )

                target_account_status, _ = (
                    StaffService.ACCOUNT_STATE_BY_PROFILE[
                        target_profile_status
                    ]
                )

                context["staff_status_actions"].append({
                    **configuration,
                    "key": key,
                    "url_name": f"profiles:staff-{key}",
                    "target_profile_status": (
                        Staff.Status(target_profile_status).label
                    ),
                    "target_account_status": (
                        User.AccountStatus(
                            target_account_status
                        ).label
                    ),
                    "form": StaffLifecycleConfirmationForm(
                        initial=initial,
                        auto_id=f"id_staff_{key}_%s",
                    ),
                })

        context["can_delete_staff"] = (
            StaffPolicy.can_delete_staff(
                actor,
                self.object,
            )
        )

        if context["can_delete_staff"]:

            context["deletion_blockers"] = (
                StaffService.get_deletion_blockers(
                    staff=self.object,
                    account=self.object.user,
                )
            )

            context["deletion_form"] = DeleteStaffIdentityForm()
        
        context["credential_reissue"] = (
            credential_management_context(
                actor=self.request.user,
                profile=self.object,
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


@method_decorator(never_cache, name="dispatch")
class StaffCreateView(ProfileFormDialogMixin, StaffAccessMixin, FormView):
    """Provision a complete staff identity within the actor's authority."""

    dialog_directory = "profiles:staff-list"
    dialog_size = "staff"
    template_name = "profiles/staff/provision.html"
    form_class = StaffProvisioningForm

    extra_context = {
        "title": "Add staff",
    }

    def get_initial(self) -> dict:
        initial = super().get_initial()
        actor = self.request.user

        # Managers have one authorized building. Preselect it
        # rather than requiring an unnecessary selection.
        if not StaffPolicy.is_global_admin(actor):
            building = StaffPolicy.managed_building(actor)

            if building is not None and building.is_active:
                initial["building"] = building.pk

        return initial

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["buildings"] = self.building_options()

        kwargs["allow_manager_role"] = (
            StaffPolicy.is_global_admin(self.request.user)
        )

        return kwargs

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        actor = self.request.user

        context["managed_building"] = (
            None
            if StaffPolicy.is_global_admin(actor)
            else StaffPolicy.managed_building(actor)
        )

        context["has_available_buildings"] = (
            context["form"]
            .fields["building"]
            .queryset.exists()
        )

        context["disable_save"] = not context["has_available_buildings"]
        return context

    @sensitive_variables()
    def form_valid(self, form: BaseForm) -> HttpResponse:
        """
        Provision the account and profile, then display the credential.

        Never persist the plaintext credential in session data,
        messages or redirect parameters.
        """

        try:
            result = IdentityProvisioningService.provision_staff(
                actor=self.request.user,
                **{key: value for key, value in form.cleaned_data.items() if key != "campus"},
            )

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

        return render_credential_receipt(
            self.request,
            result=result,
        )


class StaffTargetFormView(StaffFormView):
    """Load the target profile through the authorized directory scope."""

    @cached_property
    def staff_member(self) -> Staff:
        return get_object_or_404(self.get_queryset(), pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        context["staff_member"] = self.staff_member
        return context


class StaffUpdateView(ProfileFormDialogMixin, StaffTargetFormView):
    """Correct institutional staff information within the actor's authority."""

    dialog_directory = "profiles:staff-list"
    dialog_size = "staff"
    dialog_detail = "profiles:staff-detail"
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

    def form_valid(self, form: BaseForm) -> HttpResponse:
        response = super().form_valid(form)
        if response.status_code == 302 and self.dialog_origin:
            return redirect(self.dialog_origin)
        return response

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

class StaffResponsibilityView(StaffTargetFormView):
    """
    Process administrative responsibility confirmations.

    Operations originate from the staff detail page. Invalid
    submissions return there with meaningful error messages.
    """

    http_method_names = ["post", "options"]

    def test_func(self) -> bool:
        return StaffPolicy.is_global_admin(self.request.user)

    def form_invalid(self, form: BaseForm) -> HttpResponse:
        for errors in form.errors.values():
            for error in errors:
                messages.error(self.request, error)

        profile_url = reverse(
            "profiles:staff-detail",
            kwargs={"pk": self.staff_member.pk},
        )

        return redirect(
            f"{profile_url}#building-responsibility",
        )


class StaffRoleView(StaffResponsibilityView):
    """Process a confirmed promotion or demotion."""

    form_class = ConfirmedStaffRoleForm

    def save_staff(self, form: BaseForm) -> Staff:
        staff = StaffService.change_role(
            actor=self.request.user,
            staff=self.staff_member,
            **form.cleaned_data,
        )

        messages.success(
            self.request,
            f"Staff role updated to {staff.get_role_display()}.",
        )

        return staff


class StaffPlacementView(StaffResponsibilityView):
    """Process a confirmed building placement change."""

    form_class = ConfirmedStaffTransferForm
    template_name = "profiles/staff/placement.html"
    http_method_names = ["get", "post", "head", "options"]
    action: str = ""

    def get_initial(self):
        return {
            **super().get_initial(), "expected_role": self.staff_member.role,
            "expected_building_id": self.staff_member.building_id,
        }

    def form_invalid(self, form):
        if self.request.POST.get("full_page"):
            return self.render_to_response(self.get_context_data(form=form))
        return super().form_invalid(form)

    def get_form_kwargs(self) -> dict:
        kwargs = super().get_form_kwargs()

        kwargs["buildings"] = staff_transfer_destinations(self.staff_member)
        building = self.staff_member.building
        kwargs["current_campus_id"] = building.campus_id if building else None

        return kwargs

    def save_staff(self, form: BaseForm) -> Staff:
        data = form.cleaned_data

        expected_state = {
            "expected_role": data["expected_role"],
            "expected_building_id": data["expected_building_id"],
        }

        if self.action == "assign":
            staff = StaffService.assign_staff_to_building(
                actor=self.request.user,
                staff=self.staff_member,
                building=data["building"],
                **expected_state,
            )

        elif self.action == "transfer":
            staff = StaffService.transfer_staff(
                actor=self.request.user,
                staff=self.staff_member,
                new_building=data["building"],
                **expected_state,
            )

        else:
            raise Http404("Unknown staff placement operation.")

        messages.success(
            self.request,
            f"Staff building placement updated to {staff.building.name}.",
        )

        return staff

class StaffStatusView(StaffAccessMixin, View):
    """Process a confirmed staff lifecycle transition."""

    http_method_names = ["post", "options"]

    action: str = ""

    operations = {
        "activate": (
            StaffService.activate_staff,
            "Staff profile activated successfully.",
        ),
        "deactivate": (
            StaffService.deactivate_staff,
            "Staff profile deactivated successfully.",
        ),
        "suspend": (
            StaffService.suspend_staff,
            "Staff profile suspended successfully.",
        ),
        "restore": (
            StaffService.restore_staff,
            "Staff profile restored successfully.",
        ),
    }

    def post(
        self,
        request: HttpRequest,
        pk: int,
    ) -> HttpResponse:

        if self.action not in self.operations:
            raise Http404("Unknown staff lifecycle operation.")

        staff = get_object_or_404(
            self.get_queryset(),
            pk=pk,
        )

        if not StaffPolicy.can_manage_staff_status(
            request.user,
            staff,
        ):
            raise HttpPermissionDenied

        form = StaffLifecycleConfirmationForm(request.POST)

        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)

            return redirect(
                "profiles:staff-detail",
                pk=staff.pk,
            )

        snapshot = StaffStatusSnapshot(**form.cleaned_data)

        operation, success_message = self.operations[self.action]

        try:
            operation(
                actor=request.user,
                staff=staff,
                expected_state=snapshot,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))

        else:
            messages.success(request, success_message)

        return redirect(
            "profiles:staff-detail",
            pk=staff.pk,
        )

class StaffDeleteView(StaffAccessMixin, View):
    """Process protected staff identity deletion."""

    http_method_names = ["post", "options"]

    def test_func(self) -> bool:
        return StaffPolicy.is_global_admin(self.request.user)

    def post(
        self,
        request: HttpRequest,
        pk: int,
    ) -> HttpResponse:

        staff = get_object_or_404(
            self.get_queryset(),
            pk=pk,
        )

        if not StaffPolicy.can_delete_staff(
            request.user,
            staff,
        ):
            raise HttpPermissionDenied

        profile_url = reverse(
            "profiles:staff-detail",
            kwargs={"pk": staff.pk},
        )

        failure_url = f"{profile_url}#identity-removal"

        form = DeleteStaffIdentityForm(request.POST)

        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)

            return redirect(failure_url)

        # Preserve display values before the deletion operation.
        staff_name = staff.full_name
        staff_id = staff.staff_id

        try:
            StaffService.delete_staff(
                actor=request.user,
                staff=staff,
                **form.cleaned_data,
            )

        except PermissionDenied as exc:
            raise HttpPermissionDenied(exc.message) from exc

        except NotFoundError as exc:
            raise Http404(exc.message) from exc

        except (ConflictError, ValidationError) as exc:
            messages.error(request, str(exc.message))
            return redirect(failure_url)

        messages.success(
            request,
            f"Staff identity {staff_name} ({staff_id}) deleted.",
        )

        return redirect("profiles:staff-list")
    