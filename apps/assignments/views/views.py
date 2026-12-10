from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db.models import DateField, Exists, ExpressionWrapper, F, Func, OuterRef, Q
from django.db.models.functions import Cast, Now
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import DetailView, FormView, ListView

from apps.assignments.lifecycle import (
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
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService, _last_check_in_date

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
from apps.core.policies.transfer_policy import TransferPolicy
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
            return redirect(
                "assignments:assignment-detail",
                assignment_id=assignment_id,
            )

        return self.run_service(
            operation,
            form,
            on_success=redirect_to_assignment,
            **kwargs,
        )
        
class AutomaticAllocationView(LoginRequiredMixin, AllocationChoicesMixin, AssignmentServiceFormView):
    """Allocate one student through the building's automatic workflow."""

    form_class = AutomaticAllocationForm
    template_name = "assignments/allocation_prepare.html"
    strategy = AllocationRequest.AllocationStrategy.AUTOMATIC
    preparation_policy = staticmethod(AllocationPolicy.can_execute_automatic_allocation)
    extra_context = {"title": "Automatic individual allocation", "submit_label": "Reserve bed"}

    def form_valid(self, form):
        data = form.cleaned_data

        def show_reservation(assignment):
            messages.success(self.request, "Reservation created.")
            return redirect("assignments:assignment-detail", assignment_id=assignment.pk)

        return self.run_service(
            AllocationService.execute_automatic_allocation,
            form,
            on_success=show_reservation,
            actor=self.request.user,
            student=data["student_id"],
            building=data["building_id"],
            expected_check_in=data["expected_check_in"],
            check_in_deadline=data["check_in_deadline"],
            expected_check_out=data["expected_check_out"],
            grace_period_days=data["grace_period_days"],
            notes=data["notes"],
        )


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
        
        
def assignments_visible_to(actor):
    """Return the Assignments this actor may find through the web views."""
    assignments = Assignment.objects.select_related(
        "student",
        "bed__room__floor__building__campus__university",
        "allocation_member__allocation_request",
    )

    if AssignmentPolicy.is_global_admin(actor):
        return assignments

    if AssignmentPolicy.is_student_account(actor):
        return assignments.filter(student__user_id=actor.pk)

    building = AssignmentPolicy.managed_building(actor)
    if building is not None and AssignmentPolicy.works_in_building(actor, building):
        return assignments.filter(bed__room__floor__building_id=building.pk)

    raise DjangoPermissionDenied("You do not have permission to view assignments.")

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
        if not personal_access:
            transfers = transfers.filter(destination_bed__room__floor__building_id=building.pk)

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
                "destination": destination if destination and
                AssignmentPolicy.can_view_assignment(actor, destination) else None,
            })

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

        context.update(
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
            transfer_source=source,
            overdue=is_reserved and local_date(assignment) > assignment.check_in_deadline,
            awaiting_expiry=is_reserved and not timely,
            departure_blocked=is_checked_in and has_open_transfer,
            actions={
                "check_in": (
                    ordinary and timely and eligible_for_arrival(assignment)
                    and AssignmentPolicy.can_check_in(actor, assignment)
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
                "request_checkout": (
                    is_checked_in
                    and pending_checkout is None
                    and AssignmentPolicy.can_request_checkout(actor, assignment)
                ),
                "decide_checkout": (
                    pending_checkout is not None
                    and AssignmentPolicy.can_resolve_checkout_request(actor, pending_checkout)
                ),
                "request_transfer": (
                    is_checked_in and not has_open_transfer and eligible_for_arrival(assignment)
                    and TransferPolicy.can_request_transfer(
                        actor,
                        source=assignment,
                        destination_building=building,
                    )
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

    def state_error(self):
        return ""

    def get(self, request, *args, **kwargs):
        error = self.state_error()
        if error:
            return self.render_to_response(
                self.get_context_data(state_error=error), status=409,
            )
        return super().get(request, *args, **kwargs)

    def check_assignment_permission(self):
        if not self.action_policy(self.request.user, self.assignment):
            raise DjangoPermissionDenied(
                "You do not have permission to perform this action."
            )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            assignment=self.assignment,
            title=self.title,
            description=self.description,
            approval_block=self.approval_block,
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
            context["description"] = "This is an early arrival. Select explicit approval before checking in."
        return context


class ReservationCancellationView(AssignmentActionView):
    """Let an authorized user cancel a reservation and record the reason."""

    form_class = ReservationCancellationForm
    title = "Cancel reservation"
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
    
class AssignmentListView(LoginRequiredMixin, ListView):
    """Show current reservations and stays, with an option to see history."""

    template_name = "assignments/assignment_list.html"
    login_url = "accounts:login"
    context_object_name = "assignments"
    paginate_by = 25

    @property
    def show_history(self):
        return self.request.GET.get("scope") == "all"

    def work_options(self):
        actor = self.request.user
        if AssignmentPolicy.is_student_account(actor):
            return {}
        options = {
            "arrivals": "Arrivals",
            "overdue": "Overdue reservations",
            "transfers": "Open transfers",
        }
        if AssignmentPolicy.is_global_admin(actor) or AssignmentPolicy.manages_building(
            actor, AssignmentPolicy.managed_building(actor),
        ):
            options.update({
                "extensions": "Deadline extensions",
                "checkout": "Checkout requests",
                "eligibility": "Eligibility reviews",
            })
        return options

    def filter_work(self, assignments, item):
        campus_date = Cast(
            Func(F("bed__room__floor__building__campus__timezone"), Now(), function="timezone"),
            DateField(),
        )
        assignments = assignments.alias(
            campus_date=campus_date,
            last_day=ExpressionWrapper(F("check_in_deadline") + F("grace_period_days"), DateField()),
        )
        reserved = Q(status=Assignment.Status.RESERVED)
        ordinary = reserved & Q(transfer_request__isnull=True)
        checked_in = Q(status=Assignment.Status.CHECKED_IN)
        timely = Q(last_day__gte=F("campus_date"))
        if item == "arrivals":
            return assignments.filter(ordinary & timely)
        if item == "overdue":
            return assignments.filter(reserved, check_in_deadline__lt=F("campus_date"))
        if item == "eligibility":
            return assignments.filter(reserved | checked_in, review_status=Assignment.ReviewStatus.PENDING)

        open_transfers = TransferRequest.objects.filter(
            source_assignment_id=OuterRef("pk"), status__in=TransferRequest.OPEN_STATUSES,
        )
        if item == "transfers":
            if not AssignmentPolicy.is_global_admin(self.request.user):
                open_transfers = open_transfers.filter(
                    destination_bed__room__floor__building_id=OuterRef("bed__room__floor__building_id"),
                )
            return assignments.filter(checked_in, Exists(open_transfers))
        if item == "extensions":
            pending = AssignmentExtension.objects.filter(
                assignment_id=OuterRef("pk"), status=AssignmentExtension.Status.PENDING,
                requested_check_in_deadline__gt=OuterRef("check_in_deadline"),
            )
            return assignments.filter(ordinary & timely, Exists(pending))
        pending = CheckoutRequest.objects.filter(
            assignment_id=OuterRef("pk"), status=CheckoutRequest.Status.PENDING,
        )
        return assignments.filter(checked_in, Exists(pending), ~Exists(open_transfers))

    def get_queryset(self):
        assignments = assignments_visible_to(self.request.user)

        if not self.show_history:
            assignments = assignments.filter(
                status__in=(
                    Assignment.Status.RESERVED,
                    Assignment.Status.CHECKED_IN,
                ),
            )

        actor = self.request.user
        work_item = self.request.GET.get("work")
        if not self.show_history and work_item in self.work_options():
            assignments = self.filter_work(assignments, work_item)
        for field, lookup in (
            ("building", "bed__room__floor__building_id"), ("room", "bed__room_id"),
            ("bed", "bed_id"), ("student", "student_id"),
        ):
            value = self.request.GET.get(field, "")
            if field == "student" and not AssignmentPolicy.is_global_admin(actor):
                continue
            if value.isascii() and value.isdecimal() and len(value) <= 18:
                assignments = assignments.filter(**{lookup: int(value)})

        return assignments.order_by("-reserved_at", "-pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["show_history"] = self.show_history
        context["self_service"] = AssignmentPolicy.is_student_account(self.request.user)
        context["work_options"] = self.work_options()
        return context
