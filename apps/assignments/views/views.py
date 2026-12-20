from datetime import timedelta
from urllib.parse import urlsplit

from django import forms
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db.models import Case, Exists, OuterRef, Prefetch, Q, Value, When
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, FormView, ListView

from apps.accommodations.models import Building, Campus
from apps.assignments.presentation import BuildingChoiceField, CampusChoiceField, scoped_building_labels, student_search
from apps.core.forms import StyledFormMixin
from apps.assignments.selectors import (
    assignment_work_options,
    assignments_visible_to,
    filter_assignment_work,
    visible_source_transfers,
)
from apps.assignments.lifecycle import (
    accommodation_entry_actions,
    eligible_for_arrival,
    is_ordinary_reservation,
    local_date,
    transfer_actions,
    within_grace,
)

# MODELS
from apps.assignments.models import (
    Assignment,
    AssignmentExtension, 
    CheckoutRequest,
    TransferRequest,
)
from apps.assignments.models import AllocationRequest

# ASSIGNMENT FORMS
from apps.assignments.forms import (
    AssignmentCheckInForm,
    AutomaticAllocationForm,
    ReservationCancellationForm,
    AssignmentExtensionRequestForm,
    CheckoutDecisionForm,
    CheckoutRequestForm,
    WorkflowDecisionForm,
    AssignmentEligibilityDecisionForm,
    AssignmentTerminationForm
)

# SERVICES
from apps.assignments.services.allocation_service import AllocationService, _validate_dates, effective_grace_period
from apps.assignments.services.assignment_service import AssignmentService, _campus_local_date, _last_check_in_date

# DJANGO EXCEPTIONS
from django.core.exceptions import ValidationError as DjangoValidationError

# APPLICATION EXCEPTIONS
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)

# APPLICATION POLICIES
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.bookings.selectors import student_discovery_scope
from apps.assignments.views.allocation_choices import AllocationChoicesMixin



class AssignmentServiceFormView(FormView):
    """Run a service operation and show its business errors on the form."""

    success_message = ""

    def run_service(self, operation, form, *, on_success, **kwargs):
        try:
            result = operation(**kwargs)
        except PermissionDenied as exc:
            raise DjangoPermissionDenied(str(exc)) from exc
        except NotFoundError as exc:
            raise Http404(str(exc)) from exc
        except (ConflictError, ValidationError) as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        return on_success(result)

    def save_assignment(self, operation, form, *, redirect_assignment_id=None, **kwargs):
        """Run an Assignment operation and return to its detail page."""

        def redirect_to_assignment(result):
            assignment_id = (
                result.pk if redirect_assignment_id is None else redirect_assignment_id
            )
            if self.success_message:
                messages.success(self.request, self.success_message)
            target = assignment_queue_return(self.request) or reverse(
                "assignments:assignment-detail", args=[assignment_id],
            )
            if self.request.headers.get("X-Record-Drawer") == "housing-action":
                return JsonResponse({"location": target})
            return redirect(
                target,
            )

        return self.run_service(
            operation,
            form,
            on_success=redirect_to_assignment,
            **kwargs,
        )
        
class AllocationScheduleReviewView(AssignmentServiceFormView):
    """Review schedules on the individual, group and manual legacy entry routes."""

    def commit_reviewed_schedule(self, form, operation, *, on_success, building, **data):
        students = data.get("students")
        if students is not None and data.get("allow_partial") and len(students) == 1:
            form.add_error(None, "Partial allocation is available only for groups.")
            return self.form_invalid(form)
        campus = building.campus
        override = data["grace_period_days"]
        days = effective_grace_period(campus, override)
        deadline = data["check_in_deadline"]
        try:
            _validate_dates(
                expected_check_in=data["expected_check_in"],
                expected_check_out=data["expected_check_out"],
                check_in_deadline=deadline,
                grace_period_days=days,
                local_today=_campus_local_date(campus, timezone.now()),
            )
        except ValidationError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        # Re-run all input validation on confirmation. Bind the review to
        # the exact server-rendered form payload, including manual bed rows.
        fields = sorted(
            (name, values) for name, values in self.request.POST.lists()
            if name not in ("csrfmiddlewaretoken", "schedule_review", "edit_schedule")
        )
        snapshot = [str(self.request.user.pk), self.request.path, days, [list(pair) for pair in fields]]
        salt = "assignments.allocation-schedule"
        if self.request.POST.get("edit_schedule"):
            return self.render_to_response(self.get_context_data(form=form))
        signature = self.request.POST.get("schedule_review")
        if not signature:
            return self.render_to_response(self.get_context_data(
                form=form, schedule_review=signing.dumps(snapshot, salt=salt),
                review={
                    "grace_days": days, "uses_campus_default": override is None,
                    "last_day": deadline + timedelta(days=days),
                },
                review_post_fields=fields,
            ))
        try:
            reviewed = signing.loads(signature, salt=salt, max_age=3600)
        except signing.BadSignature:
            reviewed = None
        if reviewed != snapshot:
            form.add_error(None, "The schedule or campus default changed. Review the allocation again.")
            return self.form_invalid(form)
        return self.run_service(
            operation, form, on_success=on_success, actor=self.request.user,
            building=building, reviewed_default=days, **data,
        )


