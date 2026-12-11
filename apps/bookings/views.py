from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils import timezone
from django.utils.functional import cached_property
from django.views.generic import DetailView, FormView, ListView

from apps.accommodations.models import Bed, Building
from apps.assignments.models import AllocationRequest, Assignment
from apps.bookings.forms import (
    BookingAllocationConfirmationForm,
    BookingApprovalForm,
    BookingInvitationResponseForm,
    BookingPeriodForm,
    BookingReasonForm,
    GroupBookingAllocationConfirmationForm,
    GroupBookingForm,
    ManualBookingProposalForm,
    RoommateGroupForm,
    SoloBookingForm,
)
from apps.bookings.models import BookingHold, BookingParticipant, BookingPeriod, BookingRequest, RoommateGroup
from apps.bookings.selectors import discover_rooms, open_periods
from apps.bookings.services.booking_period_service import create_booking_period, update_booking_period
from apps.bookings.services.booking_service import BookingService
from apps.bookings.services.roommate_group_service import save_roommate_group
from apps.core.exceptions import DomainError
from apps.core.exceptions import PermissionDenied as DomainPermissionDenied
from apps.core.forms import OperationForm, StyledFormMixin
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.bookings.selectors import BOOKING_QUEUE_STATUSES, student_bookings


class StudentBookingMixin(LoginRequiredMixin):
    """Scope student booking reads and actions to the signed-in student."""

    login_url = "accounts:login"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            if not BookingPolicy.is_student_account(request.user):
                raise PermissionDenied("An active student account is required.")
            if getattr(request.user, "student", None) is None:
                raise PermissionDenied("A student profile is required.")
        return super().dispatch(request, *args, **kwargs)

    include_invitations = False

    def get_student_bookings(self):
        return student_bookings(self.request.user, include_invitations=self.include_invitations)

    @cached_property
    def booking(self):
        try:
            return get_object_or_404(
                self.get_student_bookings(),
                pk=self.kwargs["pk"],
            )
        except (ValidationError, ValueError) as exc:
            raise Http404("Booking not found.") from exc

    def handle_booking_error(self, form, error):
        if isinstance(error, DomainPermissionDenied):
            raise PermissionDenied(str(error)) from error

        form.add_error(None, str(error))
        return self.form_invalid(form)


class StudentBookingListView(StudentBookingMixin, ListView):
    template_name = "bookings/student/booking_list.html"
    context_object_name = "bookings"
    paginate_by = 25

    include_invitations = True

    filter_labels = {
        "applications": "My applications",
        "invitations": "Invitations",
        "history": "History",
    }

    @cached_property
    def section(self):
        section = self.request.GET.get("section")
        return section if section in self.filter_labels else "applications"

    def get_queryset(self):
        bookings = self.get_student_bookings().order_by("-submitted_at", "-pk")
        if self.section == "history":
            return bookings.filter(closed_at__isnull=False)
        if self.section == "invitations":
            return bookings.filter(closed_at__isnull=True).exclude(
                applicant__user_id=self.request.user.pk,
            )
        return bookings.filter(closed_at__isnull=True, applicant__user_id=self.request.user.pk)

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            section=self.section, filter_labels=self.filter_labels, **kwargs,
        )


OPEN_WITHDRAWAL_STATUSES = (
    BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION,
    BookingRequest.Status.PENDING_ADMIN_REVIEW,
    BookingRequest.Status.APPROVED,
)


def _can_withdraw(booking, actor):
    return (
        BookingPolicy.can_withdraw_booking(actor, booking.applicant)
        and booking.closed_at is None
        and booking.status in OPEN_WITHDRAWAL_STATUSES
    )


def _can_respond(booking, actor):
    return (
        booking.applicant.user_id != actor.pk
        and booking.roommate_group_id is not None
        and booking.closed_at is None
        and booking.status == BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION
        and booking.participants.filter(
            student__user_id=actor.pk,
            consent_status=BookingParticipant.ConsentStatus.PENDING,
        ).exists()
    )


