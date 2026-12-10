from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import (
    PermissionDenied, 
    ValidationError, 
    ImproperlyConfigured,
)
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.views.generic import DetailView, FormView, ListView
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.db.models import Count, Exists, OuterRef, Q


# MODELS
from apps.accommodations.models import (
    Building,
    Floor,
    Room, 
    Bed,
)
from apps.bookings.models.booking_models import (
    BookingPeriod,
    BookingRequest,
    BookingHold,
    BookingParticipant,
    RoommateGroup,
)
from apps.profiles.student.models.student_models import Student
from apps.assignments.models import AllocationRequest

# FORMS
from apps.bookings.forms import (
    BookingPeriodForm,
    BookingReasonForm, 
    BookingApprovalForm,
    SoloBookingForm,
    BookingAllocationConfirmationForm,
    ManualBookingProposalForm,
    GroupBookingAllocationConfirmationForm,
    BookingInvitationResponseForm,
    GroupBookingForm,
    RoommateGroupForm,
)
from apps.core.forms import OperationForm

# SERVICES
from apps.bookings.services.booking_service import (
    BookingService,
)
from apps.bookings.services.booking_period_service import (
    create_booking_period,
    update_booking_period,
)
from apps.bookings.services.roommate_group_service import (
    save_roommate_group,
)

# POLICIES
from apps.core.policies.booking_policy import BookingPolicy
from apps.core.policies.allocation_policy import AllocationPolicy

# EXCEPTIONS
from apps.core.exceptions import DomainError
from apps.core.exceptions import PermissionDenied as DomainPermissionDenied