class AutomaticAllocationView(LoginRequiredMixin, AllocationChoicesMixin, AllocationScheduleReviewView):
    """Allocate one student using system-selected beds."""

    form_class = AutomaticAllocationForm
    template_name = "assignments/allocation_prepare.html"
    strategy = AllocationRequest.AllocationStrategy.AUTOMATIC
    preparation_policy = staticmethod(AllocationPolicy.can_execute_automatic_allocation)
    extra_context = {"title": "Automatic individual allocation", "submit_label": "Reserve bed"}

    def form_valid(self, form):
        if self.has_bed_selection():
            form.add_error(None, "Automatic allocation selects beds for you.")
            return self.form_invalid(form)
        data = form.cleaned_data

        def show_reservation(assignment):
            messages.success(self.request, "Reservation created.")
            return redirect("assignments:assignment-detail", assignment_id=assignment.pk)

        return self.commit_reviewed_schedule(
            form, AllocationService.execute_automatic_allocation,
            on_success=show_reservation,
            student=data["student_id"],
            building=data["building_id"],
            expected_check_in=data["expected_check_in"],
            check_in_deadline=data["check_in_deadline"],
            expected_check_out=data["expected_check_out"],
            grace_period_days=data["grace_period_days"],
            notes=data["notes"],
        )


def assignment_queue_return(request):
    """Accept only a local return URL for the assignment directory."""
    raw = request.GET.get("queue", "")
    if any(char in raw for char in ("\\", "\r", "\n", "\t")):
        return ""
    try:
        target = urlsplit(raw)
    except ValueError:
        return ""
    if target.path not in {reverse("assignments:assignment-list"), reverse("assignments:reception")} or raw.startswith("//"):
        return ""
    if target.scheme or target.netloc or target.fragment:
        return ""
    return target.geturl()


class AssignmentAccessMixin:
    """Load an Assignment from the signed-in user's permitted scope."""

    def dispatch(self, request, *args, **kwargs):
        self.assignment = get_object_or_404(
            assignments_visible_to(request.user),
            pk=kwargs["assignment_id"],
        )

        if not AssignmentPolicy.can_view_assignment(request.user, self.assignment):
            raise Http404("Assignment not found.")

        self.check_assignment_permission()
        return super().dispatch(request, *args, **kwargs)

    def check_assignment_permission(self):
        """Allow lifecycle views to require permission for a specific action."""
        
        