def _show_booking_outcome(request, booking):
    if booking.status in (BookingRequest.Status.EXPIRED, BookingRequest.Status.INVALIDATED):
        messages.warning(request, f"Booking outcome: {booking.get_status_display()}.")
    else:
        messages.success(request, f"Booking updated. Status: {booking.get_status_display()}.")


def _participants(booking):
    return booking.participants.select_related("student").prefetch_related("holds").order_by("pk")


def _booking_assignments(booking):
    return Assignment.objects.filter(allocation_member__allocation_request__booking_request=booking)


class BookingTicketMixin:
    """Render the ticket only after the canonical detail view resolves access."""

    def get_template_names(self):
        if self.request.headers.get("X-Record-Drawer") == "booking":
            return ["bookings/includes/ticket_fragment.html"]
        return super().get_template_names()

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        add_never_cache_headers(response)
        patch_vary_headers(response, ["X-Record-Drawer"])
        return response


class StudentBookingDetailView(StudentBookingMixin, BookingTicketMixin, DetailView):
    template_name = "bookings/student/booking_detail.html"
    context_object_name = "booking"
    include_invitations = True

    def get_object(self, queryset=None):
        return self.booking

    def get_context_data(self, **kwargs):
        actor = self.request.user
        return super().get_context_data(
            can_withdraw=_can_withdraw(self.booking, actor),
            can_respond_to_invitation=_can_respond(self.booking, actor),
            participants=_participants(self.booking),
            own_assignment=_booking_assignments(self.booking).filter(student__user=actor).select_related(
                "bed__room__floor__building__campus",
            ).first(),
            **kwargs,
        )


class BookingDiscoveryForm(StyledFormMixin, forms.Form):
    planned_check_in = forms.DateField(
        label="Planned check-in", widget=forms.DateInput(attrs={"type": "date"}),
    )
    building = forms.CharField(label="Building name", max_length=100, required=False)

    def __init__(self, *args, groups=None, **kwargs):
        super().__init__(*args, **kwargs)
        if groups is not None:
            self.fields["group_id"] = forms.ModelChoiceField(
                label="Roommate group", queryset=groups,
                widget=forms.Select(attrs={"class": "form-select"}),
            )


