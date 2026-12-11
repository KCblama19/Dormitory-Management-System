from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef
from django.shortcuts import render
from django.urls import reverse

from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.views.base import HierarchyView, scoped_records
from apps.assignments.models import Assignment
from apps.assignments.services.commitment_queries import open_booking_holds
from apps.core.policies.accommodation_policy import AccommodationPolicy as Policy


def bed_inventory(beds):
    assignments = Assignment.objects.filter(bed_id=OuterRef("pk"))
    return beds.annotate(
        reserved=Exists(assignments.filter(status=Assignment.Status.RESERVED)),
        occupied=Exists(assignments.filter(status=Assignment.Status.CHECKED_IN)),
        held=Exists(open_booking_holds().filter(bed_id=OuterRef("pk"))),
    )


class RecordDetailView(HierarchyView):
    def get(self, request, *args, **kwargs):
        obj = self.record()
        self.actions = []
        self.children = None
        self.parents = []
        self.campus = None
        self.admin = Policy.is_global_admin(request.user)
        self.actor = request.user
        description = None

        if isinstance(obj, Campus):
            facts = self.campus_details(obj)
        elif isinstance(obj, Building):
            facts = self.building_details(obj)
        elif isinstance(obj, Floor):
            facts = self.floor_details(obj)
        elif isinstance(obj, Room):
            facts = self.room_details(obj)
        elif isinstance(obj, Bed):
            facts = self.bed_details(obj)
        else:
            facts = self.configuration_details(obj)
            description = (
                "Buildings set the default. Floor overrides take precedence over that "
                "default, and room overrides take precedence over both. Existing rooms "
                "retain their physical beds when a configured limit changes."
            )

        return render(request, "accommodation/detail.html", {
            "title": str(obj), "description": description, "record": obj,
            "route": self.route, "facts": facts, "actions": self.actions,
            "workspace_campus": self.campus,
            "children": self.children, "parents": self.parents,
            "directory_url": self.url("list"), "directory_label": self.plural,
        })

    def action(self, obj, suffix, title, policy, *, confirmation=False):
        if policy(self.actor, obj):
            self.actions.append((self.url(suffix, obj), title, confirmation))

    def active_actions(self, obj, activate, deactivate):
        self.action(
            obj, "deactivate" if obj.is_active else "activate",
            "Deactivate" if obj.is_active else "Activate",
            deactivate if obj.is_active else activate, confirmation=True,
        )

    def child_records(self, obj, model, parent, can_create, *, extra=None):
        route = model._meta.model_name
        query = urlencode({parent: obj.pk})
        records = scoped_records(model, self.actor).filter(**{parent: obj})
        if model is Bed:
            records = bed_inventory(records)
        page = Paginator(records.order_by(*model._meta.ordering, "pk"), 25).get_page(
            self.request.GET.get("page")
        )
        self.children = {
            "label": model._meta.verbose_name_plural.capitalize(),
            "directory": reverse(f"accommodation:{route}-list") + "?" + query,
            "detail_route": f"accommodation:{route}-detail",
            "route": route,
            "page": page,
        }
        if can_create:
            self.children["create"] = reverse(f"accommodation:{route}-create") + "?" + query
            self.children["create_label"] = f"Add {model._meta.verbose_name}"
            if extra:
                self.children["extra"] = reverse(f"accommodation:{route}-{extra}") + "?" + query

    def campus_parent(self, campus):
        self.campus = campus
        if self.admin:
            self.parents.extend([
                (reverse("university:university-list"), campus.university.name),
                (reverse("accommodation:campus-detail", args=[campus.pk]), campus.name),
            ])

    def building_parent(self, building):
        self.campus_parent(building.campus)
        self.parents.append((
            reverse("accommodation:building-detail", args=[building.pk]), building.name,
        ))

    def floor_parent(self, floor):
        self.building_parent(floor.building)
        self.parents.append((
            reverse("accommodation:floor-detail", args=[floor.pk]), f"Floor {floor.floor_number}",
        ))

    def campus_details(self, campus):
        self.campus = campus
        self.parents.append((reverse("university:university-list"), campus.university.name))
        self.action(campus, "update", "Edit campus", Policy.can_update_campus)
        self.active_actions(campus, Policy.can_activate_campus, Policy.can_deactivate_campus)
        self.child_records(
            campus, Building, "campus",
            campus.is_active and Policy.can_create_building(self.actor),
        )
        return [
            ("University", campus.university.name), ("Code", campus.code),
            ("Timezone", campus.timezone), ("Address", campus.address),
            ("City", campus.city), ("Province", campus.province),
            ("Postal code", campus.postal_code), ("Country", campus.get_country_display()),
            ("Description", campus.description),
        ]

    def building_details(self, building):
        self.campus_parent(building.campus)
        self.actions.append((
            reverse("assignments:assignment-list") + "?" + urlencode({"building": building.pk}),
            "Assignments", False,
        ))
        self.actions.append((
            reverse("assignments:allocation-request-list") + "?" + urlencode({"building": building.pk}),
            "Allocations", False,
        ))
        if building.is_active and building.campus.is_active and building.campus.university.is_active:
            self.action(building, "setup", "Set up floors and rooms", Policy.can_create_floor)
        self.action(building, "update", "Edit building", Policy.can_update_building)
        self.active_actions(building, Policy.can_activate_building, Policy.can_deactivate_building)
        self.child_records(
            building, Floor, "building",
            building.is_active and Policy.can_create_floor(self.actor, building),
        )
        return [
            ("Campus", building.campus.name), ("University", building.campus.university.name),
            ("Campus timezone", building.campus.timezone),
            ("Code", building.code), ("Building number", building.building_number),
            ("Student population", building.get_student_population_display()),
            ("Gender policy", building.get_gender_policy_display()),
            ("Allocation strategy", building.get_allocation_strategy_display()),
            ("Default bed configuration", building.default_bed_configuration),
            ("Maximum floors", building.max_floors),
            ("Rooms", Room.objects.filter(floor__building=building).count()),
            ("Physical beds", Bed.objects.for_building(building).exclude(status=Bed.Status.RETIRED).count()),
        ]

    def floor_details(self, floor):
        self.building_parent(floor.building)
        self.action(floor, "update", "Edit floor", Policy.can_update_floor)
        if floor.status != Floor.FloorStatus.ACTIVE:
            self.action(floor, "activate", "Activate", Policy.can_activate_floor, confirmation=True)
        if floor.status != Floor.FloorStatus.INACTIVE:
            self.action(floor, "deactivate", "Deactivate", Policy.can_deactivate_floor, confirmation=True)
        if floor.status != Floor.FloorStatus.MAINTENANCE:
            self.action(floor, "maintenance", "Set maintenance", Policy.can_set_floor_maintenance, confirmation=True)
        self.action(
            floor, "set-restriction", "Edit restriction" if floor.is_restricted else "Set restriction",
            Policy.can_set_floor_restriction,
        )
        if floor.is_restricted:
            self.action(floor, "remove-restriction", "Clear restriction", Policy.can_remove_floor_restriction, confirmation=True)
        self.action(floor, "set-bed-configuration", "Set bed configuration override", Policy.can_change_floor_bed_configuration)
        if floor.bed_configuration_override_id:
            self.action(floor, "remove-bed-configuration", "Clear bed configuration override", Policy.can_change_floor_bed_configuration, confirmation=True)
        self.child_records(
            floor, Room, "floor",
            floor.status == Floor.FloorStatus.ACTIVE and floor.building.is_active
            and Policy.can_create_room(self.actor, floor),
            extra="generate",
        )
        return [
            ("Building", floor.building.name), ("Maximum rooms", floor.max_rooms_per_floor),
            ("Gender configuration", floor.get_gender_configuration_display() or "Inherited"),
            ("Restriction", "Restricted" if floor.is_restricted else "Unrestricted"),
            ("Restriction note", floor.restriction_note),
            ("Bed configuration override", floor.bed_configuration_override),
            ("Effective bed configuration", floor.effective_bed_configuration),
            ("Physical beds", Bed.objects.for_floor(floor).exclude(status=Bed.Status.RETIRED).count()),
        ]

    def room_details(self, room):
        self.floor_parent(room.floor)
        self.actions.append((
            reverse("assignments:assignment-list") + "?" + urlencode({"room": room.pk}),
            "Assignments", False,
        ))
        self.action(room, "set-bed-configuration", "Reconfigure room", Policy.can_update_room)
        if room.bed_configuration_override_id:
            self.action(room, "remove-bed-configuration", "Use inherited configuration", Policy.can_update_room, confirmation=True)
        configuration = room.effective_bed_configuration
        beds = Bed.objects.for_room(room)
        has_position = configuration and configuration.bed_count > beds.filter(
            position__lte=configuration.bed_count,
        ).count()
        self.child_records(
            room, Bed, "room",
            bool(has_position) and room.floor.status == Floor.FloorStatus.ACTIVE
            and room.floor.building.is_active and Policy.can_create_bed(self.actor, room),
        )
        return [
            ("Position", room.position),
            ("Floor condition", room.floor.get_status_display()),
            ("Floor restriction", "Restricted" if room.floor.is_restricted else "Unrestricted"),
            ("Bed configuration override", room.bed_configuration_override),
            ("Effective bed configuration", configuration),
            ("Physical beds", beds.exclude(status=Bed.Status.RETIRED).count()),
            ("Beds in available condition", room.operational_capacity),
        ]

    def bed_details(self, bed):
        self.floor_parent(bed.floor)
        self.actions.append((
            reverse("assignments:assignment-list") + "?" + urlencode({"bed": bed.pk}),
            "Assignments", False,
        ))
        self.parents.append((reverse("accommodation:room-detail", args=[bed.room_id]), bed.room.full_code))
        if bed.status != Bed.Status.RETIRED:
            self.action(bed, "update-position", "Edit position", Policy.can_change_bed_position)
            choices = {
                Bed.Status.AVAILABLE: ("set-maintenance", "set-out-of-service"),
                Bed.Status.MAINTENANCE: ("set-available", "set-out-of-service"),
                Bed.Status.OUT_OF_SERVICE: ("restore",),
            }
            labels = {
                "set-maintenance": "Set maintenance", "set-out-of-service": "Take out of service",
                "set-available": "Set available condition", "restore": "Restore to service",
            }
            for action in choices[bed.status]:
                self.action(bed, action, labels[action], Policy.can_manage_bed_operations, confirmation=True)
        inventory = bed_inventory(Bed.objects.filter(pk=bed.pk)).get()
        return [
            ("Position", bed.position), ("Room", bed.room.full_code),
            ("Reservation", "Reserved" if inventory.reserved else "None"),
            ("Occupancy", "Checked in" if inventory.occupied else "None"),
            ("Booking hold", "Open" if inventory.held else "None"),
        ]

    def configuration_details(self, configuration):
        self.action(configuration, "update", "Edit configuration", Policy.can_update_bed_configuration)
        self.active_actions(
            configuration, Policy.can_activate_bed_configuration,
            Policy.can_deactivate_bed_configuration,
        )
        facts = [
            ("Configured bed limit", configuration.bed_count),
            ("Description", configuration.description),
        ]
        if self.admin:
            facts.extend([
                ("Building defaults", configuration.default_for_buildings.count()),
                ("Floor overrides", configuration.floor_overrides.count()),
                ("Room overrides", configuration.room_overrides.count()),
            ])
        return facts