class AssignmentDetailView(LoginRequiredMixin, AssignmentAccessMixin, DetailView):
    """Show an Assignment, its pending requests, and the actor's actions."""

    model = Assignment
    login_url = "accounts:login"
    template_name = "assignments/assignment_detail.html"
    context_object_name = "assignment"

    def get_object(self, queryset=None):
        return self.assignment

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        actor = self.request.user
        assignment = self.object
        building = assignment.bed.room.floor.building

        extensions = list(assignment.extensions.order_by("-created_at"))
        checkouts = list(assignment.checkout_requests.order_by("-created_at"))
        pending_extension = next(
            (item for item in extensions if item.status == AssignmentExtension.Status.PENDING),
            None,
        )
        pending_checkout = next(
            (item for item in checkouts if item.status == CheckoutRequest.Status.PENDING),
            None,
        )
        transfers = assignment.transfer_requests.select_related(
            "destination_bed__room__floor__building__campus",
            "destination_assignment__bed__room__floor__building__campus",
            "destination_assignment__student",
        ).order_by("-created_at")
        personal_access = (
            AssignmentPolicy.is_global_admin(actor) or AssignmentPolicy.is_student_account(actor)
        )
        transfers = visible_source_transfers(transfers, actor)

        has_open_transfer = assignment.transfer_requests.filter(
            status__in=TransferRequest.OPEN_STATUSES,
        ).exists()
        transfer_rows = []
        for transfer in transfers:
            transfer.source_assignment = assignment
            destination = getattr(transfer, "destination_assignment", None)
            transfer_rows.append({
                "record": transfer,
                "actions": transfer_actions(actor, transfer),
                "is_open": transfer.status in TransferRequest.OPEN_STATUSES,
                "destination": destination if destination and
                AssignmentPolicy.can_view_assignment(actor, destination) else None,
            })
        open_transfer_rows = [row for row in transfer_rows if row["is_open"]]
        closed_extensions = [item for item in extensions if item != pending_extension]
        closed_checkouts = [item for item in checkouts if item != pending_checkout]
        closed_transfer_rows = [row for row in transfer_rows if not row["is_open"]]

        source = None
        if assignment.transfer_request_id:
            origin = assignment.transfer_request.source_assignment
            same_building = origin.bed.room.floor.building_id == building.pk
            if (personal_access or same_building) and AssignmentPolicy.can_view_assignment(actor, origin):
                source = origin

        is_reserved = assignment.status == Assignment.Status.RESERVED
        is_checked_in = assignment.status == Assignment.Status.CHECKED_IN
        ordinary = is_ordinary_reservation(assignment)
        timely = within_grace(assignment)
        placement_mismatch = False
        if (is_checked_in or ordinary) and (
            AssignmentPolicy.is_global_admin(actor) or AssignmentPolicy.works_in_building(actor, building)
        ):
            from apps.profiles.models import StudentBuildingPlacement
            placement_mismatch = not StudentBuildingPlacement.objects.effective_on(local_date(assignment)).filter(
                campus_placement__student_id=assignment.student_id, building=building,
            ).exists()

        context.update(
            placement_mismatch=placement_mismatch,
            queue_return=assignment_queue_return(self.request),
            campus=building.campus,
            last_check_in_date=_last_check_in_date(assignment),
            can_view_staff_details=AllocationPolicy.can_view_allocation_requests(actor, building),
            can_view_inventory=AssignmentPolicy.is_global_admin(actor)
            or AssignmentPolicy.works_in_building(actor, building),
            show_student_profile=AssignmentPolicy.is_global_admin(actor),
            pending_extension=pending_extension,
            pending_checkout=pending_checkout,
            extensions=extensions,
            checkouts=checkouts,
            transfer_rows=transfer_rows,
            open_transfer_rows=open_transfer_rows,
            request_groups=(
                {
                    "title": "Open requests",
                    "extensions": [pending_extension] if pending_extension else [],
                    "checkouts": [pending_checkout] if pending_checkout else [],
                    "transfers": open_transfer_rows,
                },
                {
                    "title": "Past requests",
                    "extensions": closed_extensions,
                    "checkouts": closed_checkouts,
                    "transfers": closed_transfer_rows,
                },
            ),
            transfer_source=source,
            overdue=is_reserved and local_date(assignment) > assignment.check_in_deadline,
            awaiting_expiry=is_reserved and not timely,
            arrival_blocked=is_reserved and not eligible_for_arrival(assignment),
            departure_blocked=is_checked_in and has_open_transfer,
            actions={
                **accommodation_entry_actions(
                    actor, assignment, has_open_transfer=has_open_transfer, pending_checkout=pending_checkout,
                ),
                "cancel_reservation": (
                    ordinary
                    and AssignmentPolicy.can_cancel_reservation(actor, assignment)
                ),
                "request_extension": (
                    ordinary and timely
                    and pending_extension is None
                    and AssignmentPolicy.can_request_extension(actor, assignment)
                ),
                "decide_extension": (
                    pending_extension is not None
                    and AssignmentPolicy.can_decide_extension(actor, pending_extension)
                ),
                "decide_eligibility": (
                    (is_reserved or is_checked_in)
                    and assignment.review_status == Assignment.ReviewStatus.PENDING
                    and AssignmentPolicy.can_review_eligibility(actor, assignment)
                ),
                "terminate": (
                    is_checked_in and not has_open_transfer
                    and AssignmentPolicy.can_terminate_assignment(actor, assignment)
                ),
            },
        )
        return context
    
    
