"""Read-only, bounded operational previews for the global administrator."""

from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import Count, Prefetch
from django.urls import reverse
from django.utils import timezone

from apps.accommodations.inventory import BED_LEGEND, UNCOMMITTED, bed_inventory, bed_state
from apps.accommodations.location_forms import campus_choices_for
from apps.accommodations.models import Bed, Building, Floor, Room
from apps.assignments.reception import queue_data
from apps.assignments.services.commitment_queries import open_booking_holds
from apps.bookings.models.booking_models import BookingRequest
from apps.core.audit.selectors import directory, present
from apps.profiles.models import Student


def selected_record(records, value):
    """Resolve a choice only within its already selected parent."""
    return next((record for record in records if str(record.pk) == value), records[0] if records else None)


def floor_workspace(params, *, building=None):
    if building is not None:
        campus, campuses, buildings = building.campus, [building.campus], [building]
    else:
        campuses = list(campus_choices_for(Building.objects.all()))
        campus = selected_record(campuses, params.get("campus"))
        buildings = list(Building.objects.filter(campus=campus).order_by("name", "pk")) if campus else []
        building = selected_record(buildings, params.get("building"))
    floors = list(Floor.objects.filter(building=building).order_by("floor_number", "pk")) if building else []
    floor = selected_record(floors, params.get("floor"))
    page = None
    if floor:
        beds = bed_inventory(Bed.objects.for_floor(floor)).order_by("position", "pk")
        rooms = Room.objects.filter(floor=floor).select_related(
            "floor__building__default_bed_configuration", "floor__bed_configuration_override",
            "bed_configuration_override",
        ).prefetch_related(Prefetch("beds", queryset=beds, to_attr="inventory_beds")).order_by("position", "pk")
        page = Paginator(rooms, 12).get_page(params.get("room_page"))
        for room in page:
            room.physical_bed_count = sum(bed.status != Bed.Status.RETIRED for bed in room.inventory_beds)
            room.uncommitted_bed_count = 0
            for bed in room.inventory_beds:
                state = bed_state(bed)
                bed.state_label, bed.state_tone, bed.state_icon = state
                room.uncommitted_bed_count += state == UNCOMMITTED
    return {"campuses": campuses, "campus": campus, "buildings": buildings, "building": building,
            "floors": floors, "floor": floor, "page": page, "legend": BED_LEGEND}


def booking_distribution():
    counts = dict(BookingRequest.objects.order_by().values("status").annotate(total=Count("pk")).values_list("status", "total"))
    total = sum(counts.values())
    rows = []
    offset = 0
    for code, label in BookingRequest.Status.choices:
        count = counts.get(code, 0)
        if count:
            size = count / total * 100
            rows.append({"code": code, "label": label, "count": count, "size": size, "offset": -offset})
            offset += size
    return {"rows": rows, "total": total}


def administrator_context(actor, params, context):
    # Authorization has already been resolved by dashboard_context.
    metrics = context["bed_metrics"]
    unavailable = metrics["maintenance"] + metrics["out_of_service"] + metrics["unavailable_positions"]
    arrivals, counts = queue_data(actor, {}, "arrivals")
    departures, _ = queue_data(actor, {}, "departures", include_counts=False)
    campuses = list(context["campus_occupancy"])
    scale = max((max(row["physical"], row["occupied"], row["reserved"]) for row in campuses), default=0) or 1
    # All three series use the same scale and preserve independent commitments.
    for row in campuses:
        row["bars"] = [{"label": label, "value": value, "height": round(value / scale * 100, 2),
                        "y": round(100 - value / scale * 100, 2), "tone": tone, "x": index * 30 + 7}
                       for index, (label, value, tone) in enumerate((
            ("Physical", row["physical"], "physical"), ("Occupied", row["occupied"], "occupied"),
            ("Reserved", row["reserved"], "reserved"),
        ))]
    now = timezone.now()
    return {
        "floor_workspace": floor_workspace(params), "campus_occupancy": campuses, "campus_scale": scale,
        "booking_distribution": booking_distribution(), "operational_capacity": metrics["physical"] - unavailable,
        "unavailable_inventory": unavailable,
        "occupancy_percent": f'{metrics["occupied"] / metrics["physical"]:.1%}' if metrics["physical"] else None,
        "occupancy_detail": f'{metrics["occupied"]} of {metrics["physical"]} physical beds' if metrics["physical"] else "No physical beds",
        "reception_counts": counts, "expected_arrivals": list(arrivals[:3]), "expected_departures": list(departures[:3]),
        "recent_activity": [present(row) for row in directory({}, legacy=False)[:6]],
        "student_total": Student.objects.count(),
        "expiring_holds": open_booking_holds().filter(participant__booking__expires_at__gt=now,
                                                     participant__booking__expires_at__lte=now + timedelta(hours=24)).count(),
        "reception_url": reverse("assignments:reception"),
    }
