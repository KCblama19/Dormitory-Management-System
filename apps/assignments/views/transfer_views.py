from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.utils.dateparse import parse_date
from django.utils.functional import cached_property

from apps.assignments.lifecycle import eligible_for_arrival, transfer_action_state
from apps.assignments.forms import (
    TransferCancellationForm,
    TransferCancellationRequestForm,
    TransferCompletionForm,
    TransferDecisionForm,
    TransferRequestForm,
)
from apps.assignments.models import Assignment, TransferRequest
from apps.assignments.selectors import transfer_destination_beds
from apps.assignments.services.assignment_service import _last_check_in_date
from apps.assignments.services.transfer_service import TransferService
from apps.assignments.views.views import (
    AssignmentActionView,
    AssignmentWorkflowDecisionView,
)
from apps.core.policies.transfer_policy import TransferPolicy


class TransferRequestView(AssignmentActionView):
    """Let an authorized user request a move from the current Assignment."""

    form_class = TransferRequestForm
    title = "Request transfer"
    description = "The current bed stays assigned. The destination is reserved only after approval."
    success_message = "Transfer requested."
    location_fields = (
        ("destination_campus", "Campus", "room__floor__building__campus_id"),
        ("destination_building", "Building", "room__floor__building_id"),
        ("destination_floor", "Floor", "room__floor_id"),
        ("destination_room", "Room", "room_id"),
    )

    def check_assignment_permission(self):
        source_building = self.assignment.bed.room.floor.building

        if not TransferPolicy.can_request_transfer(
            self.request.user,
            source=self.assignment,
            destination_building=source_building,
        ):
            raise DjangoPermissionDenied(
                "You do not have permission to request a transfer for this assignment."
            )

    def state_error(self):
        if self.assignment.status != Assignment.Status.CHECKED_IN:
            return "A transfer requires a checked-in source assignment."
        if not eligible_for_arrival(self.assignment):
            return "A transfer requires an eligible student and a clear eligibility review."
        if self.assignment.transfer_requests.filter(status__in=TransferRequest.OPEN_STATUSES).exists():
            return "This assignment already has an open transfer."
        return ""

    @cached_property
    def destination_date(self):
        raw = (
            self.request.POST.get("requested_move_date", "") if self.request.method == "POST"
            else self.request.GET.get("requested_move_date", "")
        )
        try:
            return parse_date(raw)
        except ValueError:
            return None

    @cached_property
    def destination_beds(self):
        return transfer_destination_beds(self.request.user, self.assignment, self.destination_date)

    def get_initial(self):
        return {**super().get_initial(), "requested_move_date": self.destination_date}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        beds = self.destination_beds
        for name, _, lookup in self.location_fields:
            value = self.request.GET.get(name, "")
            if value:
                if not (value.isascii() and value.isdecimal() and len(value) <= 18):
                    beds = beds.none()
                    break
                beds = beds.filter(**{lookup: int(value)})
        kwargs["destination_beds"] = beds
        kwargs["require_move_date"] = TransferPolicy.is_student_account(self.request.user)
        kwargs["can_authorize"] = TransferPolicy.is_global_admin(self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["transfer_operation"] = True
        if not kwargs.get("state_error"):
            filters = [
                {"name": name, "label": label, "selected": self.request.GET.get(name, ""), "options": {}}
                for name, label, _ in self.location_fields
            ]
            for bed in self.destination_beds:
                room = bed.room
                floor = room.floor
                building = floor.building
                campus = building.campus
                options = (
                    (campus.pk, f"{campus.name} ({campus.code})"),
                    (building.pk, f"{building.name} ({building.code}) · {campus.name}"),
                    (floor.pk, f"Floor {floor.floor_number} · {building.name} ({building.code}) · {campus.name}"),
                    (room.pk, f"Room {room.full_code} · {building.name} ({building.code}) · {campus.name}"),
                )
                for item, (pk, label) in zip(filters, options):
                    item["options"].setdefault(pk, label)
                    if item["selected"] and item["selected"] != str(pk):
                        break
            context["show_destination_filters"] = True
            context["destination_date"] = self.destination_date
            context["destination_filters"] = filters
            field = context["form"].fields["destination_bed"]
            context["has_destination_beds"] = field.queryset.exists()
            selected = context["form"]["destination_bed"].value()
            if selected and selected.isascii() and selected.isdecimal() and len(selected) <= 18:
                context["selected_destination"] = field.queryset.filter(pk=int(selected)).first()
        return context

    def form_valid(self, form):
        # The service checks the selected destination and current bed
        # availability again before accepting the request.
        return self.save_assignment(
            TransferService.request_transfer,
            form,
            redirect_assignment_id=self.assignment.pk,
            actor=self.request.user,
            source_assignment=self.assignment,
            **form.cleaned_data,
        )


class TransferWorkflowView(AssignmentWorkflowDecisionView):
    """Resolve the transfer through its source Assignment."""

    request_model = TransferRequest
    request_argument = "transfer_request"
    assignment_lookup = "source_assignment_id"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        destination = getattr(self.workflow_request, "destination_assignment", None)
        context.update(
            transfer_operation=True,
            selected_destination=self.workflow_request.destination_bed,
            destination_assignment=destination,
            destination_last_day=_last_check_in_date(destination) if destination else None,
        )
        return context

    def state_error(self):
        self.workflow_request.source_assignment = self.assignment
        if not transfer_action_state(self.workflow_request, self.action):
            return "This transfer is no longer ready for this action. Review its status on the assignment."
        return ""

    def can_perform_workflow_action(self):
        return self.action_policy(
            self.request.user,
            source=self.assignment,
            destination_building=self.workflow_request.destination_bed.room.floor.building,
        )


class TransferDecisionView(TransferWorkflowView):
    """Let the authorized reviewer approve or reject a transfer."""

    form_class = TransferDecisionForm
    title = "Decide transfer"
    submit_label = "Record transfer decision"
    action = "decide"
    success_message = "Transfer decision recorded."
    description = "Approval reserves the destination while the current bed remains occupied. Rejection closes the request."
    action_policy = staticmethod(TransferPolicy.can_approve_transfer)

    def get_initial(self):
        return {**super().get_initial(), "approved_move_date": self.workflow_request.requested_move_date}

    def form_valid(self, form):
        if form.cleaned_data["approve"]:
            return self.save_assignment(
                TransferService.approve_transfer,
                form,
                redirect_assignment_id=self.assignment.pk,
                actor=self.request.user,
                transfer_request=self.workflow_request,
                approved_move_date=form.cleaned_data["approved_move_date"],
            )

        return self.save_assignment(
            TransferService.reject_transfer,
            form,
            redirect_assignment_id=self.assignment.pk,
            actor=self.request.user,
            transfer_request=self.workflow_request,
        )


class TransferCompletionView(TransferWorkflowView):
    """Complete a transfer after the student physically moves."""

    form_class = TransferCompletionForm
    title = "Complete transfer"
    action = "complete"
    success_message = "Transfer completed."
    description = "Confirm that the student has vacated the source and moved into the destination. Completion closes the source stay and checks the student into the destination. An early move requires explicit approval."
    action_policy = staticmethod(TransferPolicy.can_complete_transfer)
    operation = staticmethod(TransferService.complete_transfer)


class TransferCancellationRequestView(TransferWorkflowView):
    """Let the student ask to cancel a permitted same-building transfer."""

    form_class = TransferCancellationRequestForm
    title = "Request transfer cancellation"
    action = "request_cancellation"
    success_message = "Transfer cancellation requested."
    description = "The transfer stays open until authorized staff process your request."
    action_policy = staticmethod(TransferPolicy.can_request_transfer_cancellation)
    operation = staticmethod(TransferService.request_transfer_cancellation)


class TransferCancellationView(TransferWorkflowView):
    """Let authorized staff carry out a transfer cancellation."""

    form_class = TransferCancellationForm
    title = "Cancel transfer"
    destructive = True
    action = "cancel"
    success_message = "Transfer cancelled."
    description = "Cancelling releases any destination reservation. The source stay continues."
    action_policy = staticmethod(TransferPolicy.can_cancel_transfer)
    operation = staticmethod(TransferService.cancel_transfer)