class StudentBookingCreateView(StudentBookingMixin, FormView):
    template_name = "bookings/student/booking_form.html"
    form_class = SoloBookingForm
    heading = "Find a room"
    is_group = False

    @cached_property
    def groups(self):
        if self.is_group:
            return RoommateGroup.objects.filter(
                organizer=self.request.user.student,
            ).order_by("name", "pk")
        return None

    @cached_property
    def discovery(self):
        data = self.request.POST if self.request.method == "POST" else self.request.GET
        fields = ("planned_check_in", "group_id", "building")
        filters = {key: data[key] for key in fields if key in data}
        return BookingDiscoveryForm(filters or None, groups=self.groups, auto_id="search_%s")

    @cached_property
    def roster(self):
        if self.is_group and self.discovery.is_valid():
            return [
                membership.student
                for membership in self.discovery.cleaned_data["group_id"].memberships
                .select_related("student__user", "student__gender")
                .order_by("student_id")
            ]
        return []

    @cached_property
    def now(self):
        return timezone.now()

    @cached_property
    def rooms(self):
        if not self.discovery.is_valid():
            return discover_rooms(students=[], check_in=None, now=self.now)
        students = self.roster if self.is_group else [self.request.user.student]
        return discover_rooms(
            students=students,
            check_in=self.discovery.cleaned_data["planned_check_in"],
            now=self.now,
            building_search=self.discovery.cleaned_data["building"],
        )

    @cached_property
    def selected_room(self):
        data = self.request.POST if self.request.method == "POST" else self.request.GET
        if "room_id" not in data:
            return None
        try:
            return self.rooms.filter(pk=data["room_id"]).first()
        except (ValidationError, ValueError, OverflowError):
            return None

    def get_initial(self):
        initial = super().get_initial()
        if self.discovery.is_valid():
            initial.update(self.discovery.cleaned_data)
            if self.is_group:
                initial["reviewed_roster"] = GroupBookingForm.sign_roster(
                    initial["group_id"], self.roster,
                )
        if self.selected_room:
            initial["room_id"] = self.selected_room.pk
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        periods = open_periods(self.now)
        if self.selected_room is None:
            kwargs.update(rooms=self.rooms.none(), periods=periods.none())
        else:
            kwargs.update(
                rooms=self.rooms.filter(pk=self.selected_room.pk),
                periods=periods.filter(building_id=self.selected_room.floor.building_id)
                .order_by("closes_at", "pk"),
            )
        if self.is_group:
            kwargs["groups"] = self.groups
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for name in ("room_id", "planned_check_in", "group_id"):
            if name in form.fields:
                form.fields[name].widget = forms.HiddenInput()
        return form

    def get_context_data(self, **kwargs):
        page = Paginator(self.rooms, 20).get_page(self.request.GET.get("page"))
        return super().get_context_data(
            heading=self.heading,
            discovery=self.discovery,
            discovery_valid=self.discovery.is_valid(),
            selected_room=self.selected_room,
            selection_unavailable=self.selected_room is None and (
                self.request.method == "POST" or "room_id" in self.request.GET
            ),
            roster=self.roster,
            reviewed_roster=self.get_initial().get("reviewed_roster"),
            group_id=self.discovery["group_id"].value() if self.is_group else None,
            is_group=self.is_group,
            page_obj=page,
            **kwargs,
        )

    def form_valid(self, form):
        data = form.cleaned_data
        booking_values = {
            "actor": self.request.user,
            "room_id": data["room_id"].pk,
            "period_id": data["period_id"].pk,
            "planned_check_in": data["planned_check_in"],
        }
        if self.is_group:
            booking_values.update(
                group_id=data["group_id"].pk, expected_student_ids=data["expected_student_ids"],
            )
        try:
            self.created_booking = self.submit_booking(**booking_values)
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        _show_booking_outcome(self.request, self.created_booking)
        return super().form_valid(form)

    submit_booking = staticmethod(BookingService.submit_solo)

    def get_success_url(self):
        return reverse("bookings:student_booking_detail", args=[self.created_booking.pk])


class StudentBookingWithdrawView(StudentBookingMixin, FormView):
    template_name = "bookings/student/booking_withdraw.html"
    form_class = BookingReasonForm

    def get_form_kwargs(self):
        if not _can_withdraw(self.booking, self.request.user):
            raise Http404("This booking cannot be withdrawn.")
        return super().get_form_kwargs()

    def get_context_data(self, **kwargs):
        return super().get_context_data(booking=self.booking, **kwargs)

    def form_valid(self, form):
        try:
            result = BookingService.withdraw_solo(
                actor=self.request.user,
                booking_id=self.booking.pk,
                reason=form.cleaned_data["reason"],
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        _show_booking_outcome(self.request, result)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "bookings:student_booking_detail",
            kwargs={"pk": self.booking.pk},
        )

def _get_staff_url_object(queryset, pk):
    """Return a scoped object, treating malformed primary keys as missing."""
    try:
        return get_object_or_404(queryset, pk=pk)
    except (ValidationError, ValueError) as exc:
        raise Http404("The requested record was not found.") from exc


class StaffBookingEntryView(LoginRequiredMixin, ListView):
    login_url = "accounts:login"
    template_name = "bookings/staff/building_list.html"
    context_object_name = "buildings"
    paginate_by = 25

    def get(self, request, *args, **kwargs):
        if not BookingPolicy.is_global_admin(request.user):
            building = BookingPolicy.managed_building(request.user)
            if not BookingPolicy.works_in_building(request.user, building):
                raise PermissionDenied("Booking review requires building access.")
            return redirect("bookings:staff_booking_queue", building_pk=building.pk)
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return Building.objects.select_related("campus").order_by("campus__name", "name", "pk")