class AssignmentActionView(
    LoginRequiredMixin,
    AssignmentAccessMixin,
    AssignmentServiceFormView,
):
    """Handle a form that performs one Assignment lifecycle action."""

    login_url = "accounts:login"
    template_name = "assignments/lifecycle_form.html"
    description = ""
    approval_block = ""
    submit_label = ""
    destructive = False

    def state_error(self):
        return ""

    def get(self, request, *args, **kwargs):
        error = self.state_error()
        if error:
            return self.render_to_response(
                self.get_context_data(state_error=error), status=409,
            )
        return super().get(request, *args, **kwargs)

    def form_invalid(self, form):
        response = super().form_invalid(form)
        if self.request.headers.get("X-Record-Drawer") == "housing-action":
            response.status_code = 422
        return response

    def check_assignment_permission(self):
        if not self.action_policy(self.request.user, self.assignment):
            raise DjangoPermissionDenied(
                "You do not have permission to perform this action."
            )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            assignment=self.assignment,
            queue_return=assignment_queue_return(self.request),
            title=self.title,
            description=self.description,
            approval_block=self.approval_block,
            campus=self.assignment.bed.room.floor.building.campus,
            last_check_in_date=_last_check_in_date(self.assignment),
            submit_label=self.submit_label or self.title,
            destructive=self.destructive,
        )
        return context

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if self.approval_block:
            form.fields["approve"].choices = [("", "Select a decision"), ("reject", "Reject")]
        return form

    def form_valid(self, form):
        """Run the action against the Assignment loaded from the URL."""
        return self.save_assignment(
            self.operation,
            form,
            redirect_assignment_id=self.assignment.pk,
            actor=self.request.user,
            assignment=self.assignment,
            **form.cleaned_data,
        )

class AssignmentCheckInView(AssignmentActionView):
    """Let authorized staff check a student into a reserved bed."""

    form_class = AssignmentCheckInForm
    title = "Check in"
    description = "Record the student’s physical arrival. The exact reserved bed becomes occupied."
    success_message = "Check-in recorded."
    action_policy = staticmethod(AssignmentPolicy.can_check_in)
    operation = staticmethod(AssignmentService.check_in)

    def state_error(self):
        if not is_ordinary_reservation(self.assignment):
            return "Check-in requires an ordinary reservation. Complete moves through the transfer."
        if not within_grace(self.assignment):
            return "The check-in deadline and grace period have passed."
        if not eligible_for_arrival(self.assignment):
            return "Check-in requires an eligible student and a clear eligibility review."
        return ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if local_date(self.assignment) < self.assignment.expected_check_in:
            context["description"] += " This is an early arrival and also requires explicit approval."
        return context

    def form_valid(self, form):
        # Confirmation belongs to the physical-arrival form. The service
        # continues to enforce the existing arrival rules under lock.
        del form.cleaned_data["arrival_confirmed"]
        return super().form_valid(form)


class ReservationCancellationView(AssignmentActionView):
    """Let an authorized user cancel a reservation and record the reason."""

    form_class = ReservationCancellationForm
    title = "Cancel reservation"
    destructive = True
    success_message = "Reservation cancelled."
    description = "Cancelling releases the reserved bed and keeps the assignment in history."
    action_policy = staticmethod(AssignmentPolicy.can_cancel_reservation)
    operation = staticmethod(AssignmentService.cancel_reservation)

    def state_error(self):
        if not is_ordinary_reservation(self.assignment):
            return "Only ordinary reservations can be cancelled here. Resolve moves through the transfer."
        return ""
    
    
class AssignmentExtensionRequestView(AssignmentActionView):
    """Let the student request a later deadline for their reservation."""

    form_class = AssignmentExtensionRequestForm
    title = "Request deadline extension"
    success_message = "Deadline extension requested."
    description = "The current deadline still applies while your request is pending."
    action_policy = staticmethod(AssignmentPolicy.can_request_extension)
    operation = staticmethod(AssignmentService.request_extension)

    def state_error(self):
        if not is_ordinary_reservation(self.assignment) or not within_grace(self.assignment):
            return "Deadline extensions require an ordinary reservation still within its grace period."
        if self.assignment.extensions.filter(status=AssignmentExtension.Status.PENDING).exists():
            return "This assignment already has a pending extension."
        return ""


