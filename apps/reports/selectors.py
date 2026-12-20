from django.db.models import CharField, Count, DateField, Exists, F, Func, OuterRef, Q, Subquery, Value
from django.db.models.functions import Cast, JSONObject
from django.utils import timezone

from apps.accommodations.inventory import countable_inventory, inventory_counts
from apps.accommodations.models import Bed, Campus
from apps.assignments.models import AllocationRequest, AllocationRequestMember, Assignment, TransferRequest
from apps.assignments.selectors import assignment_deadlines, assignments_visible_to, visible_source_transfers
from apps.assignments.services.commitment_queries import active_housing_assignments
from apps.bookings.models.booking_models import BookingParticipant, BookingRequest
from apps.core.models.audit import AuditRecord
from apps.core.policies.base import BasePolicy
from apps.profiles.models import ImportBatch, Student, StudentAssignCampus, StudentBuildingPlacement


BED_BUILDING = "room__floor__building"
ASSIGNMENT_BUILDING = f"bed__{BED_BUILDING}"
TRANSFER_BUILDING = f"source_assignment__{ASSIGNMENT_BUILDING}"


def selected_buildings(buildings, filters):
    for field, path in (("university", "campus__university"), ("campus", "campus"), ("building", "pk")):
        if value := filters.get(field):
            buildings = buildings.filter(**{path: value.pk})
    return buildings


def in_buildings(query, path, buildings):
    return query.filter(**{f"{path}__in": buildings.order_by().values("pk")})


def date_conditions(field, filters):
    dates = Q()
    if start := filters.get("from_date"):
        dates &= Q(**{f"{field}__gte": start})
    if end := filters.get("to_date"):
        dates &= Q(**{f"{field}__lte": end})
    return dates


def activity(query, filters, field, campus=None):
    if filters["from_date"] or filters["to_date"]:
        # Compare calendar dates in each record's source campus. Imports have
        # no single campus and use the configured application timezone.
        zone = F(f"{campus}__timezone") if campus else Value(timezone.get_default_timezone_name())
        query = query.alias(activity_day=Cast(Func(zone, F(field), function="timezone"), DateField()))
        query = query.filter(date_conditions("activity_day", filters))
    if status := filters.get("status"):
        query = query.filter(status=status)
    return query.order_by(f"-{field}", "pk")


def inventory(buildings, filters, actor):
    beds = countable_inventory(in_buildings(Bed.objects.all(), BED_BUILDING, buildings).order_by())
    grouped = filters.get("breakdown") == "campus"
    if grouped:
        places = Campus.objects.select_related("university")
        if filters.get("building") or not BasePolicy.is_global_admin(actor):
            places = places.filter(pk__in=buildings.order_by().values("campus_id"))
        if campus := filters.get("campus"):
            places = places.filter(pk=campus.pk)
        if university := filters.get("university"):
            places = places.filter(university=university)
        scope = f"{BED_BUILDING}__campus_id"
        order = ("university__name", "name", "pk")
    else:
        places = buildings.select_related("campus__university")
        scope = f"{BED_BUILDING}_id"
        order = ("campus__university__name", "campus__name", "name", "pk")
    counts = beds.filter(**{scope: OuterRef("pk")}).values(scope).annotate(
        metrics=JSONObject(**inventory_counts()),
    ).values("metrics")
    return places.annotate(metrics=Subquery(counts)).order_by(*order)


def inventory_summary(buildings):
    return countable_inventory(in_buildings(Bed.objects.all(), BED_BUILDING, buildings)).aggregate(**inventory_counts())


def students(buildings, filters, actor):
    placement = StudentAssignCampus.objects.covering_date().filter(student=OuterRef("pk")).order_by()
    designation = StudentBuildingPlacement.objects.effective_on().filter(
        campus_placement__student=OuterRef("pk"),
    ).order_by()
    current = active_housing_assignments().filter(student=OuterRef("pk")).order_by()
    query = Student.objects.only("student_id", "first_name", "middle_name", "last_name", "eligibility_status").annotate(
        campus_name=Subquery(placement.values("campus__name")),
        designation_name=Subquery(designation.values("building__name")),
        housing=Subquery(current.annotate(details=JSONObject(
            status="status", campus=f"{ASSIGNMENT_BUILDING}__campus__name", building=f"{ASSIGNMENT_BUILDING}__name",
            floor="bed__room__floor__floor_number", room="bed__room__position", bed="bed__position",
            arrival="expected_check_in", departure="expected_check_out",
        )).values("details")),
    )
    if building := filters.get("building"):
        query = query.filter(
            Exists(designation.filter(building=building)) | Exists(current.filter(**{ASSIGNMENT_BUILDING: building})),
        )
    elif campus := filters.get("campus"):
        query = query.filter(
            Exists(placement.filter(campus=campus)) | Exists(current.filter(**{f"{ASSIGNMENT_BUILDING}__campus": campus})),
        )
    elif university := filters.get("university"):
        query = query.filter(
            Exists(placement.filter(campus__university=university))
            | Exists(current.filter(**{f"{ASSIGNMENT_BUILDING}__campus__university": university})),
        )
    if status := filters["status"]:
        query = query.filter(Exists(current) if status == "current" else ~Exists(current))
    if term := filters["q"]:
        query = query.filter(student_id__icontains=term)
    return query.order_by("student_id", "pk")


