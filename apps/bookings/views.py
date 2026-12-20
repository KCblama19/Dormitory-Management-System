from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlsplit

from django import forms
from django.core import signing
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, FormView, ListView

from apps.accommodations.inventory import bed_inventory, bed_state, countable_inventory, inventory_counts
from apps.accommodations.models import Bed, Building
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.services.allocation_service import _validate_dates, effective_grace_period
from apps.assignments.services.assignment_service import _campus_local_date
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
from apps.bookings.selectors import (
    available_booking_beds, current_inventory_rooms, discover_rooms, discovery_buildings,
    open_periods, student_discovery_scope, with_current_inventory_counts,
)
from apps.bookings.services.booking_period_service import create_booking_period, update_booking_period
from apps.bookings.services.booking_service import BookingService
from apps.bookings.services.roommate_group_service import save_roommate_group
from apps.core.exceptions import DomainError
from apps.core.exceptions import PermissionDenied as DomainPermissionDenied
from apps.core.forms import OperationForm, StyledFormMixin
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.booking_policy import BookingPolicy
from apps.bookings.selectors import BOOKING_QUEUE_STATUSES, student_bookings
from apps.profiles.student.models.academic_year import AcademicYear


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
        context = super().get_context_data(
            section=self.section, filter_labels=self.filter_labels, now=timezone.now(), **kwargs,
        )
        if self.section == "applications":
            booking = next(iter(context["bookings"]), None)
            if booking is None:
                booking = self.get_student_bookings().filter(
                    applicant__user=self.request.user,
                ).order_by("-submitted_at", "-pk").first()
            if booking:
                context.update(booking=booking, **_student_ticket_context(booking, self.request.user))
        return context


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


def _can_respond(booking, actor, *, check_expiry=True):
    return (
        booking.applicant.user_id != actor.pk
        and booking.roommate_group_id is not None
        and booking.closed_at is None
        and (not check_expiry or booking.expires_at > timezone.now())
        and booking.status == BookingRequest.Status.AWAITING_STUDENT_CONFIRMATION
        and booking.participants.filter(
            student__user_id=actor.pk,
            consent_status=BookingParticipant.ConsentStatus.PENDING,
        ).exists()
    )


def _show_booking_outcome(request, booking):
    if booking.status in (BookingRequest.Status.EXPIRED, BookingRequest.Status.INVALIDATED):
        messages.warning(request, f"Booking outcome: {booking.get_status_display()}. {booking.closure_reason}")
    elif booking.status == BookingRequest.Status.APPROVED and _booking_assignments(booking).exists():
        messages.success(request, "Reservation confirmed. Physical check-in is a separate step.")
    elif booking.status == BookingRequest.Status.PENDING_ADMIN_REVIEW:
        messages.success(request, "The requested beds are held while the booking awaits review.")
    else:
        messages.success(request, f"Booking updated. Status: {booking.get_status_display()}.")


def _participants(booking):
    return booking.participants.select_related("student", "selected_bed").prefetch_related("holds").order_by("pk")


def _booking_assignments(booking):
    return Assignment.objects.filter(allocation_member__allocation_request__booking_request=booking)


def _booking_holds(booking):
    return BookingHold.objects.filter(participant__booking=booking).select_related(
        "bed__room__floor__building__campus",
    ).order_by("-acquired_at", "-pk")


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
        return super().get_context_data(
            **_student_ticket_context(self.booking, self.request.user), **kwargs,
        )


def _student_ticket_context(booking, actor):
    participants = list(_participants(booking))
    return {
        "can_withdraw": _can_withdraw(booking, actor),
        "can_respond_to_invitation": _can_respond(booking, actor),
        "participants": participants,
        "consent_accepted": sum(p.consent_status == BookingParticipant.ConsentStatus.ACCEPTED for p in participants),
        "own_assignment": _booking_assignments(booking).filter(student__user=actor).select_related(
            "bed__room__floor__building__campus",
        ).first(),
        "booking_history": student_bookings(actor, include_invitations=True).filter(
            closed_at__isnull=False,
        ).order_by("-submitted_at", "-pk")[:5],
    }