class CheckoutRequestView(AssignmentActionView):
    """Let the student request checkout from their current stay."""

    form_class = CheckoutRequestForm
    title = "Request checkout"
    success_message = "Checkout requested."
    description = "Your bed stays assigned until a manager verifies your departure and approves checkout."
    action_policy = staticmethod(AssignmentPolicy.can_request_checkout)
    operation = staticmethod(AssignmentService.request_checkout)

    def state_error(self):
        if self.assignment.status != Assignment.Status.CHECKED_IN:
            return "Checkout requires a checked-in assignment."
        if self.assignment.checkout_requests.filter(status=CheckoutRequest.Status.PENDING).exists():
            return "This assignment already has a pending checkout request."
        return ""


class AssignmentWorkflowDecisionView(AssignmentActionView):
    """Load a workflow request from the Assignment shown in the URL."""

    assignment_lookup = "assignment_id"

    def state_error(self):
        if self.workflow_request.status != self.request_model.Status.PENDING:
            return "This request has already been resolved."
        return ""

    def check_assignment_permission(self):
        try:
            self.workflow_request = get_object_or_404(
                self.request_model,
                pk=self.kwargs["request_id"],
                **{self.assignment_lookup: self.assignment.pk},
            )
        except (DjangoValidationError, ValueError, OverflowError) as exc:
            raise Http404("Assignment request not found.") from exc

        if not self.can_perform_workflow_action():
            raise DjangoPermissionDenied(
                "You do not have permission to perform this action."
            )

    def can_perform_workflow_action(self):
        """Check the policy for this workflow record."""
        return self.action_policy(self.request.user, self.workflow_request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["workflow_request"] = self.workflow_request
        return context

    def form_valid(self, form):
        return self.save_assignment(
            self.operation,
            form,
            redirect_assignment_id=self.assignment.pk,
            actor=self.request.user,
            **{self.request_argument: self.workflow_request},
            **form.cleaned_data,
        )


class AssignmentExtensionDecisionView(AssignmentWorkflowDecisionView):
    """Let an authorized reviewer approve or reject a deadline extension."""

    form_class = WorkflowDecisionForm
    title = "Decide deadline extension"
    submit_label = "Record extension decision"
    description = "Approval moves the check-in deadline to the requested date. Rejection keeps the existing deadline."
    success_message = "Extension decision recorded."
    request_model = AssignmentExtension
    request_argument = "extension"
    action_policy = staticmethod(AssignmentPolicy.can_decide_extension)
    operation = staticmethod(AssignmentService.decide_extension)

    @property
    def approval_block(self):
        if not is_ordinary_reservation(self.assignment) or not within_grace(self.assignment):
            return "The reservation can no longer be extended. The request can be rejected."
        if self.workflow_request.requested_check_in_deadline <= self.assignment.check_in_deadline:
            return "The requested deadline is no longer later than the current deadline."
        return ""


class CheckoutDecisionView(AssignmentWorkflowDecisionView):
    """Let an authorized reviewer decide a checkout request."""

    form_class = CheckoutDecisionForm
    title = "Decide checkout"
    submit_label = "Record checkout decision"
    success_message = "Checkout decision recorded."
    description = "Confirm physical departure before approving checkout and releasing the bed."
    request_model = CheckoutRequest
    request_argument = "checkout_request"
    action_policy = staticmethod(AssignmentPolicy.can_resolve_checkout_request)
    operation = staticmethod(AssignmentService.resolve_checkout_request)

    @property
    def approval_block(self):
        if self.assignment.status != Assignment.Status.CHECKED_IN:
            return "The stay has ended. The request can be rejected."
        if self.assignment.transfer_requests.filter(status__in=TransferRequest.OPEN_STATUSES).exists():
            return "Resolve the open transfer before approving checkout."
        return ""
    
class AssignmentEligibilityDecisionView(AssignmentActionView):
    """Let a scoped Building Manager or Global Admin decide the review."""

    form_class = AssignmentEligibilityDecisionForm
    title = "Decide eligibility review"
    submit_label = "Record eligibility decision"
    success_message = "Eligibility review recorded."
    description = "This decision applies to the assignment. The student profile and existing occupancy are retained."
    action_policy = staticmethod(AssignmentPolicy.can_review_eligibility)
    operation = staticmethod(AssignmentService.decide_eligibility_review)

    def state_error(self):
        if self.assignment.status not in (Assignment.Status.RESERVED, Assignment.Status.CHECKED_IN):
            return "Eligibility review requires an active assignment."
        if self.assignment.review_status != Assignment.ReviewStatus.PENDING:
            return "This assignment has no pending eligibility review."
        return ""


class AssignmentTerminationView(AssignmentActionView):
    """End a checked-in stay through the Assignment service."""

    form_class = AssignmentTerminationForm
    title = "Terminate assignment"
    destructive = True
    success_message = "Assignment terminated."
    description = "Termination releases the bed after confirmed departure and keeps the assignment in history."
    action_policy = staticmethod(AssignmentPolicy.can_terminate_assignment)
    operation = staticmethod(AssignmentService.terminate_assignment)

    def state_error(self):
        if self.assignment.status != Assignment.Status.CHECKED_IN:
            return "Termination requires a checked-in assignment."
        if self.assignment.transfer_requests.filter(status__in=TransferRequest.OPEN_STATUSES).exists():
            return "Resolve the open transfer before terminating this assignment."
        return ""
    
class AssignmentFilters(StyledFormMixin, forms.Form):
    status = forms.ChoiceField(required=False)
    campus = CampusChoiceField(queryset=Campus.objects.none(), required=False, empty_label="All campuses")
    building = BuildingChoiceField(queryset=Building.objects.none(), required=False, empty_label="All buildings")
    q = forms.CharField(label="Student search", max_length=100, required=False, widget=forms.TextInput(
        attrs={"type": "search", "placeholder": "Student name or ID"},
    ))

    def __init__(self, data, *, actor, history):
        super().__init__(data)
        statuses = Assignment.Status.choices if history else [
            (status.value, status.label) for status in (Assignment.Status.RESERVED, Assignment.Status.CHECKED_IN)
        ]
        self.fields["status"].choices = [("", "All statuses"), *statuses]
        if AssignmentPolicy.is_global_admin(actor):
            self.fields["building"].queryset = scoped_building_labels(Building.objects.order_by(
                "name", "campus__name", "pk",
            ))
            self.fields["campus"].queryset = Campus.objects.select_related("university").annotate(
                label_collision=Exists(Campus.objects.filter(name=OuterRef("name")).exclude(pk=OuterRef("pk"))),
            ).order_by("name", "pk")
        else:
            del self.fields["building"]
            del self.fields["campus"]
        if AssignmentPolicy.is_student_account(actor):
            del self.fields["q"]


class AssignmentListView(LoginRequiredMixin, ListView):
    """Show current reservations and stays, with an option to see history."""

    template_name = "assignments/assignment_list.html"
    login_url = "accounts:login"
    context_object_name = "assignments"
    paginate_by = 25

    @property
    def show_history(self):
        return self.request.GET.get("scope") == "all"

    def get_queryset(self):
        assignments = assignments_visible_to(self.request.user)
        actor = self.request.user
        self.self_service = AssignmentPolicy.is_student_account(actor)
        self.work_options = assignment_work_options(actor)
        work_item = self.request.GET.get("work")
        self.work_item = work_item if not self.show_history and work_item in self.work_options else ""
        student_current = self.self_service and not self.show_history
        active = (Assignment.Status.RESERVED, Assignment.Status.CHECKED_IN)

        if not self.show_history:
            assignments = assignments.filter(status__in=active)
        elif self.self_service:
            assignments = assignments.select_related("allocation_member__allocation_request").exclude(status__in=active).annotate(
                completed_transfer=Exists(TransferRequest.objects.filter(
                    source_assignment_id=OuterRef("pk"), status=TransferRequest.Status.COMPLETED,
                )),
            )

        self.filters = AssignmentFilters(self.request.GET, actor=actor, history=self.show_history)
        if not self.filters.is_valid():
            return assignments.none()
        values = self.filters.cleaned_data
        if values["status"]:
            assignments = assignments.filter(status=values["status"])
        if values.get("q"):
            assignments = assignments.filter(student_search(values["q"], "student__"))
        if values.get("campus"):
            assignments = assignments.filter(bed__room__floor__building__campus=values["campus"])
        if values.get("building"):
            assignments = assignments.filter(bed__room__floor__building=values["building"])
        if self.work_item:
            assignments = filter_assignment_work(assignments, self.work_item, actor)
        for field, lookup in (
            ("building", "bed__room__floor__building_id"), ("room", "bed__room_id"),
            ("bed", "bed_id"), ("student", "student_id"),
        ):
            value = self.request.GET.get(field, "")
            if field == "student" and not AssignmentPolicy.is_global_admin(actor):
                continue
            if field == "building" and "building" in self.filters.fields:
                continue
            if not value:
                continue
            if not (value.isascii() and value.isdecimal() and len(value) <= 18):
                return assignments.none()
            assignments = assignments.filter(**{lookup: int(value)})

        if self.work_item == "transfers" or student_current:
            transfers = visible_source_transfers(
                TransferRequest.objects.filter(status__in=TransferRequest.OPEN_STATUSES),
                actor,
            ).select_related(
                "destination_bed__room__floor__building__campus",
                "destination_assignment__bed__room__floor__building__campus",
            )
            assignments = assignments.prefetch_related(
                Prefetch("transfer_requests", queryset=transfers, to_attr="open_transfers"),
            )
        if self.work_item == "extensions" or student_current:
            assignments = assignments.prefetch_related(Prefetch(
                "extensions",
                queryset=AssignmentExtension.objects.filter(status=AssignmentExtension.Status.PENDING),
                to_attr="open_extensions",
            ))
        if self.work_item == "checkout" or student_current:
            assignments = assignments.prefetch_related(Prefetch(
                "checkout_requests",
                queryset=CheckoutRequest.objects.filter(status=CheckoutRequest.Status.PENDING),
                to_attr="open_checkouts",
            ))
        if student_current:
            return assignments.select_related("allocation_member__allocation_request").order_by(
                Case(When(status=Assignment.Status.CHECKED_IN, then=Value(0)), default=Value(1)),
                "-reserved_at", "-pk",
            )
        return assignments.order_by("-reserved_at", "-pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["show_history"] = self.show_history
        context["queue_return"] = self.request.get_full_path()
        context["filters"] = self.filters
        context["show_building_filter"] = "building" in self.filters.fields
        if not context["show_building_filter"]:
            context["scope_building"] = self.request.GET.get("building")
        context["self_service"] = self.self_service
        context["work_options"] = self.work_options
        context["work_item"] = self.work_item
        context["work_title"] = self.work_options.get(self.work_item)
        assignments = list(context["assignments"])
        if self.self_service and not self.show_history:
            context["history_preview"] = assignments_visible_to(self.request.user).exclude(
                status__in=(Assignment.Status.RESERVED, Assignment.Status.CHECKED_IN),
            ).annotate(
                completed_transfer=Exists(TransferRequest.objects.filter(
                    source_assignment_id=OuterRef("pk"), status=TransferRequest.Status.COMPLETED,
                )),
            ).select_related("allocation_member__allocation_request").order_by("-reserved_at", "-pk")[:5]
        if self.self_service and not self.show_history and not assignments:
            _, _, scope, has_future = student_discovery_scope(self.request.user.student)
            context["can_discover"] = scope == "current" or has_future
        for assignment in assignments:
            if assignment.status == Assignment.Status.RESERVED:
                assignment.last_check_in_date = _last_check_in_date(assignment)
                today = local_date(assignment)
                assignment.overdue = today > assignment.check_in_deadline
                assignment.awaiting_expiry = today > assignment.last_check_in_date
                assignment.arrival_blocked = not eligible_for_arrival(assignment)
                assignment.can_check_in = (
                    is_ordinary_reservation(assignment) and not assignment.awaiting_expiry
                    and not assignment.arrival_blocked
                    and AssignmentPolicy.can_check_in(self.request.user, assignment)
                )
            if self.self_service and not self.show_history:
                assignment.student_actions = accommodation_entry_actions(
                    self.request.user, assignment,
                    has_open_transfer=bool(assignment.open_transfers),
                    pending_checkout=next(iter(assignment.open_checkouts), None),
                )
                assignment.can_request_extension = (
                    is_ordinary_reservation(assignment) and not assignment.awaiting_expiry
                    and not assignment.open_extensions
                    and AssignmentPolicy.can_request_extension(self.request.user, assignment)
                )
            for transfer in getattr(assignment, "open_transfers", ()):
                transfer.source_assignment = assignment
                if self.work_item == "transfers":
                    transfer.available_actions = transfer_actions(self.request.user, transfer)
        return context
