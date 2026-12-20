from django import forms
from django.db.models import CharField, DateField, Exists, ExpressionWrapper, F, Func, OuterRef, Q, Subquery, Value
from django.db.models.functions import Cast, Coalesce, Concat, Greatest, Length, LPad
from django.utils.translation import gettext_lazy as _

from apps.accommodations.location_forms import (
    ScopedCampusChoiceField, bind_campus_building, campus_choices_for, validate_campus_building,
)
from apps.accommodations.models import Bed, Building
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.presentation import BuildingChoiceField, student_search
from apps.assignments.selectors import assignment_deadlines, assignments_visible_to, operational_bed_positions
from apps.assignments.services.reception import open_transfers, pending_checkouts
from apps.core.policies.assignment_policy import AssignmentPolicy
from apps.profiles.models import StudentBuildingPlacement


BUILDING = "bed__room__floor__building"
ALLOCATION = "allocation_member__allocation_request"
QUEUES = {
    "arrivals": _("Expected arrivals"),
    "overdue": _("Overdue arrivals"),
    "departures": _("Expected departures"),
    "recent": _("Recent operations"),
}


class ReceptionFilters(forms.Form):
    campus = ScopedCampusChoiceField(queryset=None, required=False, empty_label=_("All campuses"))
    building = BuildingChoiceField(queryset=None, required=False, empty_label=_("All buildings"))
    day = forms.DateField(label=_("Planned date"), required=False, input_formats=["%Y-%m-%d"],
                          widget=forms.DateInput(attrs={"type": "date"}))
    status = forms.ChoiceField(required=False, choices=[("", _("All statuses")), *Assignment.Status.choices])
    q = forms.CharField(label=_("Student name or ID"), required=False, max_length=100)
    location = forms.CharField(label=_("Room or bed reference"), required=False, max_length=40)
    group = forms.UUIDField(label=_("Group reference"), required=False)

    def __init__(self, data, actor, queue):
        super().__init__(data)
        buildings = Building.objects.all()
        if not AssignmentPolicy.is_global_admin(actor):
            buildings = buildings.filter(pk=AssignmentPolicy.managed_building(actor).pk)
        self.fields["campus"].queryset = campus_choices_for(buildings)
        self.fields["building"].queryset = buildings.select_related("campus", "campus__university").order_by(
            "campus__name", "name", "pk",
        )
        bind_campus_building(self)
        if queue == "recent":
            self.fields["day"].label = _("Operation date")
        for field in self.fields.values():
            widget = field.widget
            widget.attrs["class"] = (
                "form-select form-select-sm" if isinstance(widget, forms.Select) else "form-control form-control-sm"
            )

    def clean(self):
        data = super().clean()
        validate_campus_building(self, data)
        return data


def queue_data(actor, filters, queue, *, include_counts=True):
    pending = pending_checkouts().filter(assignment_id=OuterRef("pk"))
    assignments = assignment_deadlines(assignments_visible_to(actor)).alias(
        last_operation=Coalesce("actual_check_out", "actual_check_in"),
        requested_departure=Subquery(pending.values("requested_checkout_date")[:1]),
    ).alias(
        operation_day=Cast(
            Func(F(f"{BUILDING}__campus__timezone"), F("last_operation"), function="timezone"), DateField(),
        ),
    )
    for field, lookup in (
        ("campus", f"{BUILDING}__campus"), ("building", BUILDING), ("status", "status"),
    ):
        if filters.get(field):
            assignments = assignments.filter(**{lookup: filters[field]})
    if filters.get("q"):
        assignments = assignments.filter(student_search(filters["q"], "student__"))
    if filters.get("location"):
        location = filters["location"]
        # Codes are derived by the inventory models from their numeric positions.
        room_position = Cast("bed__room__position", CharField())
        bed_position = Cast("bed__position", CharField())
        room_number = Concat(
            Cast("bed__room__floor__floor_number", CharField()),
            LPad(room_position, Greatest(2, Length(room_position)), Value("0")),
        )
        room_code = Concat(Cast(f"{BUILDING}__building_number", CharField()), Value("-"), room_number)
        assignments = assignments.alias(
            reception_room=room_code,
            reception_bed=Concat(room_code, Value("-B"), LPad(bed_position, Greatest(2, Length(bed_position)), Value("0"))),
        )
        match = Q(reception_room__icontains=location) | Q(reception_bed__icontains=location)
        if location.isascii() and location.isdecimal() and len(location) <= 9:
            match |= Q(bed__position=int(location)) | Q(bed__room__position=int(location))
        assignments = assignments.filter(match)
    if filters.get("group"):
        assignments = assignments.filter(
            **{f"{ALLOCATION}__pk": filters["group"], f"{ALLOCATION}__request_type": AllocationRequest.RequestType.GROUP},
        )

    reserved = Q(status=Assignment.Status.RESERVED)
    conditions = {
        "arrivals": reserved & Q(check_in_deadline__gte=F("campus_date")),
        "overdue": reserved & Q(check_in_deadline__lt=F("campus_date")),
        "departures": Q(status=Assignment.Status.CHECKED_IN) & (
            Q(expected_check_out__isnull=False) | Q(Exists(pending))
        ),
        "recent": Q(operation_day__gte=ExpressionWrapper(F("campus_date") - 6, DateField()),
                    operation_day__lte=F("campus_date")),
    }
    if filters.get("day"):
        day = filters["day"]
        for key in ("arrivals", "overdue"):
            conditions[key] &= Q(expected_check_in=day)
        conditions["departures"] &= Q(expected_check_out=day) | Q(requested_departure=day)
        conditions["recent"] &= Q(operation_day=day)
    counts = {key: assignments.filter(condition).count() for key, condition in conditions.items()} if include_counts else {}
    order = {
        "arrivals": ("expected_check_in",), "overdue": ("check_in_deadline",),
        "departures": (F("requested_departure").asc(nulls_last=True), F("expected_check_out").asc(nulls_last=True)),
        "recent": (F("last_operation").desc(nulls_last=True),),
    }
    rows = assignments.filter(conditions[queue]).select_related(
        f"{ALLOCATION}__booking_request__roommate_group",
        "student__user", "transfer_request__source_assignment__student",
        "transfer_request__source_assignment__bed__room__floor__building",
    ).annotate(
        pending_departure=F("requested_departure"),
        has_open_transfer=Exists(open_transfers().filter(source_assignment_id=OuterRef("pk"))),
        authorized_placement=Exists(StudentBuildingPlacement.objects.effective_on().filter(
            campus_placement__student_id=OuterRef("student_id"), building_id=OuterRef(f"{BUILDING}_id"),
        )),
        operational_bed=Exists(operational_bed_positions(Bed.objects.filter(pk=OuterRef("bed_id")))),
    ).order_by(*order[queue], "pk")
    return rows, counts