class StudentBookingMixin(LoginRequiredMixin):
    """Scope student booking reads and actions to the signed-in applicant."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not BookingPolicy.is_student_account(
            request.user
        ):
            raise PermissionDenied("An active student account is required.")
        return super().dispatch(request, *args, **kwargs)

    include_invitations = False

    def get_student_bookings(self):
        user_id = self.request.user.pk
        visible = Q(applicant__user_id=user_id)

        if self.include_invitations:
            invitation = BookingParticipant.objects.filter(
                booking_id=OuterRef("pk"),
                student__user_id=user_id,
            )
            visible |= Q(Exists(invitation))

        return BookingRequest.objects.filter(visible).select_related(
            "room__floor__building",
            "period",
        )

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
    
    def get_queryset(self):
        return self.get_student_bookings().order_by("-submitted_at", "-pk")


class StudentBookingDetailView(StudentBookingMixin, DetailView):
    template_name = "bookings/student/booking_detail.html"
    context_object_name = "booking"
    
    include_invitations = True
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        booking = self.object
        user_id = self.request.user.pk
        is_applicant = booking.applicant.user_id == user_id
        status = BookingRequest.Status

        context["can_withdraw"] = (
            is_applicant
            and booking.closed_at is None
            and booking.status in (
                status.AWAITING_STUDENT_CONFIRMATION,
                status.PENDING_ADMIN_REVIEW,
                status.APPROVED,
            )
        )
        context["can_respond_to_invitation"] = (
            not is_applicant
            and booking.roommate_group_id is not None
            and booking.closed_at is None
            and booking.status == status.AWAITING_STUDENT_CONFIRMATION
            and BookingParticipant.objects.filter(
                booking=booking,
                student__user_id=user_id,
                consent_status=BookingParticipant.ConsentStatus.PENDING,
            ).exists()
        )
        return context
    
    def get_object(self, queryset=None):
        return self.booking


class StudentBookingCreateView(StudentBookingMixin, FormView):
    template_name = "bookings/student/booking_form.html"
    form_class = SoloBookingForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        student = get_object_or_404(Student, user_id=self.request.user.pk)
        now = timezone.now()

        # Include future campus assignments in the choices. The service
        # checks which assignment covers the student's chosen check-in date.
        campus_ids = student.campus_assignments.order_by().values("campus_id")
        periods = BookingPeriod.objects.filter(
            opens_at__lte=now,
            closes_at__gt=now,
            building__campus_id__in=campus_ids,
            building__is_active=True,
            building__campus__is_active=True,
            building__campus__university__is_active=True,
        ).select_related("building")
        rooms = Room.objects.filter(
            floor__building_id__in=periods.order_by().values("building_id"),
            floor__status=Floor.FloorStatus.ACTIVE,
            floor__is_restricted=False,
        ).select_related("floor__building")

        kwargs.update(rooms=rooms, periods=periods)
        return kwargs

    def form_valid(self, form):
        data = form.cleaned_data

        try:
            self.created_booking = BookingService.submit_solo(
                actor=self.request.user,
                room_id=data["room_id"].pk,
                period_id=data["period_id"].pk,
                planned_check_in=data["planned_check_in"],
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "bookings:student_booking_detail",
            kwargs={"pk": self.created_booking.pk},
        )


class StudentBookingWithdrawView(StudentBookingMixin, FormView):
    template_name = "bookings/student/booking_withdraw.html"
    form_class = BookingReasonForm

    def get_context_data(self, **kwargs):
        return super().get_context_data(booking=self.booking, **kwargs)

    def form_valid(self, form):
        try:
            BookingService.withdraw_solo(
                actor=self.request.user,
                booking_id=self.booking.pk,
                reason=form.cleaned_data["reason"],
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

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


class StaffBookingMixin(LoginRequiredMixin):
    """Scope staff booking pages to the building in the URL."""

    @cached_property
    def building(self):
        building = _get_staff_url_object(
            Building.objects.all(), self.kwargs["building_pk"]
        )
        if not BookingPolicy.works_in_building(self.request.user, building):
            raise Http404("Building not found.")
        return building

    def get_building_bookings(self):
        return BookingRequest.objects.filter(
            room__floor__building_id=self.building.pk,
        ).select_related(
            "applicant",
            "room__floor__building",
            "period",
            "allocation_request",
        )

    @cached_property
    def booking(self):
        return _get_staff_url_object(
            self.get_building_bookings(), self.kwargs["pk"]
        )


class StaffBookingQueueView(StaffBookingMixin, ListView):
    template_name = "bookings/staff/booking_queue.html"
    context_object_name = "bookings"
    paginate_by = 25

    def get_queryset(self):
        return self.get_building_bookings().filter(
            closed_at__isnull=True,
            status__in=(
                BookingRequest.Status.PENDING_ADMIN_REVIEW,
                BookingRequest.Status.APPROVED,
            ),
        ).order_by("submitted_at", "pk")

    def get_context_data(self, **kwargs):
        return super().get_context_data(building=self.building, **kwargs)


class StaffBookingDetailView(StaffBookingMixin, DetailView):
    template_name = "bookings/staff/booking_detail.html"
    context_object_name = "booking"

    def get_object(self, queryset=None):
        return self.booking

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            building=self.building,
            can_review=BookingPolicy.can_review_booking(
                self.request.user, self.building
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
            operation(
                actor=self.request.user,
                booking_id=self.booking.pk,
                **data,
            )
        except DomainPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except DomainError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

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
        return super().get_form_kwargs()
    
    
class StaffBookingApproveView(StaffBookingOperationView):
    form_class = BookingApprovalForm
    heading = "Approve booking"

    def form_valid(self, form):
        operation = (
            BookingService.approve_group
            if self.booking.roommate_group_id is not None
            else BookingService.approve_solo
        )
        return self.submit_operation(form, operation, **form.cleaned_data)


class StaffBookingRejectView(StaffBookingOperationView):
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

    @cached_property
    def allocation(self):
        try:
            return self.booking.allocation_request
        except AllocationRequest.DoesNotExist as exc:
            raise Http404("This booking has no allocation request.") from exc

    def get_form_kwargs(self):
        can_operate = self.strategy_permissions.get(
            self.allocation.allocation_strategy
        )
        if can_operate is None:
            raise Http404("This allocation strategy does not use this action.")

        if not can_operate(self.request.user, self.building):
            raise PermissionDenied(
                "You do not have permission to perform this allocation action."
            )

        return super().get_form_kwargs()


class StaffBookingPrepareView(StaffBookingAllocationView):
    heading = "Prepare booking allocation"

    strategy_permissions = {
        AllocationRequest.AllocationStrategy.RECOMMENDED:
            AllocationPolicy.can_prepare_recommended_allocation,
        AllocationRequest.AllocationStrategy.MANUAL:
            AllocationPolicy.can_prepare_manual_allocation,
    }

    def get_form_class(self):
        if self.allocation.allocation_strategy == AllocationRequest.AllocationStrategy.MANUAL:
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

    @cached_property
    def proposed_bed(self):
        member = self.allocation.members.filter(
            student_id=self.booking.applicant_id,
        ).select_related("assigned_bed").first()
        return member.assigned_bed if member is not None else None

    def get_initial(self):
        initial = super().get_initial()
        if self.proposed_bed is not None:
            initial["expected_bed_id"] = self.proposed_bed.pk
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()

        # Let a previously displayed bed from this room reach the service
        # so the locked proposal comparison can detect a stale review.
        kwargs["reviewable_beds"] = Bed.objects.filter(
            room_id=self.booking.room_id,
        )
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

    @cached_property
    def proposed_members(self):
        return list(
            self.allocation.members.select_related("student", "assigned_bed")
            .order_by("pk")
        )

    def get_form_kwargs(self):
        if self.booking.roommate_group_id is None:
            raise Http404("This booking has no roommate group.")

        kwargs = super().get_form_kwargs()
        kwargs["booking_id"] = self.booking.pk
        return kwargs

    def get_initial(self):
        initial = super().get_initial()

        if self.request.method == "POST":
            return initial

        if (
            self.booking.status != BookingRequest.Status.APPROVED
            or self.booking.closed_at is not None
            or self.allocation.status != AllocationRequest.Status.AWAITING_CONFIRMATION
        ):
            raise Http404("This group booking has no proposal awaiting confirmation.")

        members = self.proposed_members
        if len(members) < 2 or any(member.assigned_bed_id is None for member in members):
            raise Http404("This group booking has no complete proposal to review.")

        initial["reviewed_proposal"] = self.form_class.sign_proposal(
            booking_id=self.booking.pk,
            members=members,
        )
        return initial

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            group_confirmation=True,
            proposed_members=(
                self.proposed_members if self.request.method == "GET" else ()
            ),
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

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["groups"] = RoommateGroup.objects.filter(
            organizer__user_id=self.request.user.pk,
        ).order_by("name", "pk")
        return kwargs

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            self.created_booking = BookingService.submit_group(
                actor=self.request.user,
                group_id=data["group_id"].pk,
                room_id=data["room_id"].pk,
                period_id=data["period_id"].pk,
                planned_check_in=data["planned_check_in"],
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        # Redirect using the created booking, as the existing create view does.
        return FormView.form_valid(self, form)


class StudentBookingInvitationView(StudentBookingMixin, FormView):
    template_name = "bookings/student/booking_invitation.html"
    form_class = BookingInvitationResponseForm
    include_invitations = True

    def get_student_bookings(self):
        return super().get_student_bookings().filter(
            roommate_group__isnull=False,
        ).exclude(applicant__user_id=self.request.user.pk)

    def get_context_data(self, **kwargs):
        return super().get_context_data(booking=self.booking, **kwargs)

    def form_valid(self, form):
        try:
            BookingService.respond_to_group_invitation(
                actor=self.request.user,
                booking_id=self.booking.pk,
                accept=form.cleaned_data["response"] == "accept",
            )
        except DomainError as exc:
            return self.handle_booking_error(form, exc)

        return super().form_valid(form)

    def get_success_url(self):
        return reverse(
            "bookings:student_booking_detail",
            kwargs={"pk": self.booking.pk},
        )
        
class StudentRoommateGroupMixin(StudentBookingMixin):
    login_url = "accounts:login"

    def dispatch(self, request, *args, **kwargs):
        if (
            BookingPolicy.is_student_account(request.user)
            and getattr(request.user, "student", None) is None
        ):
            raise PermissionDenied("A student profile is required.")
        return super().dispatch(request, *args, **kwargs)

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