class StaffBookingMixin(LoginRequiredMixin):
    """Scope staff booking pages to the building in the URL."""

    login_url = "accounts:login"

    @cached_property
    def building(self):
        building = _get_staff_url_object(
            Building.objects.select_related("campus"), self.kwargs["building_pk"]
        )
        if not BookingPolicy.works_in_building(self.request.user, building):
            raise Http404("Building not found.")
        return building

    def get_building_bookings(self):
        return BookingRequest.objects.filter(
            room__floor__building_id=self.building.pk,
        ).select_related(
            "applicant",
            "room__floor__building__campus",
            "period",
            "allocation_request",
        )

    @cached_property
    def booking(self):
        return _get_staff_url_object(
            self.get_building_bookings(), self.kwargs["pk"]
        )


    @cached_property
    def allocation(self):
        return getattr(self.booking, "allocation_request", None)

    @cached_property
    def proposed_members(self):
        return list(
            self.allocation.members.select_related("student", "assigned_bed").order_by("pk")
        )

    def pending_review(self):
        return (
            self.booking.closed_at is None
            and self.booking.status == BookingRequest.Status.PENDING_ADMIN_REVIEW
        )

    def allocation_action(self, *, group=False, prepare=False):
        if (
            self.booking.closed_at is not None
            or self.booking.status != BookingRequest.Status.APPROVED
            or self.allocation is None
            or (self.booking.roommate_group_id is not None) != group
        ):
            return False
        if prepare:
            return self.allocation.status == AllocationRequest.Status.PENDING
        if self.allocation.status != AllocationRequest.Status.AWAITING_CONFIRMATION:
            return False
        members = self.proposed_members
        expected = (
            set(self.booking.participants.values_list("student_id", flat=True))
            if group else {self.booking.applicant_id}
        )
        return (
            len(expected) >= (2 if group else 1)
            and {member.student_id for member in members} == expected
            and all(member.assigned_bed_id for member in members)
            and len({member.assigned_bed_id for member in members}) == len(expected)
        )


class StaffBookingQueueView(StaffBookingMixin, ListView):
    template_name = "bookings/staff/booking_queue.html"
    context_object_name = "bookings"
    paginate_by = 25

    filter_labels = {
        "review": "Pending review",
        "allocation": "Awaiting allocation",
        "consent": "Awaiting roommates",
        "history": "History",
    }

    @cached_property
    def section(self):
        section = self.request.GET.get("section")
        return section if section in self.filter_labels else "review"

    def get_queryset(self):
        bookings = self.get_building_bookings()
        if self.section == "history":
            return bookings.filter(closed_at__isnull=False).order_by("-closed_at", "-pk")
        status = BOOKING_QUEUE_STATUSES[self.section]
        return bookings.filter(closed_at__isnull=True, status=status).order_by("submitted_at", "pk")

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            building=self.building, section=self.section, filter_labels=self.filter_labels, **kwargs,
        )


class StaffBookingDetailView(StaffBookingMixin, BookingTicketMixin, DetailView):
    template_name = "bookings/staff/booking_detail.html"
    context_object_name = "booking"

    def get_object(self, queryset=None):
        return self.booking

    def get_context_data(self, **kwargs):
        actor = self.request.user
        strategy = self.allocation.allocation_strategy if self.allocation else None
        prepare = StaffBookingPrepareView.strategy_permissions.get(strategy)
        confirm = StaffBookingConfirmView.strategy_permissions.get(strategy)
        return super().get_context_data(
            building=self.building,
            operations_ticket=True,
            can_review=self.pending_review() and BookingPolicy.can_review_booking(actor, self.building),
            can_prepare=(
                prepare and prepare(actor, self.building)
                and self.allocation_action(prepare=True)
            ),
            can_confirm=(
                confirm and confirm(actor, self.building)
                and self.allocation_action(group=self.booking.roommate_group_id is not None)
            ),
            participants=_participants(self.booking),
            reservations=_booking_assignments(self.booking).select_related(
                "student", "bed__room__floor__building__campus",
            ),
            **kwargs,
        )


