from uuid import UUID

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property


from apps.accommodations.models import Building
from apps.assignments.forms import (
    AdministrativeAllocationForm,
    AllocationBedMappingForm,
    AllocationStudentsForm,
    AutomaticGroupAllocationForm,
    GroupAllocationOptionsForm,
    ManualAllocationFormSet,
    AllocationProposalApprovalForm,
    ManualAllocationRevisionForm,
    AllocationResolutionForm,
)
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.views.allocation_choices import (
    AllocationChoicesMixin, available_beds, compatible_allocation_rooms, rank_recommendations,
)
from apps.assignments.views.views import AssignmentServiceFormView

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.views.generic import DetailView, ListView

from apps.assignments.models import AllocationRequest, AllocationRequestMember
from apps.assignments.presentation import BuildingChoiceField, scoped_building_labels, student_search
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.forms import StyledFormMixin


class AllocationFilters(StyledFormMixin, forms.Form):
    q = forms.CharField(label="Search", max_length=100, required=False, widget=forms.TextInput(
        attrs={"type": "search", "placeholder": "Student name, ID or full request ID"},
    ))
    building = BuildingChoiceField(queryset=Building.objects.none(), required=False, empty_label="All buildings")
    request_type = forms.ChoiceField(
        label="Type", required=False, choices=[("", "All types"), *AllocationRequest.RequestType.choices],
    )
    source = forms.ChoiceField(required=False, choices=[("", "All sources"), *AllocationRequest.Source.choices])
    allocation_strategy = forms.ChoiceField(
        label="Method", required=False, choices=[("", "All methods"), *AllocationRequest.AllocationStrategy.choices],
    )
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *AllocationRequest.Status.choices])


class AllocationRequestAccessMixin:
    """Scope allocation queries to buildings the signed-in user can view."""

    login_url = "accounts:login"

    def get_queryset(self):
        actor = self.request.user
        requests = AllocationRequest.objects.select_related(
            "building__campus",
            "requested_by",
            "requested_by__staff_profile",
            "decided_by",
        )

        if AllocationPolicy.is_global_admin(actor):
            return requests

        building = AllocationPolicy.managed_building(actor)
        if building is None or not AllocationPolicy.can_view_allocation_requests(
            actor,
            building,
        ):
            raise PermissionDenied(
                "You do not have permission to view allocation requests."
            )

        # Apply the building scope before resolving a request from its URL.
        return requests.filter(building_id=building.pk)


class AllocationRequestListView(
    LoginRequiredMixin,
    AllocationRequestAccessMixin,
    ListView,
):
    """Show unfinished allocation requests first, with access to history."""

    template_name = "assignments/allocation_request_list.html"
    context_object_name = "allocation_requests"
    paginate_by = 25

    def get_queryset(self):
        requests = super().get_queryset()

        if not self.show_history:
            # A partially allocated request stays in the queue as long as
            # it has a member whose outcome is still unfinished.
            requests = requests.filter(
                pk__in=AllocationRequest.objects.unresolved().order_by().values("pk"),
            )

        filters = AllocationFilters(self.request.GET)
        actor = self.request.user
        buildings = Building.objects.select_related("campus").order_by("name", "campus__name", "pk")
        if not AllocationPolicy.is_global_admin(actor):
            buildings = buildings.filter(pk=AllocationPolicy.managed_building(actor).pk)
        filters.fields["building"].queryset = scoped_building_labels(buildings)
        self.filters = filters
        if filters.is_valid():
            search = filters.cleaned_data["q"]
            requests = requests.filter(**{
                key: value for key, value in filters.cleaned_data.items() if key != "q" and value
            })
            if search:
                matching_members = AllocationRequestMember.objects.filter(
                    allocation_request_id=OuterRef("pk"),
                ).filter(student_search(search, "student__"))
                match = Q(Exists(matching_members))
                try:
                    request_id = UUID(search.removeprefix("#"))
                except ValueError:
                    pass
                else:
                    match |= Q(pk=request_id)
                requests = requests.filter(match)
        else:
            requests = requests.none()

        return requests.annotate(**{
            f"{status.lower()}_count": Count(
                "members", filter=Q(members__status=status), distinct=True,
            ) for status in AllocationRequestMember.Status.values
        }).order_by("-created_at", "-pk")

    @property
    def show_history(self):
        """Return whether the user is viewing all requests in their scope."""
        return self.request.GET.get("scope") == "all"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["show_history"] = self.show_history
        context["filters"] = self.filters
        entry_building = self.filters.cleaned_data.get("building")
        actor = self.request.user
        if entry_building is None and not AllocationPolicy.is_global_admin(actor):
            entry_building = AllocationPolicy.managed_building(actor)
        eligible = self.filters.fields["building"].queryset.filter(
            is_active=True, campus__is_active=True, campus__university__is_active=True,
        )
        if entry_building:
            eligible = eligible.filter(pk=entry_building.pk)
        context["entry_building"] = entry_building
        context["can_allocate"] = eligible.exists()
        return context


