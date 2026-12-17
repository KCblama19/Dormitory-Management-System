from datetime import timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property
from django.utils.dateparse import parse_date
from django.utils.cache import patch_vary_headers
from django.utils import timezone


from apps.accommodations.models import Building
from apps.accommodations.inventory import bed_inventory, bed_state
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
from apps.assignments.services.allocation_service import AllocationService, effective_grace_period
from apps.assignments.views.allocation_authorization import (
    AllocationAuthorizationForm, authorization_students, eligibility_issue, establish_allocation_authorization,
)
from apps.assignments.views.allocation_choices import (
    AllocationChoicesMixin, available_beds, compatible_allocation_rooms, rank_recommendations,
)
from apps.assignments.views.views import AllocationScheduleReviewView, AssignmentServiceFormView

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.views.generic import DetailView, ListView

from apps.assignments.models import AllocationRequest, AllocationRequestMember
from apps.assignments.presentation import BuildingChoiceField, scoped_building_labels, student_search
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.forms import StyledFormMixin
from apps.core.policies import AcademicPolicy
from apps.profiles.models import StudentAssignCampus, StudentBuildingPlacement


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
        context["can_review_proposals"] = AllocationPolicy.is_global_admin(actor) or (
            entry_building is not None and AllocationPolicy.can_approve_allocation(actor, entry_building)
        )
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
        context["has_assignment_slips"] = any(getattr(member, "assignment", None) for member in context["members"])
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
    