class StaffBookingOperationView(StaffBookingMixin, FormView):
    template_name = "bookings/staff/booking_decision.html"


    def get_context_data(self, **kwargs):
        return super().get_context_data(
            booking=self.booking,
            building=self.building,
            heading=self.heading,
            **kwargs,
        )

    def submit_operation(self, form, operation, **data):
        try:
            result = operation(
                actor=self.request.user,
                booking_id=self.booking.pk,
                **data,
            )
        except DomainPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except DomainError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        if isinstance(result, BookingRequest):
            _show_booking_outcome(self.request, result)
        else:
            messages.success(self.request, "Booking proposal prepared.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "bookings:staff_booking_detail",
            kwargs={"building_pk": self.building.pk, "pk": self.booking.pk},
        )

class StaffBookingDecisionView(StaffBookingOperationView):
    def get_form_kwargs(self):
        if not BookingPolicy.can_review_booking(self.request.user, self.building):
            raise PermissionDenied(
                "You do not have permission to review bookings for this building."
            )
        if not self.pending_review():
            raise Http404("This booking is not pending review.")
        return super().get_form_kwargs()


class StaffBookingApproveView(StaffBookingDecisionView):
    form_class = BookingApprovalForm
    heading = "Approve booking"

    def get_initial(self):
        return {"check_in_deadline": self.booking.planned_check_in.isoformat()}

    def form_valid(self, form):
        operation = (
            BookingService.approve_group
            if self.booking.roommate_group_id is not None
            else BookingService.approve_solo
        )
        return self.submit_operation(form, operation, **form.cleaned_data)


class StaffBookingRejectView(StaffBookingDecisionView):
    form_class = BookingReasonForm
    heading = "Reject booking"

    def form_valid(self, form):
        return self.submit_operation(
            form,
            BookingService.reject_solo,
            **form.cleaned_data
        )

class StaffBookingAllocationView(StaffBookingOperationView):
    """Authorize an operation using the strategy saved on the allocation."""

    strategy_permissions = {}

    group = False
    prepare = False

    def get_form_kwargs(self):
        if self.allocation is None:
            raise Http404("This booking has no allocation request.")
        can_operate = self.strategy_permissions.get(self.allocation.allocation_strategy)
        if can_operate is None:
            raise Http404("This allocation strategy does not use this action.")

        if not can_operate(self.request.user, self.building):
            raise PermissionDenied(
                "You do not have permission to perform this allocation action."
            )

        if not self.allocation_action(group=self.group, prepare=self.prepare):
            raise Http404("This booking is not awaiting this action.")

        return super().get_form_kwargs()


class StaffBookingPrepareView(StaffBookingAllocationView):
    heading = "Prepare booking allocation"
    prepare = True

    strategy_permissions = {
        AllocationRequest.AllocationStrategy.RECOMMENDED:
            AllocationPolicy.can_prepare_recommended_allocation,
        AllocationRequest.AllocationStrategy.MANUAL:
            AllocationPolicy.can_prepare_manual_allocation,
    }

    def get_form_class(self):
        if (
            self.allocation
            and self.allocation.allocation_strategy == AllocationRequest.AllocationStrategy.MANUAL
        ):
            return ManualBookingProposalForm
        return OperationForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()

        if self.allocation.allocation_strategy == AllocationRequest.AllocationStrategy.MANUAL:
            held_bed_ids = BookingHold.objects.filter(
                participant__booking_id=self.booking.pk,
                participant__student_id=self.booking.applicant_id,
                closed_at__isnull=True,
            ).order_by().values("bed_id")
            kwargs["held_beds"] = Bed.objects.filter(
                pk__in=held_bed_ids,
                room_id=self.booking.room_id,
            )

        return kwargs

    def form_valid(self, form):
        selected_bed = form.cleaned_data.get("selected_bed_id")
        return self.submit_operation(
            form,
            BookingService.prepare_solo_allocation,
            selected_bed_id=selected_bed.pk if selected_bed is not None else None,
        )


