"""Human-readable names for scoped housing choices."""

from django.db.models import Exists, OuterRef

from apps.accommodations.models import Bed, Building, Campus, Floor, Room


def scoped_campus_labels(campuses):
    duplicates = campuses.filter(name=OuterRef("name")).exclude(pk=OuterRef("pk"))
    return campuses.select_related("university").annotate(label_collision=Exists(duplicates))


def scoped_building_labels(buildings):
    duplicates = buildings.filter(
        campus__name=OuterRef("campus__name"), name=OuterRef("name"), code=OuterRef("code"),
    ).exclude(pk=OuterRef("pk"))
    return buildings.select_related("campus__university").annotate(label_collision=Exists(duplicates))


def campus_label(campus):
    if getattr(campus, "label_collision", False):
        return f"{campus.name} · {campus.university.code}"
    return campus.name


def building_label(building):
    label = f"{building.name} · {building.campus.name} · {building.code}"
    if getattr(building, "label_collision", False):
        label += f" · {building.campus.university.code}"
    return label


def bed_label(bed):
    room = bed.room
    return f"{bed.code} · Room {room.full_code} · {building_label(room.floor.building)}"


def hierarchy_choice_labels(field):
    """Decorate the final form queryset so validation and labels share its scope."""
    records = field.queryset
    if records.model is Campus:
        field.queryset = scoped_campus_labels(records)
        field.label_from_instance = campus_label
    elif records.model is Building:
        field.queryset = scoped_building_labels(records)
        field.label_from_instance = building_label
    elif records.model in {Floor, Room, Bed}:
        floor_path = {Floor: "", Room: "floor__", Bed: "room__floor__"}[records.model]
        building_path = floor_path + "building"
        duplicates = records.filter(**{
            building_path + "__campus__name": OuterRef(building_path + "__campus__name"),
            building_path + "__name": OuterRef(building_path + "__name"),
            building_path + "__code": OuterRef(building_path + "__code"),
        }).exclude(**{building_path: OuterRef(building_path)})
        field.queryset = records.select_related(building_path + "__campus__university").annotate(
            label_collision=Exists(duplicates),
        )
        field.label_from_instance = nested_location_label


def nested_location_label(record):
    floor = record if isinstance(record, Floor) else record.floor
    if isinstance(record, Bed):
        primary = f"Bed {record.position} · Room {record.room.full_code}"
    elif isinstance(record, Room):
        primary = f"Room {record.full_code}"
    else:
        primary = ""
    building = floor.building
    location = f"Floor {floor.floor_number} · {building_label(building)}"
    if record.label_collision:
        location += f" · {building.campus.university.code}"
    return f"{primary} · {location}" if primary else location