class BookingDiscoveryForm(StyledFormMixin, forms.Form):
    planned_check_in = forms.DateField(
        label=_("Planned check-in"), widget=forms.DateInput(attrs={"type": "date"}),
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
    def browse_current(self):
        return (
            self.request.method == "GET" and not self.is_group
            and not self.request.GET.get("planned_check_in")
        )

    def get(self, request, *args, **kwargs):
        if not self.browse_current:
            return super().get(request, *args, **kwargs)

        student = request.user.student
        campus, building, scope, has_future = student_discovery_scope(student)
        context = {
            "campus": campus, "building": building, "scope": scope, "has_future": has_future,
            "readiness_url": reverse("profiles:student-detail", args=[student.pk]) + "#profile-readiness",
            "arrival": BookingDiscoveryForm(auto_id="search_%s")["planned_check_in"],
        }
        if self.building_id and (scope != "current" or self.building_id != str(building.pk)):
            raise Http404
        if scope == "current":
            rooms = current_inventory_rooms(student, building)
            room_ids = rooms.order_by().values("pk")
            floors = building.floors.filter(rooms__in=room_ids).distinct().order_by("floor_number", "pk")
            floor = request.GET.get("floor", "")
            if floor:
                try:
                    selected_floor = get_object_or_404(floors, pk=floor)
                except (ValueError, OverflowError, ValidationError) as exc:
                    raise Http404 from exc
            else:
                selected_floor = None
            if "room_id" in request.GET:
                try:
                    room = get_object_or_404(
                        rooms.select_related("floor", "floor__building"), pk=request.GET["room_id"],
                        **({"floor": selected_floor} if selected_floor else {}),
                    )
                except (ValueError, OverflowError, ValidationError) as exc:
                    raise Http404 from exc
                context.update(
                    room=room,
                    room_beds=[(bed, bed_state(bed)) for bed in bed_inventory(
                        room.beds.exclude(status=Bed.Status.RETIRED),
                    ).order_by("position")],
                )
            else:
                filtered_rooms = rooms.filter(floor=selected_floor) if selected_floor else rooms
                context["page_obj"] = Paginator(
                    with_current_inventory_counts(filtered_rooms), 20,
                ).get_page(request.GET.get("page"))

            periods = BookingPeriod.objects.filter(building=building)
            open_booking_periods = periods.filter(opens_at__lte=self.now, closes_at__gt=self.now)
            context.update(
                floors=floors, selected_floor=selected_floor, room_count=rooms.count(),
                inventory=countable_inventory(Bed.objects.filter(room_id__in=room_ids)).aggregate(
                    **inventory_counts(),
                ),
                open_booking_periods=list(open_booking_periods.order_by("closes_at", "pk")[:5]),
                upcoming_period=periods.filter(opens_at__gt=self.now).order_by("opens_at", "pk").first(),
                closed_period=periods.filter(closes_at__lte=self.now).order_by("-closes_at", "-pk").first(),
            )
        elif "room_id" in request.GET or "floor" in request.GET:
            raise Http404
        return self.render_to_response(context)

    @cached_property
    def browse(self):
        return self.request.method == "GET" and (
            self.request.GET.get("stage") == "discover" or (not self.is_group and not self.request.GET)
        )

    def get_template_names(self):
        if self.browse_current:
            return ["bookings/student/current_inventory.html"]
        if self.browse:
            return ["bookings/student/discovery.html"]
        return super().get_template_names()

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
    def compatible_rooms(self):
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
    def buildings(self):
        return discovery_buildings(self.compatible_rooms)

    @cached_property
    def building_id(self):
        data = self.request.POST if self.request.method == "POST" else self.request.GET
        return data.get("building_id", "")

    @cached_property
    def selected_building(self):
        if not self.building_id:
            return None
        try:
            return self.buildings.filter(pk=self.building_id).first()
        except (ValidationError, ValueError, OverflowError):
            return None

    @cached_property
    def rooms(self):
        if not self.building_id:
            return self.compatible_rooms
        if self.selected_building is None:
            return self.compatible_rooms.none()
        return self.compatible_rooms.filter(floor__building_id=self.selected_building.pk)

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
            if self.is_group and self.request.method == "GET":
                initial["reviewed_roster"] = GroupBookingForm.sign_roster(
                    initial["group_id"], self.roster,
                )
        if self.selected_room:
            initial["room_id"] = self.selected_room.pk
            if self.request.method == "GET" and self.request.GET.get("period_id"):
                initial["period_id"] = self.request.GET["period_id"]
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        periods = open_periods(self.now).select_related("academic_year")
        kwargs.update(
            beds=available_booking_beds().filter(room_id=self.selected_room.pk).order_by("position")
            if self.selected_room else Bed.objects.none(),
            roster=self.roster if self.is_group else [self.request.user.student],
        )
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
        form.fields["period_id"].empty_label = "Choose an open period"
        for name in ("room_id", "planned_check_in", "group_id"):
            if name in form.fields:
                form.fields[name].widget = forms.HiddenInput()
        return form

    def get_context_data(self, **kwargs):
        page = Paginator(self.buildings if self.browse else self.rooms, 20).get_page(
            self.request.GET.get("page"),
        )
        selection = QueryDict(mutable=True)
        selection.update(self.discovery.data)
        if self.selected_building:
            selection["building_id"] = self.selected_building.pk
        if self.browse:
            selection["stage"] = "select"
        mode_filters = selection.copy()
        mode_filters.pop("group_id", None)
        mode_filters["stage"] = "select"
        buildings = [] if self.browse else list(self.buildings)
        room_cards = list(page) if not self.browse else []
        context_building = (
            self.selected_room.floor.building if self.selected_room else
            self.selected_building or (buildings[0] if len(buildings) == 1 else None)
        )
        if "form" not in kwargs:
            kwargs["form"] = self.get_form()
        form = kwargs["form"]
        selectable = set()
        if form.bed_choices:
            selectable = set(form.bed_choices[0].field.queryset.values_list("pk", flat=True))
        current_step = 3 if kwargs.get("selection_token") else 2 if self.selected_room else 1
        steps = [
            {"label": label, "state": "current" if index == current_step else
             "completed" if index < current_step else "upcoming"}
            for index, label in enumerate(("Find accommodation", "Choose beds", "Review booking"), 1)
        ]
        review_required = (
            self.is_group and form.is_bound
            and getattr(form, "cleaned_data", {}).get("expected_student_ids") != sorted(student.pk for student in self.roster)
        )
        return super().get_context_data(
            heading=self.heading,
            discovery=self.discovery,
            discovery_valid=self.discovery.is_valid(),
            selected_room=self.selected_room,
            selected_room_inventory=[
                (bed, ("Available", "success", "bi-check") if bed.pk in selectable else
                 ("Unavailable", "neutral", "bi-slash-circle") if bed.operational and
                 not (bed.reserved or bed.occupied or bed.held) else bed_state(bed),
                 bed.pk in selectable)
                for bed in bed_inventory(self.selected_room.beds.all()).order_by("position")
            ] if self.selected_room else [],
            selection_unavailable=self.selected_room is None and (
                self.request.method == "POST" or "room_id" in self.request.GET
            ),
            roster=self.roster,
            roommate_group=self.discovery.cleaned_data.get("group_id") if self.discovery.is_valid() else None,
            steps=steps,
            current_step=current_step,
            reviewed_roster=form.initial.get("reviewed_roster"),
            group_id=self.discovery["group_id"].value() if self.is_group else None,
            is_group=self.is_group,
            page_obj=page,
            room_cards=room_cards,
            buildings=buildings,
            selected_building=self.selected_building,
            building_unavailable=bool(self.building_id and not self.selected_building),
            context_building=context_building,
            eligible_campuses=list(dict.fromkeys(building.campus.name for building in buildings)),
            selection=selection,
            mode_filters=mode_filters,
            party_size=len(self.roster) if self.is_group else 1,
            review_required=review_required,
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
            if sorted(data["expected_student_ids"]) != sorted(student.pk for student in self.roster):
                form.add_error(None, "The roommate roster changed. Review the current roster again.")
                return self.form_invalid(form)
            booking_values.update(
                group_id=data["group_id"].pk,
                expected_student_ids=data["expected_student_ids"],
                beds_by_student=data["beds_by_student"],
            )
        else:
            booking_values["bed_id"] = data["beds_by_student"][self.request.user.student.pk]
        payload = {
            "actor": str(self.request.user.pk),
            "room": str(data["room_id"].pk),
            "period": str(data["period_id"].pk),
            "date": data["planned_check_in"].isoformat(),
            "group": str(data["group_id"].pk) if self.is_group else None,
            "beds": {str(pk): str(bed) for pk, bed in data["beds_by_student"].items()},
        }
        salt = "bookings.exact-group-review" if self.is_group else "bookings.exact-solo-review"
        if "edit_selection" in self.request.POST:
            return self.render_to_response(self.get_context_data(form=form))
        if "review_selection" in self.request.POST:
            roster = self.roster if self.is_group else [self.request.user.student]
            return self.render_to_response(self.get_context_data(
                form=form,
                selection_token=signing.dumps(payload, salt=salt),
                selection_period=data["period_id"],
                selection_review=[(student, data[form.bed_fields[student.pk]]) for student in roster],
            ))
        try:
            reviewed = signing.loads(self.request.POST.get("selection_token", ""), salt=salt)
        except signing.BadSignature:
            reviewed = None
        if reviewed != payload:
            form.add_error(None, "Review the current bed selection before submitting.")
            return self.form_invalid(form)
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


class BookingBuildingChoice(forms.ModelChoiceField):
    def label_from_instance(self, building):
        return f"{building.name} · {building.campus.name} · {building.building_number}"


class StaffBookingBuildingForm(StyledFormMixin, forms.Form):
    building_id = BookingBuildingChoice(
        label="Building", queryset=Building.objects.select_related("campus").order_by(
            "campus__name", "name", "pk",
        ),
        empty_label="Choose a building",
        widget=forms.Select(attrs={"data-searchable": ""}),
    )


class StaffBookingEntryView(LoginRequiredMixin, FormView):
    login_url = "accounts:login"
    template_name = "bookings/staff/building_list.html"
    form_class = StaffBookingBuildingForm

    def get(self, request, *args, **kwargs):
        if not BookingPolicy.is_global_admin(request.user):
            building = BookingPolicy.managed_building(request.user)
            if not BookingPolicy.works_in_building(request.user, building):
                raise PermissionDenied("Booking review requires building access.")
            return redirect("bookings:staff_booking_queue", building_pk=building.pk)
        if "building_id" in request.GET:
            form = self.get_form()
            if form.is_valid():
                return redirect("bookings:staff_booking_queue", building_pk=form.cleaned_data["building_id"].pk)
            return self.form_invalid(form)
        return super().get(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "data": self.request.GET or None}

    http_method_names = ["get", "head", "options"]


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

    @cached_property
    def legacy_booking(self):
        return not self.booking.participants.filter(selected_bed__isnull=False).exists()

    def allocation_action(self, *, group=False, prepare=False):
        if (
            not self.legacy_booking
            or self.booking.closed_at is not None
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
        "allocation": "Legacy reconciliation",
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
            bookings = bookings.filter(closed_at__isnull=False).order_by("-closed_at", "-pk")
        else:
            bookings = bookings.filter(
                closed_at__isnull=True, status=BOOKING_QUEUE_STATUSES[self.section],
            ).order_by("submitted_at", "pk")
        if self.filters.is_valid():
            data = self.filters.cleaned_data
            if data["q"]:
                name = Q()
                for word in data["q"].split():
                    name &= (
                        Q(applicant__first_name__icontains=word)
                        | Q(applicant__middle_name__icontains=word)
                        | Q(applicant__last_name__icontains=word)
                    )
                bookings = bookings.filter(name | Q(applicant__student_id=data["q"]))
            if data["kind"]:
                bookings = bookings.filter(roommate_group__isnull=data["kind"] == "individual")
            if data["period"]:
                bookings = bookings.filter(period=data["period"])
        requested_bed = BookingParticipant.objects.filter(
            booking_id=OuterRef("pk"), student_id=OuterRef("applicant_id"),
        ).values("selected_bed__position")
        return bookings.select_related("roommate_group").annotate(
            requested_bed_position=Subquery(requested_bed),
            participant_total=Count("participants"),
            consent_accepted=Count("participants", filter=Q(
                participants__consent_status=BookingParticipant.ConsentStatus.ACCEPTED,
            )),
        )

    @cached_property
    def filters(self):
        return BookingQueueFilter(self.request.GET or None, building=self.building)

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            building=self.building, section=self.section, filter_labels=self.filter_labels,
            filters=self.filters, can_choose_building=BookingPolicy.is_global_admin(self.request.user),
            booking_kinds=self.filters.fields["kind"].choices,
            kind=self.filters["kind"].value() or "",
            **kwargs,
        )

    def paginate_queryset(self, queryset, page_size):
        paginator = self.get_paginator(queryset, page_size)
        page = paginator.get_page(self.request.GET.get("page", 1))
        return paginator, page, page.object_list, page.has_other_pages()


class BookingQueueFilter(StyledFormMixin, forms.Form):
    q = forms.CharField(label="Applicant or student number", required=False, max_length=150)
    kind = forms.ChoiceField(label="Request type", required=False, choices=(
        ("", "All requests"), ("individual", "Individual"), ("group", "Group"),
    ))
    period = forms.ModelChoiceField(
        label="Booking period", required=False, queryset=BookingPeriod.objects.none(),
        empty_label="All periods",
    )

    def __init__(self, *args, building, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["period"].queryset = BookingPeriod.objects.filter(building=building).order_by(
            "-opens_at", "pk",
        )


class StaffBookingDetailView(StaffBookingMixin, BookingTicketMixin, DetailView):
    template_name = "bookings/staff/booking_detail.html"
    context_object_name = "booking"

    def get_object(self, queryset=None):
        return self.booking

    def get_context_data(self, **kwargs):
        actor = self.request.user
        participants = list(_participants(self.booking))
        can_review = (
            not self.legacy_booking and self.pending_review()
            and BookingPolicy.can_review_booking(actor, self.building)
        )
        inline = can_review and self.request.headers.get("X-Record-Drawer") == "booking"
        strategy = self.allocation.allocation_strategy if self.allocation else None
        prepare = StaffBookingPrepareView.strategy_permissions.get(strategy)
        confirm = StaffBookingConfirmView.strategy_permissions.get(strategy)
        return super().get_context_data(
            building=self.building,
            operations_ticket=True,
            can_review=can_review,
            approval_form=BookingApprovalForm(
                initial=_approval_initial(self.booking, actor, participants),
            ) if inline else None,
            rejection_form=BookingReasonForm() if inline else None,
            can_cancel_legacy=(
                self.legacy_booking and self.booking.closed_at is None
                and self.booking.status in OPEN_WITHDRAWAL_STATUSES
                and BookingPolicy.can_review_booking(actor, self.building)
            ),
            can_prepare=(
                prepare and BookingPolicy.can_review_booking(actor, self.building)
                and prepare(actor, self.building)
                and self.allocation_action(prepare=True)
            ),
            can_confirm=(
                confirm and confirm(actor, self.building)
                and self.allocation_action(group=self.booking.roommate_group_id is not None)
            ),
            participants=participants,
            consent_accepted=sum(p.consent_status == BookingParticipant.ConsentStatus.ACCEPTED for p in participants),
            booking_holds=_booking_holds(self.booking),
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
            booking_holds=_booking_holds(self.booking),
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

def _approval_initial(booking, actor, participants):
    return {
        "check_in_deadline": booking.planned_check_in.isoformat(),
        "review_token": signing.dumps({
            "actor": str(actor.pk),
            "booking": str(booking.pk),
            "beds": {str(p.student_id): str(p.selected_bed_id) for p in participants},
        }, salt="bookings.staff-approval"),
    }


class StaffBookingDecisionView(StaffBookingOperationView):
    @property
    def inline(self):
        return self.request.headers.get("X-Record-Drawer") == "booking-decision"

    def form_invalid(self, form):
        if self.inline:
            return self.render_to_response(
                self.get_context_data(form=form), status=422,
            )
        return super().form_invalid(form)

    def get_template_names(self):
        if self.inline:
            return ["bookings/includes/inline_decision_result.html"]
        return super().get_template_names()

    def form_valid_response(self, response):
        if self.inline and response.status_code == 302:
            return JsonResponse({"location": response.url})
        return response

    def get_success_url(self):
        queue = reverse("bookings:staff_booking_queue", args=[self.building.pk])
        try:
            target = urlsplit(self.request.POST.get("queue_return", ""))
        except ValueError:
            target = None
        if target and not (target.scheme or target.netloc or target.fragment) and target.path == queue:
            query = QueryDict(target.query)
            filters = QueryDict("", mutable=True)
            for name in ("section", "kind", "q", "period", "page"):
                if name in query:
                    filters[name] = query[name]
            return f"{queue}?{filters.urlencode()}" if filters else queue
        return super().get_success_url()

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

    @cached_property
    def review_participants(self):
        return list(_participants(self.booking))

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.legacy_booking:
            raise Http404("This legacy booking requires explicit reconciliation.")
        return kwargs

    def get_initial(self):
        return _approval_initial(self.booking, self.request.user, self.review_participants)

    def get_context_data(self, **kwargs):
        return super().get_context_data(participants=self.review_participants, **kwargs)

    def form_valid(self, form):
        values = form.cleaned_data.copy()
        schedule_review = values.pop("schedule_review")
        try:
            bed_review = values.pop("review_token")
            reviewed = signing.loads(bed_review, salt="bookings.staff-approval")
        except signing.BadSignature:
            reviewed = {}
        if (reviewed.get("actor") != str(self.request.user.pk)
                or reviewed.get("booking") != str(self.booking.pk)):
            form.add_error(None, "Reload booking details and review the current bed selection.")
            return self.form_invalid(form)
        if reviewed.get("beds") != {
            str(p.student_id): str(p.selected_bed_id) for p in self.review_participants
        }:
            form.add_error(None, "The held beds changed. Reload the booking and review them again.")
            return self.form_invalid(form)

        campus = self.building.campus
        override = values["grace_period_days"]
        days = effective_grace_period(campus, override)
        try:
            _validate_dates(
                expected_check_in=self.booking.planned_check_in,
                expected_check_out=values["expected_check_out"],
                check_in_deadline=values["check_in_deadline"],
                grace_period_days=days,
                local_today=_campus_local_date(campus, timezone.now()),
            )
        except DomainError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        snapshot = [bed_review, {key: str(value) for key, value in values.items()}, days]
        salt = "bookings.staff-approval-schedule"
        if self.request.POST.get("edit_schedule") or not schedule_review:
            if not self.request.POST.get("edit_schedule"):
                return self.render_to_response(self.get_context_data(
                    form=form,
                    schedule_review=signing.dumps(snapshot, salt=salt),
                    review_grace_days=days,
                    review_uses_default=override is None,
                    review_last_day=values["check_in_deadline"] + timedelta(days=days),
                ), status=202 if self.inline else 200)
            return self.render_to_response(
                self.get_context_data(form=form), status=202 if self.inline else 200,
            )

        try:
            signed_schedule = signing.loads(schedule_review, salt=salt, max_age=3600)
        except signing.BadSignature:
            signed_schedule = None
        if signed_schedule != snapshot:
            form.add_error(None, "The schedule or campus default changed. Review the schedule again.")
            return self.form_invalid(form)

        operation = (
            BookingService.approve_group
            if self.booking.roommate_group_id is not None
            else BookingService.approve_solo
        )
        return self.form_valid_response(self.submit_operation(
            form, operation, reviewed_beds=reviewed["beds"], reviewed_default=days, **values,
        ))


class StaffBookingRejectView(StaffBookingDecisionView):
    form_class = BookingReasonForm
    heading = "Reject booking"

    def form_valid(self, form):
        return self.form_valid_response(self.submit_operation(
            form,
            BookingService.reject_solo,
            **form.cleaned_data
        ))

class StaffBookingLegacyCancelView(StaffBookingOperationView):
    form_class = BookingReasonForm
    heading = "Cancel legacy booking"

    def get_form_kwargs(self):
        if not BookingPolicy.can_review_booking(self.request.user, self.building):
            raise PermissionDenied("You cannot reconcile bookings for this building.")
        if not self.legacy_booking or self.booking.closed_at is not None:
            raise Http404("This booking is not open for legacy reconciliation.")
        return super().get_form_kwargs()

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["reason"].required = True
        return form

    def form_valid(self, form):
        return self.submit_operation(form, BookingService.cancel_legacy_booking, **form.cleaned_data)


class StaffBookingAllocationView(StaffBookingOperationView):
    """Authorize an operation using the strategy saved on the allocation."""

    strategy_permissions = {}

    group = False
    prepare = False

    def get_form_kwargs(self):
        if not BookingPolicy.can_review_booking(self.request.user, self.building):
            raise PermissionDenied("You cannot reconcile bookings for this building.")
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
    heading = "Review legacy held bed"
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
    heading = "Confirm legacy reservation"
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
    heading = "Confirm legacy group reservations"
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
        ).select_related("academic_year").order_by("-opens_at", "-pk")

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

    def get_initial(self):
        initial = super().get_initial()
        current = list(AcademicYear.objects.filter(is_current=True, is_active=True)[:2])
        if len(current) == 1:
            initial["academic_year"] = current[0].pk
        return initial

    def save_period(self, data):
        return create_booking_period(
            actor=self.request.user,
            building_id=self.building.pk,
            **data,
        )


class StaffBookingPeriodUpdateView(StaffBookingPeriodFormView):
    heading = "Edit booking period"

    def get_form_kwargs(self):
        return dict(super().get_form_kwargs(), classification_required=self.period.academic_year_id is not None)

    @cached_property
    def period(self):
        return _get_staff_url_object(
            BookingPeriod.objects.filter(building_id=self.building.pk),
            self.kwargs["period_pk"],
        )

    def get_initial(self):
        initial = super().get_initial()
        initial["name"] = self.period.name
        initial["academic_year"] = self.period.academic_year_id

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
        if not _can_respond(self.booking, self.request.user, check_expiry=False):
            raise Http404("This invitation is no longer awaiting your response.")
        return super().get_form_kwargs()

    def get(self, request, *args, **kwargs):
        if not _can_respond(self.booking, request.user):
            return redirect(self.get_success_url())
        return super().get(request, *args, **kwargs)

    def form_invalid(self, form):
        if not _can_respond(self.booking, self.request.user):
            return redirect(self.get_success_url())
        return super().form_invalid(form)

    def get_context_data(self, **kwargs):
        participants = list(_participants(self.booking))
        return super().get_context_data(
            booking=self.booking, participants=participants,
            invited_participant=next(p for p in participants if p.student.user_id == self.request.user.pk),
            accepted=sum(
                member.consent_status == BookingParticipant.ConsentStatus.ACCEPTED
                for member in participants
            ),
            **kwargs,
        )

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
        return self.get_groups().select_related("organizer").annotate(
            member_count=Count("memberships"),
            has_live_booking=Exists(BookingRequest.objects.filter(
                roommate_group_id=OuterRef("pk"), closed_at__isnull=True,
            )),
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