class StaffBookingConfirmView(StaffBookingAllocationView):
    heading = "Confirm booking allocation"
    form_class = BookingAllocationConfirmationForm

    strategy_permissions = {
        AllocationRequest.AllocationStrategy.RECOMMENDED:
            AllocationPolicy.can_confirm_recommended_allocation,
        AllocationRequest.AllocationStrategy.MANUAL:
            AllocationPolicy.can_confirm_manual_allocation,
    }

    @property
    def proposed_bed(self):
        return self.proposed_members[0].assigned_bed

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()

        # Let a previously displayed bed from this room reach the service
        # so the locked proposal comparison can detect a stale review.
        kwargs["reviewable_beds"] = Bed.objects.filter(room_id=self.booking.room_id)
        kwargs["initial"]["expected_bed_id"] = self.proposed_bed.pk
        return kwargs

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            proposed_bed=self.proposed_bed,
            **kwargs,
        )

    def form_valid(self, form):
        return self.submit_operation(
            form,
            BookingService.confirm_solo_allocation,
            expected_bed_id=form.cleaned_data["expected_bed_id"].pk,
        )

class StaffGroupBookingConfirmView(StaffBookingAllocationView):
    heading = "Confirm group booking allocation"
    form_class = GroupBookingAllocationConfirmationForm
    strategy_permissions = StaffBookingConfirmView.strategy_permissions

    group = True

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["booking_id"] = self.booking.pk
        if self.request.method != "POST":
            kwargs["initial"]["reviewed_proposal"] = self.form_class.sign_proposal(
                booking_id=self.booking.pk,
                members=self.proposed_members,
            )
        return kwargs

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            group_confirmation=True,
            proposed_members=self.proposed_members,
            **kwargs,
        )

    def form_valid(self, form):
        return self.submit_operation(
            form,
            BookingService.confirm_group_allocation,
            expected_beds_by_student=form.cleaned_data["reviewed_proposal"],
        )

class StaffBookingPeriodListView(StaffBookingMixin, ListView):
    """Show the booking periods for a building the signed-in staff can access."""

    template_name = "bookings/staff/booking_period_list.html"
    context_object_name = "periods"
    paginate_by = 25

    def get_queryset(self):
        return BookingPeriod.objects.filter(
            building_id=self.building.pk,
        ).order_by("-opens_at", "-pk")

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            building=self.building,
            now=timezone.now(),
            can_manage_periods=BookingPolicy.can_manage_periods(self.request.user, self.building),
            **kwargs,
        )

class StaffBookingPeriodFormView(StaffBookingMixin, FormView):
    template_name = "bookings/staff/booking_period_form.html"
    form_class = BookingPeriodForm
    period = None

    @cached_property
    def campus_zone(self):
        campus = self.building.campus
        try:
            return ZoneInfo(campus.timezone.strip())
        except (AttributeError, ValueError, ZoneInfoNotFoundError) as exc:
            raise ImproperlyConfigured(
                f"{campus} must have a valid IANA timezone."
            ) from exc

    def get_form_kwargs(self):
        if not BookingPolicy.can_manage_periods(self.request.user, self.building):
            raise PermissionDenied(
                "You do not have permission to manage booking periods for this building."
            )

        kwargs = super().get_form_kwargs()
        kwargs["campus_zone"] = self.campus_zone
        return kwargs

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            building=self.building,
            period=self.period,
            heading=self.heading,
            campus_timezone=self.campus_zone.key,
            **kwargs,
        )

    def form_valid(self, form):
        try:
            self.save_period(form.cleaned_data)
        except DomainPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except DomainError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "bookings:staff_booking_period_list",
            kwargs={"building_pk": self.building.pk},
        )


class StaffBookingPeriodCreateView(StaffBookingPeriodFormView):
    heading = "Create booking period"

    def save_period(self, data):
        return create_booking_period(
            actor=self.request.user,
            building_id=self.building.pk,
            **data,
        )