class AllocationPreparationView(LoginRequiredMixin, AllocationChoicesMixin, AllocationScheduleReviewView):
    """Prepare an allocation within the actor's building scope."""

    form_class = AllocationStudentsForm

    def form_valid(self, form):
        data = form.cleaned_data.copy()
        data["students"] = list(data["students"])
        return self.save_allocation(form, data)

    def save_allocation(self, form, data):
        """Pass validated inputs to the service that owns the workflow."""
        building = data.pop("building_id")

        return self.commit_reviewed_schedule(
            form, self.operation,
            on_success=self.redirect_to_allocation_request,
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
    template_name = "assignments/allocation_workspace.html"
    extra_context = {"title": "New allocation"}
    preparation_policy = staticmethod(AllocationPolicy.can_initiate_allocation)
    signing_salt = "assignments.administrative-recommendation"
    visible_roster_salt = "assignments.visible-roster"
    review = None
    stage = 1
    roster_notice = ""
    destination_salt = "assignments.workspace-destination"
    authorization_salt = "assignments.workspace-authorization"

    @cached_property
    def arrival_date(self):
        try:
            values = self.request.POST if self.request.method == "POST" else self.request.GET
            return parse_date(values.get("expected_check_in", ""))
        except ValueError:
            return None

    @cached_property
    def profile_placement(self):
        student = self.request.GET.get("student", "")
        if self.request.method != "GET" or not (
            student.isascii() and student.isdecimal() and len(student) <= 18
            and AllocationPolicy.is_global_admin(self.request.user)
        ):
            return None
        return StudentAssignCampus.objects.covering_date(self.arrival_date).filter(
            student_id=int(student), campus__is_active=True, campus__university__is_active=True,
        ).first()

    @cached_property
    def selected_building(self):
        request = self.request
        if request.method == "POST":
            building = super().selected_building
            return building if building and str(building.campus_id) == request.POST.get("campus") else None

        if "building_id" not in request.GET and self.profile_placement:
            designation = StudentBuildingPlacement.objects.effective_on(self.arrival_date).filter(
                campus_placement=self.profile_placement,
            ).first()
            if designation:
                return self.buildings.filter(pk=designation.building_id).first()
            return None
        if "building_id" not in request.GET and "student" in request.GET and AllocationPolicy.is_global_admin(request.user):
            return None
        return super().selected_building

    def destination_context(self):
        post = self.request.POST
        return [str(self.request.user.pk), *(
            post.get(key, "")[:24] for key in ("campus", "building_id", "expected_check_in", "check_in_deadline", "expected_check_out")
        )]

    @cached_property
    def destination_changed(self):
        if self.authorization_navigation:
            return True
        token = self.request.POST.get("workspace_destination", "")
        if not token:
            return False
        try:
            return signing.loads(token[:1000], salt=self.destination_salt) != self.destination_context()
        except signing.BadSignature:
            return True

    @property
    def candidate_search(self):
        if self.request.method == "POST":
            return self.request.POST.get("q", "")[:550].strip()
        return super().candidate_search

    @property
    def candidate_page_number(self):
        if self.request.method == "POST":
            if self.action == "find":
                return 1
            return self.request.POST.get("candidate_page", self.request.POST.get("roster_page_current"))
        return super().candidate_page_number

    @cached_property
    def roster_values(self):
        if self.request.method == "GET":
            return [str(self.preselected_student.pk)] if self.preselected_student else []
        post = self.request.POST
        submitted = post.getlist("students")
        values = list(dict.fromkeys(value[:40] for value in submitted[:51]))
        if len(submitted) > 50:
            self.roster_notice = "Select up to 50 students. Remove a selection to continue."
        if self.action == "clear_students":
            values = []
            self.roster_notice = ""
        elif "remove_student" in post:
            values = [value for value in values if value != post["remove_student"]]
        elif self.action == "select_visible":
            values = self.add_visible_students(values)
        return values

    def roster_context(self):
        data = self.request.POST if self.request.method == "POST" else self.request.GET
        building = self.selected_building
        return [
            str(self.request.user.pk), str(building.pk) if building else "", data.get("expected_check_in", "")[:10],
        ]

    def add_visible_students(self, values):
        try:
            context, visible_ids = signing.loads(
                self.request.POST.get("visible_roster", "")[:4000], salt=self.visible_roster_salt,
            )
        except signing.BadSignature:
            context, visible_ids = None, []
        if context != self.roster_context():
            self.roster_notice = "The building or arrival changed. Review this page before selecting all visible students."
            return values
        eligible_ids = set(self.candidates.filter(pk__in=visible_ids).values_list("pk", flat=True))
        if eligible_ids != set(visible_ids):
            self.roster_notice = "Some students on the page are no longer eligible. Review the updated list."
            return values
        combined = list(dict.fromkeys([*values, *map(str, visible_ids)]))
        if len(combined) > 50:
            self.roster_notice = "Selecting this page would exceed 50 students. Remove students or select fewer."
            return values
        return combined

    @property
    def action(self):
        post = self.request.POST
        if "choose_room" in post:
            return "choose_room"
        return post.get("action", "roster_page" if "candidate_page" in post else "review")

    @property
    def authorization_navigation(self):
        return "review_authorization" in self.request.POST or self.request.POST.get("action") == "confirm_authorization"

    @cached_property
    def can_authorize(self):
        return AcademicPolicy.can_create_campus_assignment(self.request.user)

    @property
    def can_authorize_on_arrival(self):
        return self.can_authorize and self.selected_building and self.arrival_date and (
            self.arrival_date >= timezone.localdate(timezone=ZoneInfo(self.selected_building.campus.timezone))
        )

    def eligibility_issues(self, invalid_ids):
        building, day = self.selected_building, self.arrival_date
        if not building or not day:
            return []
        identifiers = self.numeric_roster_ids(invalid_ids)
        if self.request.method == "GET" and self.can_authorize:
            identifiers.extend(self.numeric_roster_ids([self.request.GET.get("student", "")]))
        if not identifiers and not self.candidate_search:
            return []
        students = authorization_students(building, day, global_admin=self.can_authorize)
        students = students.exclude(pk__in=self.candidates.order_by().values("pk"))
        retained = list(students.filter(pk__in=identifiers))
        matches = []
        if self.candidate_search:
            matches = self.match_roster_search(students.exclude(pk__in=identifiers))[:15]
        return [issue for student in [*retained, *matches] if (issue := eligibility_issue(student, building, day))]

    @staticmethod
    def numeric_roster_ids(values):
        return [int(value) for value in values if value.isascii() and value.isdecimal() and len(value) <= 18]

    def review_authorization(self):
        if not self.can_authorize:
            raise PermissionDenied("Only global administrators can establish institutional authorization.")
        workspace = self.get_form()
        post = self.request.POST
        confirming = "review_authorization" not in post
        authorization_form = AllocationAuthorizationForm(post if confirming else None, prefix="authorization")

        def return_to_roster(error):
            if error:
                workspace.add_error(None, error)
            return self.render_to_response(self.get_context_data(form=workspace, roster_navigation=not error))

        if not self.can_authorize_on_arrival:
            return return_to_roster("Choose an operational destination and an expected arrival on or after today.")
        building, day = self.selected_building, self.arrival_date
        context = self.destination_context()
        if confirming:
            try:
                target, reviewed_context, operation, campus_version = signing.loads(
                    post.get("authorization_review", "")[:1200], salt=self.authorization_salt, max_age=1800,
                )
            except signing.BadSignature:
                return return_to_roster("Review the student, destination and effective date before confirming authorization.")
            if reviewed_context != context:
                return return_to_roster("The destination or schedule changed. Review authorization again.")
        else:
            identifiers = self.numeric_roster_ids([post["review_authorization"]])
            target = identifiers[0] if identifiers else None
        student = authorization_students(building, day, global_admin=True).filter(pk=target).first()
        issue = eligibility_issue(student, building, day) if student else None
        if not issue or not issue.operation or (
            confirming and [operation, campus_version] != [issue.operation, issue.campus_version]
        ):
            return return_to_roster("The student’s authorization or housing status changed. Review eligibility again.")

        if confirming and authorization_form.is_valid():
            def authorized(_result):
                eligible = set(self.candidates.filter(pk__in=self.numeric_roster_ids(self.roster_values)).values_list("pk", flat=True))
                self.roster_values = [value for value in self.roster_values if value.isdecimal() and int(value) in eligible]
                self.__dict__.pop("student_choices", None)
                messages.success(self.request, "Institutional authorization saved. Review the updated roster before choosing accommodation.")
                return self.render_to_response(self.get_context_data(form=self.get_form(), roster_navigation=True))

            return self.run_service(
                establish_allocation_authorization, workspace, on_success=authorized,
                actor=self.request.user, student_id=student.pk, building=building, day=day,
                reason=authorization_form.cleaned_data["reason"], reviewed=[operation, campus_version],
            )
        return self.render_to_response(self.get_context_data(
            form=workspace, authorization_issue=issue, authorization_form=authorization_form,
            authorization_review=signing.dumps(
                [student.pk, context, issue.operation, issue.campus_version], salt=self.authorization_salt,
            ),
            authorization_date=day,
        ))

    @property
    def recommendation_token(self):
        if self.action != "clear_beds" and not self.destination_changed:
            return self.request.POST.get("recommendation", self.request.POST.get("saved_recommendation", ""))[:12000]
        return ""

    @cached_property
    def student_choices(self):
        identifiers = self.roster_values if self.request.method == "POST" else [self.request.GET.get("student", "")]
        return self.candidates.filter(pk__in=self.numeric_roster_ids(identifiers))

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.request.method == "POST":
            data = self.request.POST.copy()
            data.setlist("students", self.roster_values)
            kwargs["data"] = data
        return kwargs

    def post(self, request, *args, **kwargs):
        if self.authorization_navigation:
            return self.review_authorization()
        if self.action in ("find", "select_visible", "clear_students", "roster_page") or "remove_student" in request.POST:
            form = self.get_form()
            # Search and pagination work while the schedule is still being filled in.
            # The roster is resolved against the current building and arrival on every render.
            return self.render_to_response(self.get_context_data(form=form, roster_navigation=True))
        return super().post(request, *args, **kwargs)

    @cached_property
    def preselected_student(self):
        if self.request.method == "GET":
            identifier = self.request.GET.get("student", "")
            if identifier.isascii() and identifier.isdecimal() and len(identifier) <= 18:
                return self.student_choices.filter(pk=int(identifier)).first()
        return None

    def get_initial(self):
        methods = AllocationRequest.AllocationStrategy
        method = self.request.GET.get("method") or self.strategy
        initial = {**super().get_initial(), "method": method if method in methods.values else methods.AUTOMATIC}
        if self.selected_building:
            initial["campus"] = self.selected_building.campus_id
        elif self.profile_placement:
            initial["campus"] = self.profile_placement.campus_id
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
            if key not in preferences and key not in ("method", "campus", "building_id", "students")
        }
        data.update(actor=self.request.user, building=values["building_id"], students=students)
        action = self.action
        if self.roster_notice or set(self.roster_values) != {str(student.pk) for student in students}:
            return self.form_invalid(form)
        if self.destination_changed and action in ("confirm_reserve", "confirm_save"):
            form.add_error(None, "The destination or schedule changed. Review the allocation again.")
            return self.form_invalid(form)
        if action == "edit":
            return self.render_to_response(self.get_context_data(form=form))
        if method == AllocationRequest.AllocationStrategy.AUTOMATIC and not self.destination_changed and (
            self.has_bed_selection() or self.recommendation_token
        ):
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
        override = data["grace_period_days"]
        days = effective_grace_period(building.campus, override)
        data["reviewed_default"] = days if override is None else None
        self.review = {
            "method": methods(method), "students": students, "can_finalize": can_finalize,
            "grace_days": days, "uses_campus_default": override is None,
            "last_day": data["check_in_deadline"] + timedelta(days=days),
        }
        if method != methods.AUTOMATIC and action in ("reserve", "confirm_reserve") and not can_finalize:
            raise PermissionDenied("You do not have permission to finalize this selection.")
        self.stage = 2
        if action in ("accommodation", "clear_beds"):
            self.review["choose_method"] = True
            return self.render_to_response(self.get_context_data(form=form))

        if method == methods.AUTOMATIC:
            self.stage = 3
            salt = "assignments.automatic-schedule-review"
            snapshot = self.recommendation_context(data)
            if action == "confirm_reserve":
                if not self.matches_review(snapshot, salt):
                    form.add_error(None, "The schedule or campus default changed. Review the allocation again.")
                    return self.form_invalid(form)
                return self.run_service(
                    AllocationService.execute_automatic, form,
                    on_success=lambda reservations: self.redirect_to_allocation_request(
                        reservations[0].allocation_member.allocation_request,
                    ),
                    **data,
                )
            self.review["exact_snapshot"] = signing.dumps(snapshot, salt=salt)
        elif method == methods.RECOMMENDED:
            rooms = rank_recommendations(
                compatible_allocation_rooms(building, roster, data["allow_partial"]), **preferences,
            )
            self.load_recommendations(rooms, roster, data, preferences)
            if action in ("review_selection", "save", "reserve", "confirm_save", "confirm_reserve"):
                return self.review_recommendation(form, data, action)
        else:
            self.load_manual_inventory(data, roster, action)
            if action in ("review_selection", "save", "reserve", "confirm_save", "confirm_reserve"):
                mapping = self.review.get("mapping_form")
                if mapping is None:
                    form.add_error(None, "Select an available room for this roster.")
                elif mapping.is_valid():
                    return self.review_exact_mapping(form, data, method, mapping.selection(students), action)

        return self.render_to_response(self.get_context_data(form=form, review=self.review))

    def get_context_data(self, **kwargs):
        roster = {str(student.pk): student for student in self.student_choices}
        values = self.roster_values
        candidate_page = list(self.candidate_page) if self.stage == 1 else []
        visible = {str(student.pk) for student in candidate_page}
        post = self.request.POST
        invalid_ids = [value for value in values if value not in roster]
        kwargs.setdefault("review", self.review)
        carries_selection = self.stage > 1 or self.saved_beds or self.recommendation_token or self.saved_room
        kwargs.update(
            current_step=self.stage,
            steps=[
                {"label": label, "state": "completed" if index < self.stage else "current" if index == self.stage else "upcoming"}
                for index, label in enumerate(("Students", "Accommodation", "Review"), 1)
            ],
            roster=[(value, roster.get(value)) for value in values],
            visible_candidates=[(student, str(student.pk) in values) for student in candidate_page],
            visible_roster=signing.dumps(
                [self.roster_context(), [student.pk for student in candidate_page]], salt=self.visible_roster_salt,
            ) if candidate_page else "",
            off_page_students=[value for value in values if value not in visible],
            roster_notice=self.roster_notice,
            has_invalid_students=bool(invalid_ids),
            eligibility_issues=self.eligibility_issues(invalid_ids) if self.stage == 1 and not kwargs.get("authorization_issue") else [],
            can_authorize_on_arrival=self.can_authorize_on_arrival,
            candidate_query=self.candidate_search,
            global_allocator=AllocationPolicy.is_global_admin(self.request.user),
            selected_recommendation=self.recommendation_token,
            saved_beds=self.saved_beds,
            saved_room=self.saved_room,
            inventory_floor="" if self.destination_changed else post.get("inventory_floor", "")[:8],
            inventory_position="" if self.destination_changed else post.get("inventory_position", "")[:8],
            workspace_destination=signing.dumps(self.destination_context(), salt=self.destination_salt) if carries_selection else "",
        )
        return super().get_context_data(**kwargs)

    @property
    def saved_room(self):
        if self.action == "clear_beds" or self.destination_changed:
            return ""
        return self.request.POST.get("selected_room", "")[:18]

    @cached_property
    def saved_beds(self):
        if "choose_room" in self.request.POST or self.action == "clear_beds" or self.destination_changed:
            return {}
        return {
            key: value[:36] for key, value in self.request.POST.items()
            if key.startswith("bed_") and key[4:].isascii() and key[4:].isdecimal()
            and len(key) <= 22 and value
        } if sum(key.startswith("bed_") for key in self.request.POST) <= 50 else {}

    def inventory_page(self, rooms):
        return Paginator(rooms, 8).get_page(self.request.POST.get("inventory_page", 1))

    def recommendation_context(self, data):
        return [
            str(data["actor"].pk), str(data["building"].pk),
            [student.pk for student in data["students"]], data["allow_partial"],
            *(str(data[key]) for key in (
                "expected_check_in", "expected_check_out", "check_in_deadline", "grace_period_days",
                "reviewed_default", "notes",
            )),
        ]

    def load_recommendations(self, rooms, roster, data, preferences):
        page = self.inventory_page(rooms)
        context = self.recommendation_context(data)
        students = {student.pk: student for student in data["students"]}
        selected = self.load_recommendation_mapping(data)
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
                retained = selected == mapping
                room.options.append({
                    "mapping": [(students[pk], bed) for pk, bed in zip(members, chosen, strict=True)],
                    "token": self.recommendation_token if retained else
                    signing.dumps([context, mapping], salt=self.signing_salt),
                    "selected": retained,
                })
        self.review.update(page=page, preferences=preferences, retained_recommendation=selected is not None)

    def load_recommendation_mapping(self, data):
        try:
            context, mapping = signing.loads(
                self.recommendation_token, salt=self.signing_salt, max_age=3600,
            )
        except signing.BadSignature:
            return None
        return mapping if context == self.recommendation_context(data) else None

    def review_recommendation(self, form, data, action):
        mapping = self.load_recommendation_mapping(data)
        if mapping is None:
            form.add_error(None, "Choose a new recommendation for the current roster and schedule. The previous selection may have expired.")
            return self.form_invalid(form)
        return self.review_exact_mapping(
            form, data, AllocationRequest.AllocationStrategy.RECOMMENDED, dict(mapping), action,
        )

    def matches_review(self, snapshot, salt):
        try:
            reviewed = signing.loads(self.request.POST.get("exact_review", ""), salt=salt, max_age=3600)
        except signing.BadSignature:
            return False
        return reviewed == snapshot

    def review_exact_mapping(self, form, data, method, mapping, action):
        snapshot = [
            self.recommendation_context(data), method,
            sorted([[student, str(bed)] for student, bed in mapping.items()]),
        ]
        salt = "assignments.administrative-exact-review"
        if action in ("confirm_save", "confirm_reserve"):
            if not self.matches_review(snapshot, salt):
                form.add_error(None, "The bed selection changed, the schedule changed, or the review expired. Review the allocation again.")
                return self.form_invalid(form)
            return self.submit_mapping(form, data, method, mapping, action.removeprefix("confirm_"))
        beds = {
            str(bed.pk): bed for bed in available_beds(data["building"]).filter(pk__in=mapping.values())
            .select_related("room__floor")
        }
        if len(beds) != len(mapping):
            form.add_error(None, "Bed availability changed. Review the available beds and choose again.")
            return self.form_invalid(form)
        self.stage = 3
        self.review["exact_snapshot"] = signing.dumps(snapshot, salt=salt)
        self.review["exact_rows"] = [
            (student, beds.get(str(mapping.get(student.pk)))) for student in data["students"]
        ]
        return self.render_to_response(self.get_context_data(form=form))

    def load_manual_inventory(self, data, roster, action):
        rooms = compatible_allocation_rooms(data["building"], roster, data["allow_partial"]).order_by(
            "floor__floor_number", "position", "pk",
        )
        values = self.request.POST
        all_rooms = rooms
        floor = "" if self.destination_changed else values.get("inventory_floor", "")[:8]
        room_position = "" if self.destination_changed else values.get("inventory_position", "")[:8]
        for value, lookup in ((floor, "floor__floor_number"), (room_position, "position")):
            if value.isascii() and value.isdecimal():
                rooms = rooms.filter(**{lookup: int(value)})

        raw_id = "" if self.destination_changed else values.get("choose_room") or self.saved_room
        room = None
        if raw_id.isascii() and raw_id.isdecimal() and len(raw_id) <= 18:
            room = all_rooms.filter(pk=int(raw_id)).first()
        if room is not None:
            compatible_students = {
                student for gender, members in roster.items()
                if getattr(room, f"compatible_{gender}") for student in members
            }
            self.review["bed_tiles"] = [
                (bed, *bed_state(bed)) for bed in bed_inventory(room.beds.all()).order_by("position")
            ]
            self.review.update(room=room)
            roster_fields = {f"bed_{student.pk}" for student in data["students"]}
            if self.saved_beds.keys() - roster_fields:
                self.review["manual_selection_conflict"] = True
            else:
                bound = action in ("review_selection", "save", "reserve", "confirm_save", "confirm_reserve")
                self.review["mapping_form"] = AllocationBedMappingForm(
                    values if bound else None, initial=self.saved_beds,
                    students=data["students"], beds=available_beds(data["building"]).for_room(room),
                    allow_partial=data["allow_partial"], compatible_students=compatible_students,
                )
                available_ids = {str(bed.pk) for bed in room.allocation_beds}
                self.review["stale_beds"] = any(value not in available_ids for value in self.saved_beds.values())
        positions = all_rooms
        if floor.isascii() and floor.isdecimal():
            positions = positions.filter(floor__floor_number=int(floor))
        self.review.update(
            page=self.inventory_page(rooms), floor=floor, room_position=room_position,
            floors=all_rooms.order_by("floor__floor_number").values_list("floor__floor_number", flat=True).distinct(),
            room_positions=positions.order_by("position").values_list("position", flat=True).distinct(),
        )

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

    def render_to_response(self, context, **response_kwargs):
        if self.request.method == "GET" and self.request.headers.get("X-Record-Drawer") == "allocation-proposal":
            response = self.response_class(
                request=self.request, template="assignments/allocation_approval_drawer.html",
                context=context, **response_kwargs,
            )
        else:
            response = super().render_to_response(context, **response_kwargs)
        patch_vary_headers(response, ["X-Record-Drawer"])
        return response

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