def bookings(buildings, filters, actor):
    query = in_buildings(BookingRequest.objects.all(), BED_BUILDING, buildings).select_related(
        "applicant", "roommate_group", "decided_by", f"{BED_BUILDING}__campus",
    ).defer("decision_notes", "closure_reason")
    if kind := filters["kind"]:
        query = query.filter(roommate_group__isnull=kind == "individual")
    if term := filters["q"]:
        roster = BookingParticipant.objects.filter(booking=OuterRef("pk"), student__student_id__icontains=term)
        query = query.alias(group_reference=Cast("roommate_group_id", CharField())).filter(
            Q(applicant__student_id__icontains=term) | Q(pk__icontains=term)
            | Q(group_reference__icontains=term) | Exists(roster),
        )
    student_cancellation = AuditRecord.objects.filter(
        resource_type="bookingrequest", event="booking.cancelled", actor_role="STUDENT",
        reference=Cast(OuterRef("pk"), CharField()),
    )
    query = query.annotate(participant_count=Count("participants"), student_cancellation=Exists(student_cancellation))
    return activity(query, filters,
                    "submitted_at", f"{BED_BUILDING}__campus")


def allocations(buildings, filters, actor):
    query = in_buildings(AllocationRequest.objects.filter(source=AllocationRequest.Source.ADMINISTRATIVE),
                         "building", buildings).select_related("building__campus", "requested_by", "decided_by")
    query = query.annotate(member_count=Count("members"),
                           reservation_count=Count("members__assignment"))
    if method := filters["kind"]:
        query = query.filter(allocation_strategy=method)
    if term := filters["q"]:
        members = AllocationRequestMember.objects.filter(
            allocation_request=OuterRef("pk"), student__student_id__icontains=term,
        )
        query = query.filter(Q(pk__icontains=term) | Exists(members))
    return activity(query, filters, "created_at", "building__campus")


def arrivals(buildings, filters, actor):
    query = assignment_deadlines(in_buildings(assignments_visible_to(actor), ASSIGNMENT_BUILDING, buildings))
    query = query.alias(
        arrival_day=Cast(Func(F(f"{ASSIGNMENT_BUILDING}__campus__timezone"), F("actual_check_in"),
                              function="timezone"), DateField()),
        departure_day=Cast(Func(F(f"{ASSIGNMENT_BUILDING}__campus__timezone"), F("actual_check_out"),
                                function="timezone"), DateField()),
    )
    events = {
        "expected_arrival": Q(status=Assignment.Status.RESERVED, transfer_request__isnull=True,
                              last_day__gte=F("campus_date")) & date_conditions("expected_check_in", filters),
        "check_in": Q(actual_check_in__isnull=False) & date_conditions("arrival_day", filters),
        "overdue": Q(status=Assignment.Status.RESERVED, check_in_deadline__lt=F("campus_date"))
        & date_conditions("check_in_deadline", filters),
        "expected_departure": Q(status=Assignment.Status.CHECKED_IN, expected_check_out__isnull=False)
        & date_conditions("expected_check_out", filters),
        "check_out": Q(actual_check_out__isnull=False) & date_conditions("departure_day", filters),
    }
    query = query.annotate(**events)
    selected = filters["status"]
    match = Q()
    for event in ((selected,) if selected else events):
        match |= Q(**{event: True})
    if term := filters["q"]:
        query = query.filter(Q(student__student_id__icontains=term) | Q(pk__icontains=term))
    return query.filter(match).order_by("-expected_check_in", "pk")


def transfers(buildings, filters, actor):
    query = in_buildings(TransferRequest.objects.all(), TRANSFER_BUILDING, buildings)
    query = visible_source_transfers(query, actor).select_related(
        "source_assignment__student", f"{TRANSFER_BUILDING}__campus", f"destination_bed__{BED_BUILDING}__campus",
        "batch__roommate_group",
    )
    if kind := filters["kind"]:
        query = query.filter(batch__isnull=True) if kind == "individual" else query.filter(batch__kind=kind)
    if term := filters["q"]:
        query = query.alias(batch_reference=Cast("batch_id", CharField())).filter(
            Q(pk__icontains=term) | Q(batch_reference__icontains=term)
            | Q(source_assignment__student__student_id__icontains=term),
        )
    return activity(query, filters, "created_at", f"{TRANSFER_BUILDING}__campus")


def imports(buildings, filters, actor):
    query = ImportBatch.objects.select_related("created_by").only(
        "kind", "operation_mode", "status", "created_at", "completed_at", "total_rows",
        "created_rows", "updated_rows", "failed_rows", "skipped_rows", "created_by__username",
    )
    if kind := filters["kind"]:
        query = query.filter(kind=kind)
    if operation := filters["operation"]:
        query = query.filter(operation_mode=operation)
    if term := filters["q"]:
        query = query.filter(pk__icontains=term)
    return activity(query, filters, "created_at")
