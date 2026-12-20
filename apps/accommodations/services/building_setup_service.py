from django.db import transaction

from apps.core.audit.services import record
from apps.accommodations.models import Building, Floor
from apps.accommodations.services.floor_service import FloorService
from apps.accommodations.services.room_service import RoomService
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.policies import AccommodationPolicy as Policy


class BuildingSetupService:
    MAX_FLOORS = 30
    MAX_ROOMS = RoomService.MAX_ROOMS_PER_REQUEST
    MAX_BEDS = RoomService.MAX_BEDS_PER_REQUEST
    MAX_FLOOR_ROOM_CAPACITY = 32767

    @staticmethod
    def inventory(building):
        return [
            [pk, number] for pk, number in
            building.floors.order_by("floor_number").values_list("pk", "floor_number")
        ]

    @classmethod
    @transaction.atomic
    def generate(
        cls, *, actor, building, floor_count, max_rooms_per_floor, rooms_per_floor,
        gender_configuration, bed_configuration_override, expected_inventory,
        expected_configuration,
    ):
        building = FloorService._get_locked_building(building, mode="exclusive")
        if not Policy.can_create_floor(actor, building):
            raise PermissionDenied("You do not have permission to set up this building.")
        if not (building.is_active and building.campus.is_active and building.campus.university.is_active):
            raise ValidationError("The building and its parent locations must be active.")

        limits = (
            (floor_count, 1, cls.MAX_FLOORS),
            (max_rooms_per_floor, 1, cls.MAX_FLOOR_ROOM_CAPACITY),
            (rooms_per_floor, 0, cls.MAX_ROOMS),
        )
        if any(type(value) is not int or not low <= value <= high for value, low, high in limits):
            raise ValidationError("Enter whole numbers within the setup limits.")
        if rooms_per_floor > max_rooms_per_floor:
            raise ValidationError("Rooms to generate cannot exceed the floor's room capacity.")

        current = cls.inventory(building)
        if current != expected_inventory:
            raise ConflictError("Floor inventory changed. Reload setup and review the remaining slots.")
        if floor_count > building.max_floors - len(current):
            raise ValidationError("The building does not have enough remaining floor slots.")

        gender_configuration = gender_configuration or None
        if gender_configuration is not None and gender_configuration not in Floor.GenderConfiguration.values:
            raise ValidationError("Select a valid floor gender configuration.")
        if gender_configuration and building.gender_policy != Building.GenderPolicy.MIXED:
            raise ValidationError("Floor gender can only be selected in a mixed-gender building.")

        # The exclusive Building lock precedes the shared configuration lock,
        # in the same order as an ordinary floor creation.
        configuration = FloorService._get_configuration(
            bed_configuration_override or building.default_bed_configuration
        )
        FloorService._validate_active_configuration(configuration)
        if [configuration.pk, configuration.bed_count] != expected_configuration:
            raise ConflictError("Bed configuration changed. Reload setup and review the capacity.")
        room_count = floor_count * rooms_per_floor
        bed_count = room_count * configuration.bed_count
        if room_count > cls.MAX_ROOMS or bed_count > cls.MAX_BEDS:
            raise ValidationError(
                f"Use smaller batches of up to {cls.MAX_ROOMS} rooms and {cls.MAX_BEDS} beds."
            )

        for _ in range(floor_count):
            floor = FloorService.create_floor(
                actor=actor, building=building, max_rooms_per_floor=max_rooms_per_floor,
                gender_configuration=gender_configuration,
                bed_configuration_override=bed_configuration_override,
            )
            for _ in range(rooms_per_floor):
                RoomService.create_room(actor=actor, floor=floor)
        record("inventory.building_generated", building, actor=actor, building=building,
               context={"floor_count": floor_count, "room_count": room_count, "bed_count": bed_count})
        return floor_count, room_count, bed_count