class AllocationRequestDetailView(
    LoginRequiredMixin,
    AllocationRequestAccessMixin,
    DetailView,
):
    """Show the request, its members, their bed selections, and outcomes."""

    template_name = "assignments/allocation_request_detail.html"
    context_object_name = "allocation_request"
    pk_url_kwarg = "request_id"

    def get_queryset(self):
        members = AllocationRequestMember.objects.select_related(
            "student",
            "assigned_bed__room__floor__building__campus",
            "assignment",
        ).order_by("created_at", "pk")

        return super().get_queryset().prefetch_related(
            Prefetch("members", queryset=members),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["members"] = self.object.members.all()
        allocation = self.object
        context["campus"] = allocation.building.campus
        if allocation.source == AllocationRequest.Source.ADMINISTRATIVE:
            actor = self.request.user
            building = allocation.building
            unresolved = any(member.status in member.UNRESOLVED_STATUSES for member in context["members"])
            approve = AllocationPolicy.can_approve_allocation(actor, building)
            open_proposal = allocation.status in (
                AllocationRequest.Status.PENDING, AllocationRequest.Status.AWAITING_CONFIRMATION,
            )
            has_selection = any(
                member.status == AllocationRequestMember.Status.AWAITING_CONFIRMATION
                and member.assigned_bed_id for member in context["members"]
            )
            context.update(
                can_reject=unresolved and approve,
                can_cancel=unresolved and (approve or (
                    allocation.requested_by_id == actor.pk
                    and AllocationPolicy.can_initiate_allocation(actor, building)
                )),
                can_prepare=open_proposal and AllocationPolicy.can_initiate_allocation(actor, building),
                can_approve=open_proposal and has_selection and approve,
            )
        return context
    
class AllocationPreparationView(LoginRequiredMixin, AllocationChoicesMixin, AssignmentServiceFormView):
    """Prepare an allocation within the actor's building scope."""

    form_class = AllocationStudentsForm

    def form_valid(self, form):
        data = form.cleaned_data.copy()
        data["students"] = list(data["students"])
        return self.save_allocation(form, data)

    def save_allocation(self, form, data):
        """Pass validated inputs to the service that owns the workflow."""
        building = data.pop("building_id")

        return self.run_service(
            self.operation,
            form,
            on_success=self.redirect_to_allocation_request,
            actor=self.request.user,
            building=building,
            **data,
        )

    def redirect_to_allocation_request(self, allocation_request):
        messages.success(self.request, f"Allocation saved. {allocation_request.get_status_display()}.")
        return redirect(
            "assignments:allocation-request-detail",
            request_id=allocation_request.pk,
        )


class AutomaticGroupAllocationView(AllocationPreparationView):
    """Allocate an entire group, or the agreed subset, through the service."""

    form_class = AutomaticGroupAllocationForm
    template_name = "assignments/allocation_prepare.html"
    extra_context = {"title": "Automatic group allocation", "submit_label": "Reserve beds"}
    strategy = AllocationRequest.AllocationStrategy.AUTOMATIC
    preparation_policy = staticmethod(
        AllocationPolicy.can_execute_automatic_allocation
    )
    operation = staticmethod(
        AllocationService.execute_automatic_group_allocation
    )

    def form_valid(self, form):
        if self.has_bed_selection():
            form.add_error(None, "Automatic allocation selects beds for you.")
            return self.form_invalid(form)
        return super().form_valid(form)

    def redirect_to_allocation_request(self, reservations):
        # A successful automatic group allocation returns at least one
        # reservation. Every reservation points to the same group request.
        allocation_request = reservations[0].allocation_member.allocation_request
        return super().redirect_to_allocation_request(allocation_request)


class AdministrativeAllocationView(AllocationPreparationView):
    """Review a common roster and schedule, then execute the chosen method."""

    form_class = AdministrativeAllocationForm
    template_name = "assignments/allocation_prepare.html"
    extra_context = {"title": "New allocation", "submit_label": "Review allocation", "workspace": True}
    preparation_policy = staticmethod(AllocationPolicy.can_initiate_allocation)
    signing_salt = "assignments.administrative-recommendation"
    review = None

    @cached_property
    def preselected_student(self):
        if self.request.method == "GET":
            identifier = self.request.GET.get("student", "")
            if identifier.isascii() and identifier.isdecimal() and len(identifier) <= 18:
                return self.student_choices.filter(pk=int(identifier)).first()
        return None

    def get_initial(self):
        initial = {
            **super().get_initial(),
            "method": self.request.GET.get("method") or self.strategy or AllocationRequest.AllocationStrategy.AUTOMATIC,
        }
        if self.preselected_student:
            initial["students"] = [self.preselected_student.pk]
        return initial

    def form_valid(self, form):
        values = form.cleaned_data
        method = values["method"]
        students = list(values["students"])
        preferences = {
            field: values[field] for field in ("floor_preference", "preferred_floor", "preferred_capacity")
        }
        data = {
            key: value for key, value in values.items()
            if key not in preferences and key not in ("method", "building_id", "students")
        }
        data.update(actor=self.request.user, building=values["building_id"], students=students)
        action = "choose_room" if "choose_room" in self.request.POST else self.request.POST.get("action", "review")
        if action == "edit":
            return self.render_to_response(self.get_context_data(form=form))
        if method == AllocationRequest.AllocationStrategy.AUTOMATIC and self.has_bed_selection():
            form.add_error(None, "Automatic allocation selects beds for you.")
            return self.form_invalid(form)

        return self.run_service(
            AllocationService.review_roster, form,
            on_success=lambda roster: self.review_method(form, data, method, preferences, roster, action),
            **{key: value for key, value in data.items() if key != "notes"},
        )

    def review_method(self, form, data, method, preferences, roster, action):
        methods = AllocationRequest.AllocationStrategy
        building = data["building"]
        actor = data["actor"]
        students = data["students"]
        can_finalize = AllocationPolicy.can_confirm_selection(actor, building, method)
        self.review = {"method": methods(method), "students": students, "can_finalize": can_finalize}

        if method == methods.AUTOMATIC:
            if action == "reserve":
                return self.run_service(
                    AllocationService.execute_automatic, form,
                    on_success=lambda reservations: self.redirect_to_allocation_request(
                        reservations[0].allocation_member.allocation_request,
                    ),
                    **data,
                )
        elif method == methods.RECOMMENDED:
            rooms = rank_recommendations(
                compatible_allocation_rooms(building, roster, data["allow_partial"]), **preferences,
            )
            self.load_recommendations(rooms, roster, data, preferences)
            if action in ("save", "reserve"):
                return self.submit_recommendation(form, data, action)
        else:
            self.load_manual_inventory(data, roster, action)
            if action in ("save", "reserve"):
                mapping = self.review.get("mapping_form")
                if mapping is None:
                    form.add_error(None, "Select an available room for this roster.")
                elif mapping.is_valid():
                    return self.submit_mapping(form, data, method, mapping.selection(students), action)

        return self.render_to_response(self.get_context_data(form=form, review=self.review))

    def get_context_data(self, **kwargs):
        kwargs.setdefault("review", self.review)
        kwargs["preselected_student"] = self.preselected_student
        return super().get_context_data(**kwargs)

    def inventory_page(self, rooms):
        return Paginator(rooms, 8).get_page(self.request.POST.get("inventory_page", 1))

    def recommendation_context(self, data):
        return [
            str(data["actor"].pk), str(data["building"].pk),
            [student.pk for student in data["students"]], data["allow_partial"],
            *(str(data[key]) for key in (
                "expected_check_in", "expected_check_out", "check_in_deadline", "grace_period_days",
            )),
        ]

    def load_recommendations(self, rooms, roster, data, preferences):
        page = self.inventory_page(rooms)
        context = self.recommendation_context(data)
        students = {student.pk: student for student in data["students"]}
        for room in page:
            members = roster[room.matching_gender][:room.offered_count]
            room.options = []
            # Offer a second exact combination when the same room has spare beds.
            # Read the page's prefetched beds in inventory order.
            beds = room.allocation_beds
            if len(beds) < len(members):
                continue
            starts = [0]
            if len(beds) > len(members):
                starts.append(len(beds) - len(members))
            for start in starts:
                chosen = beds[start:start + len(members)]
                mapping = [[pk, str(bed.pk)] for pk, bed in zip(members, chosen, strict=True)]
                room.options.append({
                    "mapping": [(students[pk], bed) for pk, bed in zip(members, chosen, strict=True)],
                    "token": signing.dumps([context, mapping], salt=self.signing_salt),
                })
        self.review.update(page=page, preferences=preferences)

    def submit_recommendation(self, form, data, action):
        try:
            context, mapping = signing.loads(
                self.request.POST.get("recommendation", ""), salt=self.signing_salt, max_age=3600,
            )
            if context != self.recommendation_context(data):
                raise signing.BadSignature
        except signing.BadSignature:
            form.add_error(None, "Choose a recommendation for the current roster and schedule.")
            return self.form_invalid(form)
        return self.submit_mapping(
            form, data, AllocationRequest.AllocationStrategy.RECOMMENDED, dict(mapping), action,
        )

    def load_manual_inventory(self, data, roster, action):
        rooms = compatible_allocation_rooms(data["building"], roster, data["allow_partial"]).order_by(
            "floor__floor_number", "position", "pk",
        )
        values = self.request.POST
        floor = values.get("inventory_floor", "")[:8]
        room_position = values.get("inventory_position", "")[:8]
        for value, lookup in ((floor, "floor__floor_number"), (room_position, "position")):
            if value.isascii() and value.isdecimal():
                rooms = rooms.filter(**{lookup: int(value)})

        raw_id = values.get("choose_room") or values.get("selected_room", "")
        room = None
        if raw_id.isascii() and raw_id.isdecimal() and len(raw_id) <= 18 and action != "filter":
            room = rooms.filter(pk=int(raw_id)).first()
        if room is not None:
            self.review["room"] = room
            self.review["mapping_form"] = AllocationBedMappingForm(
                values if action in ("save", "reserve") else None,
                students=data["students"], beds=available_beds(data["building"]).for_room(room),
                allow_partial=data["allow_partial"],
            )
        self.review.update(page=self.inventory_page(rooms), floor=floor, room_position=room_position)

    def submit_mapping(self, form, data, method, mapping, action):
        operation = (
            AllocationService.finalize_selected_allocation if action == "reserve"
            else AllocationService.save_selected_proposal
        )
        return self.run_service(
            operation, form, on_success=self.redirect_to_allocation_request,
            strategy=method, selected_beds_by_student=mapping, **data,
        )


class RecommendedAllocationPreparationView(AdministrativeAllocationView):
    """Retain the recommendation entry URL with its method preselected."""

    strategy = AllocationRequest.AllocationStrategy.RECOMMENDED


class ManualAllocationPreparationView(AllocationPreparationView):
    """Save staff-selected beds for manager review."""

    form_class = GroupAllocationOptionsForm
    template_name = "assignments/allocation_prepare.html"
    extra_context = {"title": "Prepare manual allocation", "submit_label": "Save proposal"}
    strategy = AllocationRequest.AllocationStrategy.MANUAL
    preparation_policy = staticmethod(
        AllocationPolicy.can_prepare_manual_allocation
    )
    operation = staticmethod(AllocationService.prepare_manual_allocation)

    def get_selection_formset(self, building=None):
        return ManualAllocationFormSet(
            data=self.request.POST if self.request.method == "POST" else None,
            prefix="selections",
            form_kwargs={"beds": available_beds(building), "students": self.student_choices},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        if not hasattr(self, "selection_formset"):
            self.selection_formset = self.get_selection_formset(self.selected_building)

        context["selection_formset"] = self.selection_formset
        return context

    def form_valid(self, form):
        data = form.cleaned_data.copy()
        self.selection_formset = self.get_selection_formset(
            building=data["building_id"],
        )

        if not self.selection_formset.is_valid():
            return self.form_invalid(form)

        students = []
        selected_beds = {}

        for row in self.selection_formset.forms:
            if not row.cleaned_data or row.cleaned_data.get("DELETE"):
                continue

            student = row.cleaned_data["student"]
            bed = row.cleaned_data["bed"]
            students.append(student)

            if bed is not None:
                selected_beds[student.pk] = bed.pk

        # Pass every student, including those whose rows have no bed.
        # The service checks consent and keeps those members pending.
        data["students"] = students
        data["selected_beds_by_student"] = selected_beds
        return self.save_allocation(form, data)
    
class AllocationRequestActionView(
    LoginRequiredMixin,
    AllocationRequestAccessMixin,
    AssignmentServiceFormView,
):
    """Load a scoped allocation request before running a form action."""

    def get_action_queryset(self):
        return self.get_queryset()

    @cached_property
    def allocation_request(self):
        allocation_request = get_object_or_404(
            self.get_action_queryset(),
            pk=self.kwargs["request_id"],
        )

        if not self.can_act_on_request(self.request.user, allocation_request):
            raise PermissionDenied(
                "You do not have permission to perform this allocation action."
            )

        return allocation_request

    def can_act_on_request(self, actor, allocation_request):
        return self.action_policy(actor, allocation_request.building)

    def get_form_kwargs(self):
        # Resolve permission before displaying or binding the form.
        _ = self.allocation_request
        return super().get_form_kwargs()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["allocation_request"] = self.allocation_request
        return context

    def get_service_target(self):
        return {"allocation_request": self.allocation_request}

    def save_request_action(self, form, **kwargs):
        return self.run_service(
            self.operation,
            form,
            on_success=self.redirect_to_request,
            actor=self.request.user,
            **self.get_service_target(),
            **kwargs,
        )

    def redirect_to_request(self, _result):
        messages.success(self.request, "Allocation updated.")
        return redirect(
            "assignments:allocation-request-detail",
            request_id=self.allocation_request.pk,
        )


class AllocationProposalActionView(AllocationRequestActionView):
    """Restrict proposal actions to the request's saved strategy."""

    def get_action_queryset(self):
        return super().get_action_queryset().filter(
            allocation_strategy=self.strategy,
            source=AllocationRequest.Source.ADMINISTRATIVE,
        )


class RecommendedAllocationRefreshView(AllocationProposalActionView):
    """Regenerate suggested beds for the current recommended request."""

    form_class = forms.Form
    template_name = "assignments/allocation_action.html"
    extra_context = {"title": "Refresh recommendation", "submit_label": "Refresh proposal"}
    strategy = AllocationRequest.AllocationStrategy.RECOMMENDED
    action_policy = staticmethod(
        AllocationPolicy.can_prepare_recommended_allocation
    )
    operation = staticmethod(AllocationService.refresh_recommendation)

    def form_valid(self, form):
        return self.save_request_action(form)


class ManualAllocationRevisionView(AllocationProposalActionView):
    """Let staff revise a manual proposal before manager approval."""

    form_class = ManualAllocationRevisionForm
    template_name = "assignments/allocation_action.html"
    extra_context = {"title": "Revise manual allocation", "submit_label": "Save revised proposal"}
    strategy = AllocationRequest.AllocationStrategy.MANUAL
    action_policy = staticmethod(AllocationPolicy.can_prepare_manual_allocation)
    operation = staticmethod(AllocationService.revise_manual_selection)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        allocation_request = self.allocation_request

        kwargs["members"] = list(
            allocation_request.members.unresolved()
            .select_related("student")
            .order_by("created_at", "pk")
        )
        kwargs["beds"] = available_beds(allocation_request.building)

        return kwargs

    def form_valid(self, form):
        return self.save_request_action(
            form,
            selected_beds_by_student=form.selected_beds_by_student(),
        )


class AllocationProposalApprovalView(AllocationProposalActionView):
    """Send the selections the manager reviewed to the approval service."""

    form_class = AllocationProposalApprovalForm
    template_name = "assignments/allocation_action.html"
    extra_context = {"title": "Approve allocation proposal", "submit_label": "Approve and reserve beds"}

    @cached_property
    def reviewed_members(self):
        return list(
            self.allocation_request.members.awaiting_confirmation()
            .filter(assigned_bed__isnull=False)
            .select_related("student", "assigned_bed__room__floor__building__campus")
            .order_by("created_at", "pk")
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["allocation_request"] = self.allocation_request
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        if self.request.method == "GET":
            # Sign the same selections that are displayed in the template.
            initial["snapshot"] = self.form_class.make_snapshot(
                self.allocation_request,
                self.reviewed_members,
            )
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["reviewed_members"] = self.reviewed_members
        return context

    def form_valid(self, form):
        return self.save_request_action(
            form,
            expected_beds_by_student=form.cleaned_data["snapshot"],
        )


class RecommendedAllocationConfirmationView(AllocationProposalApprovalView):
    """Confirm the reviewed bed suggestions and create the reservations."""

    strategy = AllocationRequest.AllocationStrategy.RECOMMENDED
    action_policy = staticmethod(
        AllocationPolicy.can_confirm_recommended_allocation
    )
    operation = staticmethod(AllocationService.confirm_recommendation)


class ManualAllocationApprovalView(AllocationProposalApprovalView):
    """Approve the reviewed staff selections and create the reservations."""

    strategy = AllocationRequest.AllocationStrategy.MANUAL
    action_policy = staticmethod(AllocationPolicy.can_confirm_manual_allocation)
    operation = staticmethod(AllocationService.approve_manual_allocation)
    
class AllocationResolutionView(AllocationRequestActionView):
    """Resolve an administrative request that still has unfinished work."""

    form_class = AllocationResolutionForm

    def get_action_queryset(self):
        return super().get_action_queryset().unresolved().filter(
            source=AllocationRequest.Source.ADMINISTRATIVE,
        )

    def form_valid(self, form):
        return self.save_request_action(
            form,
            reason=form.cleaned_data["reason"],
        )


class AllocationRequestRejectView(AllocationResolutionView):
    """Let a scoped manager or Global Admin reject unfinished members."""

    template_name = "assignments/allocation_action.html"
    extra_context = {"title": "Reject allocation request", "submit_label": "Reject unfinished members"}
    action_policy = staticmethod(AllocationPolicy.can_approve_allocation)
    operation = staticmethod(AllocationService.reject_allocation_request)


class AllocationRequestCancelView(AllocationResolutionView):
    """Let an authorized user cancel the unfinished part of a request."""

    template_name = "assignments/allocation_action.html"
    extra_context = {"title": "Cancel allocation request", "submit_label": "Cancel unfinished members"}
    operation = staticmethod(AllocationService.cancel_allocation_request)

    def can_act_on_request(self, actor, allocation_request):
        building = allocation_request.building

        # The original requester can cancel while they still have
        # permission to initiate allocations in this building.
        return AllocationPolicy.can_approve_allocation(actor, building) or (
            allocation_request.requested_by_id == actor.pk
            and AllocationPolicy.can_initiate_allocation(actor, building)
        )


class AllocationMemberWithdrawView(AllocationRequestCancelView):
    """Withdraw one unfinished member and preserve the rest of the request."""

    template_name = "assignments/allocation_action.html"
    extra_context = {"title": "Withdraw allocation member", "submit_label": "Withdraw member"}
    operation = staticmethod(AllocationService.withdraw_allocation_member)

    @cached_property
    def allocation_member(self):
        # Resolve the member through its parent request so another request's
        # member ID cannot be used under this URL.
        return get_object_or_404(
            self.allocation_request.members.unresolved().select_related("student"),
            pk=self.kwargs["member_id"],
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        _ = self.allocation_member
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["allocation_member"] = self.allocation_member
        return context

    def get_service_target(self):
        return {"allocation_member": self.allocation_member}
