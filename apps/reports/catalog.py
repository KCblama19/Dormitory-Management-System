from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.assignments.models import AllocationRequest, Assignment, TransferBatch, TransferRequest
from apps.bookings.models.booking_models import BookingRequest
from apps.core.timezones import compact_utc_offset
from apps.profiles.models import ImportBatch

from . import selectors


@dataclass(frozen=True)
class Report:
    title: str
    description: str
    columns: tuple
    query: object
    cells: object
    choices: tuple = ()
    search: str = ""
    history: bool = False
    location: bool = True
    detail: object = None


def timestamp(value: datetime | None, campus=None):
    if value is None:
        return ""
    zone = ZoneInfo(campus.timezone) if campus else timezone.get_default_timezone()
    return f"{value.astimezone(zone):%Y-%m-%d %H:%M} {compact_utc_offset(zone, value)}"


def actor(user):
    # Avoid emails, contact details and free-form narrative fields.
    return user.username if user else ""


def location(building):
    return building.campus.name, building.name


def bed_location(bed):
    return (*location(bed.room.floor.building), bed.room.room_number, bed.position)


INVENTORY_COLUMNS = (
    ("physical", _("Physical beds")),
    ("operational_capacity", _("Operational capacity")),
    ("occupied", _("Occupied")),
    ("reserved", _("Reserved")),
    ("held", _("Held")),
    ("uncommitted", _("Uncommitted available")),
    ("unavailable", _("Unavailable")),
    ("retired", _("Retired")),
    ("occupancy_rate", _("Physical occupancy rate")),
)


def inventory_values(counts):
    counts = counts or {}
    physical = counts.get("physical", 0)
    rate = f'{counts.get("occupied", 0) / physical:.1%}' if physical else _("N/A")
    return (*(counts.get(key, 0) for key, _label in INVENTORY_COLUMNS[:-1]), rate)


def inventory_cells(place):
    building = getattr(place, "campus", None)
    campus = building or place
    return campus.university.name, campus.name, place.name if building else "", *inventory_values(place.metrics)


def student_cells(row):
    housing = row.housing or {}
    status = dict(Assignment.Status.choices).get(housing.get("status"), _("No current accommodation"))
    room = f'{housing["floor"]}{housing["room"]:02d}' if housing else ""
    return (row.student_id, row.full_name, row.campus_name, row.designation_name,
            row.get_eligibility_status_display(), status, housing.get("campus"), housing.get("building"), room,
            housing.get("bed"), housing.get("arrival"), housing.get("departure"))


BOOKING_TYPES = (("individual", _("Individual")), ("group", _("Group")))


def booking_cells(row):
    building = row.room.floor.building
    campus = building.campus
    kind = _("Group") if row.roommate_group_id else _("Individual")
    closure = _("Student cancellation or withdrawal") if row.student_cancellation else ""
    return (row.pk, kind, row.applicant.student_id, row.roommate_group_id, *location(building),
            max(1, row.participant_count), timestamp(row.submitted_at, campus), row.get_status_display(),
            actor(row.decided_by), timestamp(row.decided_at, campus), timestamp(row.closed_at, campus), closure)


def allocation_cells(row):
    campus = row.building.campus
    return (row.pk, row.get_allocation_strategy_display(), *location(row.building), actor(row.requested_by),
            row.get_status_display(), actor(row.decided_by), row.member_count, row.reservation_count,
            timestamp(row.created_at, campus), timestamp(row.decided_at, campus), row.expected_check_in)


ARRIVAL_EVENTS = (
    ("expected_arrival", _("Expected arrival")), ("check_in", _("Completed check-in")),
    ("overdue", _("Overdue reservation")), ("expected_departure", _("Expected departure")),
    ("check_out", _("Completed checkout")),
)


def arrival_cells(row):
    campus = row.bed.room.floor.building.campus
    events = ", ".join(str(label) for key, label in ARRIVAL_EVENTS if getattr(row, key))
    return (row.pk, row.student.student_id, *bed_location(row.bed), row.get_status_display(), events,
            row.expected_check_in, row.check_in_deadline, row.grace_period_days, timestamp(row.actual_check_in, campus),
            row.expected_check_out, timestamp(row.actual_check_out, campus))


def transfer_cells(row):
    source = row.source_assignment
    campus = source.bed.room.floor.building.campus
    return (row.pk, row.batch.get_kind_display() if row.batch_id else _("Individual"), row.batch_id,
            row.batch.roommate_group_id if row.batch_id else None, source.student.student_id,
            *bed_location(source.bed), *bed_location(row.destination_bed), row.get_status_display(),
            timestamp(row.created_at, campus), timestamp(row.decided_at, campus), row.approved_move_date,
            timestamp(row.completed_at, campus), timestamp(row.cancelled_at, campus))


def import_cells(row):
    return (row.pk, actor(row.created_by), row.get_kind_display(), row.get_operation_mode_display(),
            timestamp(row.created_at), timestamp(row.completed_at), row.get_status_display(),
            row.total_rows, row.created_rows + row.updated_rows, row.failed_rows, row.skipped_rows)


CAMPUS_BUILDING = (_("Campus"), _("Building"))
BED_LOCATION = (*CAMPUS_BUILDING, _("Room"), _("Bed"))
REFERENCE_SEARCH = _("Search by reference")
STUDENT_SEARCH = _("Search by student ID or reference")