class StaffBookingPeriodUpdateView(StaffBookingPeriodFormView):
    heading = "Edit booking period"

    @cached_property
    def period(self):
        return _get_staff_url_object(
            BookingPeriod.objects.filter(building_id=self.building.pk),
            self.kwargs["period_pk"],
        )

    def get_initial(self):
        initial = super().get_initial()
        initial["name"] = self.period.name

        # A datetime-local input expects a local clock value without an offset.
        for field in ("opens_at", "closes_at"):
            local_value = timezone.localtime(
                getattr(self.period, field),
                self.campus_zone,
            )
            initial[field] = local_value.strftime("%Y-%m-%dT%H:%M:%S")

        return initial

    def save_period(self, data):
        return update_booking_period(
            actor=self.request.user,
            building_id=self.building.pk,
            period_id=self.period.pk,
            **data,
        )

class StudentGroupBookingCreateView(StudentBookingCreateView):
    form_class = GroupBookingForm
    heading = "Find a room for your group"
    is_group = True
    submit_booking = staticmethod(BookingService.submit_group)


class StudentBookingInvitationView(StudentBookingMixin, FormView):
    template_name = "bookings/student/booking_invitation.html"
    form_class = BookingInvitationResponseForm
    include_invitations = True

    def get_student_bookings(self):
        return super().get_student_bookings().filter(
            roommate_group__isnull=False,
        ).exclude(applicant__user_id=self.request.user.pk)

    def get_form_kwargs(self):
        if not _can_respond(self.booking, self.request.user):
            raise Http404("This invitation is no longer awaiting your response.")
        return super().get_form_kwargs()

    def get_context_data(self, **kwargs):
        return super().get_context_data(booking=self.booking, **kwargs)

    def form_valid(self, form):
        try:
            result = BookingService.respond_to_group_invitation(
                actor=self.request.user,
                booking_id=self.booking.pk,
                accept=form.cleaned_data["response"] == "accept",
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        _show_booking_outcome(self.request, result)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "bookings:student_booking_detail",
            kwargs={"pk": self.booking.pk},
        )

class StudentRoommateGroupMixin(StudentBookingMixin):
    def get_groups(self):
        return RoommateGroup.objects.filter(organizer=self.request.user.student)


class StudentRoommateGroupListView(StudentRoommateGroupMixin, ListView):
    template_name = "bookings/student/roommate_group_list.html"
    context_object_name = "groups"
    paginate_by = 25

    def get_queryset(self):
        return self.get_groups().annotate(
            member_count=Count("memberships"),
        ).order_by("name", "pk")


class StudentRoommateGroupFormView(StudentRoommateGroupMixin, FormView):
    template_name = "bookings/student/roommate_group_form.html"
    form_class = RoommateGroupForm

    @cached_property
    def group(self):
        group_pk = self.kwargs.get("group_pk")
        if group_pk is None:
            return None

        try:
            return get_object_or_404(
                self.get_groups().annotate(
                    has_live_booking=Exists(
                        BookingRequest.objects.filter(
                            roommate_group_id=OuterRef("pk"),
                            closed_at__isnull=True,
                        )
                    ),
                ),
                pk=group_pk,
            )
        except (ValidationError, ValueError) as exc:
            raise Http404("Roommate group not found.") from exc

    def get_initial(self):
        initial = super().get_initial()
        if self.group is not None:
            numbers = (
                self.group.memberships.exclude(student_id=self.group.organizer_id)
                .order_by("student__student_id")
                .values_list("student__student_id", flat=True)
            )
            initial.update(
                name=self.group.name,
                roommate_numbers="\n".join(str(number) for number in numbers),
            )
        return initial

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            group=self.group,
            organizer_number=self.request.user.student.student_id,
            title="Edit roommate group" if self.group else "Create roommate group",
            **kwargs,
        )

    def form_valid(self, form):
        try:
            save_roommate_group(
                actor=self.request.user,
                group_id=self.group.pk if self.group is not None else None,
                **form.cleaned_data,
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        messages.success(
            self.request,
            "Roommate group updated." if self.group else "Roommate group created.",
        )
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("bookings:student_roommate_group_list")