REPORTS = {
    "occupancy": Report(
        _("Occupancy and capacity"),
        _("Current inventory. Physical beds exclude retired positions. Occupancy rate is checked-in beds divided "
          "by physical beds. Operational capacity counts currently usable bed positions. Unavailable beds are "
          "non-retired positions outside that capacity. Commitments can overlap unavailable inventory. Holds "
          "remain active until released or consumed."),
        (_("University"), *CAMPUS_BUILDING, *(label for _, label in INVENTORY_COLUMNS)),
        selectors.inventory, inventory_cells,
        choices=(("breakdown", _("Group by"), (("campus", _("Campus")),)),),
    ),
    "students": Report(
        _("Student accommodation"),
        _("Current effective placement and reserved or occupied accommodation. Location filters match placement "
          "or current assignment. Institutional eligibility is one input to booking and allocation decisions."),
        (_("Student ID"), _("Student"), _("Effective campus"), _("Authorized building"), _("Housing eligibility"),
         _("Accommodation"), _("Housing campus"), _("Housing building"), _("Room"), _("Bed"),
         _("Expected arrival"), _("Expected departure")),
        selectors.students, student_cells,
        choices=(("status", _("Accommodation"), (("current", _("With accommodation")),
                                                  ("none", _("Without accommodation")))),),
        search=_("Search by student ID"),
    ),
    "bookings": Report(
        _("Booking activity"),
        _("One row per booking. Dates filter submission in the booking campus. Affected students counts the "
          "recorded roster, with the applicant counted for legacy requests without a participant roster."),
        (_("Booking"), _("Type"), _("Applicant ID"), _("Group reference"), *CAMPUS_BUILDING,
         _("Affected students"), _("Submitted"), _("Status"), _("Decided by"), _("Decision date"), _("Closed"),
         _("Recorded withdrawal context")),
        selectors.bookings, booking_cells, choices=(
            ("status", _("Status"), BookingRequest.Status.choices), ("kind", _("Type"), BOOKING_TYPES),
        ), history=True, search=STUDENT_SEARCH,
        detail=lambda row: reverse("bookings:staff_booking_detail", args=[row.room.floor.building_id, row.pk]),
    ),
    "allocations": Report(
        _("Administrative allocation"),
        _("Dates filter creation in the allocation campus. Reservations created counts recorded assignments, "
          "including those that subsequently changed status."),
        (_("Allocation"), _("Method"), *CAMPUS_BUILDING, _("Initiated by"), _("Status"), _("Decided by"),
         _("Affected students"), _("Reservations created"), _("Created"), _("Decision date"), _("Expected arrival")),
        selectors.allocations, allocation_cells, choices=(
            ("status", _("Status"), AllocationRequest.Status.choices),
            ("kind", _("Method"), AllocationRequest.AllocationStrategy.choices),
        ), history=True, search=STUDENT_SEARCH,
        detail=lambda row: reverse("assignments:allocation-request-detail", args=[row.pk]),
    ),
    "arrivals": Report(
        _("Arrivals and departures"),
        _("Dates filter the matching event: expected dates, actual campus-local check-in or checkout, "
          "or the check-in deadline for overdue reservations. An arrival can be overdue while still in its grace "
          "window. Transfers can record physical arrival and departure. Expected departure uses the assignment schedule."),
        (_("Assignment"), _("Student ID"), *BED_LOCATION, _("Status"), _("Matching events"), _("Expected arrival"),
         _("Arrival deadline"), _("Grace days"), _("Check-in"), _("Expected departure"), _("Checkout")),
        selectors.arrivals, arrival_cells, choices=(("status", _("Event"), ARRIVAL_EVENTS),),
        history=True, search=STUDENT_SEARCH,
        detail=lambda row: reverse("assignments:assignment-detail", args=[row.pk]),
    ),
    "transfers": Report(
        _("Transfers"),
        _("One row per transfer request and student, with a shared reference for group or bulk requests. Filters "
          "use the source location and campus-local request date. Approval and physical completion have separate dates."),
        (_("Transfer"), _("Type"), _("Batch reference"), _("Group reference"), _("Student ID"),
         _("Source campus"), _("Source building"), _("Source room"), _("Source bed"),
         _("Destination campus"), _("Destination building"), _("Destination room"), _("Destination bed"),
         _("Status"), _("Requested"), _("Decision date"), _("Approved move date"), _("Completed"), _("Cancelled")),
        selectors.transfers, transfer_cells, choices=(
            ("status", _("Status"), TransferRequest.Status.choices),
            ("kind", _("Type"), (("individual", _("Individual")), *TransferBatch.Kind.choices)),
        ), history=True, search=STUDENT_SEARCH,
    ),
    "imports": Report(
        _("Bulk imports"),
        _("Dates filter batch submission in the application timezone. Successful rows are created plus updated "
          "rows. Processing counts can change while a batch runs."),
        (_("Import batch"), _("Initiated by"), _("Kind"), _("Operation"), _("Submitted"), _("Completed"),
         _("Status"), _("Total rows"), _("Successful"), _("Failed"), _("Skipped")),
        selectors.imports, import_cells, choices=(
            ("status", _("Status"), ImportBatch.Status.choices), ("kind", _("Kind"), ImportBatch.Kind.choices),
            ("operation", _("Operation"), ImportBatch.OperationMode.choices),
        ), history=True, location=False, search=REFERENCE_SEARCH,
        detail=lambda row: reverse("profiles:import-detail", args=[row.pk]),
    ),
}
