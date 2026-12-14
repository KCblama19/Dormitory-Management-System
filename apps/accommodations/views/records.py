from urllib.parse import urlencode

from django import forms
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers

from apps.accommodations.inventory import BED_LEGEND, bed_inventory, bed_state
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.views.base import HierarchyView, directory_records, scoped_records
from apps.core.timezones import compact_utc_offset
from apps.core.policies.accommodation_policy import AccommodationPolicy as Policy


class FloorInventoryFilters(forms.Form):
    q = forms.CharField(label="Search positions", required=False, max_length=120,
                        widget=forms.TextInput(attrs={"class": "form-control"}))
    room = forms.ModelChoiceField(
        queryset=Room.objects.none(), required=False, empty_label="All rooms",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    condition = forms.ChoiceField(
        choices=[("", "All conditions"), *Bed.Status.choices], required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    commitment = forms.ChoiceField(
        choices=[("", "All commitments"), ("occupied", "Occupied"),
                 ("reserved", "Reserved"), ("held", "Held")],
        required=False, widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, data, *, rooms):
        super().__init__(data)
        self.fields["room"].queryset = rooms
        self.fields["room"].label_from_instance = lambda room: room.full_code


def group_facts(facts):
    groups = {"Overview": [], "Configuration": [], "Operations": []}
    configuration = {
        "Maximum rooms", "Maximum floors", "Gender configuration", "Gender policy",
        "Allocation strategy", "Student population", "Configured bed limit",
        "Building defaults", "Floor overrides", "Room overrides",
    }
    operations = {
        "Floor condition", "Floor restriction", "Restriction", "Restriction note",
        "Inventory state", "Reservation", "Occupancy", "Booking hold", "Physical beds",
        "Beds in available condition", "Rooms",
    }
    for label, value in facts:
        if "configuration" in label.lower() or label in configuration:
            group = "Configuration"
        elif label in operations:
            group = "Operations"
        else:
            group = "Overview"
        groups[group].append((label, value))
    return [(label, values) for label, values in groups.items() if values]


class RecordDetailView(HierarchyView):
    def get(self, request, *args, **kwargs):
        obj = self.record()
        self.actions = []
        self.children = None
        self.parents = []
        self.campus = None
        self.admin = Policy.is_global_admin(request.user)
        self.actor = request.user
        self.continuation = None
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
            inventory = bed_inventory(Bed.objects.filter(pk=obj.pk)).get()
            if request.headers.get("X-Record-Drawer") == "bed":
                response = TemplateResponse(request, "accommodation/bed_fragment.html", {
                    "bed": obj,
                    "inventory": inventory,
                    "state": bed_state(inventory)[0],
                    "detail_url": self.url("detail", obj),
                    "can_manage": Policy.can_manage_bed_operations(request.user, obj),
                })
                add_never_cache_headers(response)
                patch_vary_headers(response, ("X-Record-Drawer",))
                return response
            facts = self.bed_details(obj, inventory)
        else:
            facts = self.configuration_details(obj)
            description = (
                "Buildings set the default. Floor overrides take precedence over that "
                "default, and room overrides take precedence over both. Existing rooms "
                "retain their physical beds when a configured limit changes."
            )

        response = TemplateResponse(request, "accommodation/detail.html", {
            "title": str(obj), "description": description, "record": obj,
            "route": self.route, "fact_groups": group_facts(facts), "actions": self.actions,
            "legend": BED_LEGEND,
            "workspace_campus": self.campus,
            "children": self.children, "parents": self.parents,
            "directory_url": self.url("list"), "directory_label": self.plural,
            "continuation": self.continuation,
        })
        if isinstance(obj, Bed):
            patch_vary_headers(response, ("X-Record-Drawer",))
            add_never_cache_headers(response)
        return response

    def action(self, obj, suffix, title, policy, *, confirmation=False):
        if policy(self.actor, obj):
            self.actions.append((self.url(suffix, obj), title, confirmation, suffix in {"update", "update-position"}))

    def active_actions(self, obj, activate, deactivate):
        self.action(
            obj, "deactivate" if obj.is_active else "activate",
            "Deactivate" if obj.is_active else "Activate",
            deactivate if obj.is_active else activate, confirmation=True,
        )

    def child_records(self, obj, model, parent, can_create, *, extra=None):
        route = "bed-configuration" if model is BedConfiguration else model._meta.model_name
        query = urlencode({parent: obj.pk})
        records = scoped_records(model, self.actor).filter(**{parent: obj})
        inventory = self.floor_inventory(obj, records) if isinstance(obj, Floor) else {}
        if inventory:
            records = inventory.pop("rooms")
        else:
            records = directory_records(records, model)
        page = Paginator(records.order_by(*model._meta.ordering, "pk"), 25).get_page(
            self.request.GET.get("page")
        )
        self.children = {
            "label": model._meta.verbose_name_plural.capitalize(),
            "directory": reverse(f"accommodation:{route}-list") + "?" + query,
            "detail_route": f"accommodation:{route}-detail",
            "route": route,
            "page": page,
            "can_view_campuses": self.admin,
            **inventory,
        }
        if inventory:
            for room in page:
                room.physical_bed_count = sum(bed.status != Bed.Status.RETIRED for bed in room.inventory_beds)
                for bed in room.inventory_beds:
                    bed.state_label, bed.state_tone, bed.state_icon = bed_state(bed)
                room.uncommitted_bed_count = sum(
                    bed.state_tone == "success" for bed in room.inventory_beds
                )
        if can_create:
            self.children["create"] = reverse(f"accommodation:{route}-create") + "?" + query
            self.children["create_label"] = f"Add {model._meta.verbose_name}"
            if extra:
                self.children["extra"] = reverse(f"accommodation:{route}-{extra}") + "?" + query

    def floor_inventory(self, floor, rooms):
        filters = FloorInventoryFilters(self.request.GET, rooms=rooms)
        beds = bed_inventory(Bed.objects.for_floor(floor)).order_by("position", "pk")
        view = "table" if self.request.GET.get("view") == "table" else "grid"
        match = "room" if self.request.GET.get("match") == "room" else "bed"
        filters.fields["q"].label = "Search room positions" if match == "room" else "Search bed positions"
        floor_query = {"view": view}
        if filters.is_valid():
            if room := filters.cleaned_data["room"]:
                rooms = rooms.filter(pk=room.pk)
            condition = filters.cleaned_data["condition"]
            commitment = filters.cleaned_data["commitment"]
            search = filters.cleaned_data["q"]
            if search:
                floor_query.update(q=search, match=match)
                if match == "room":
                    rooms = rooms.filter(Q(position__icontains=search) | Q(floor__building__code__icontains=search))
                else:
                    beds = beds.filter(Q(position__icontains=search) | Q(room__floor__building__code__icontains=search))
            if condition:
                beds = beds.filter(status=condition)
                floor_query["condition"] = condition
            if commitment:
                beds = beds.filter(**{commitment: True})
                floor_query["commitment"] = commitment
            if condition or commitment or (search and match == "bed"):
                rooms = rooms.filter(pk__in=beds.order_by().values("room_id"))
        else:
            rooms = rooms.none()
        # Page rooms before prefetching their matching beds in either view.
        rooms = rooms.prefetch_related(Prefetch("beds", queryset=beds, to_attr="inventory_beds"))
        current_query = {**floor_query}
        if room := filters.cleaned_data.get("room"):
            current_query["room"] = room.pk
        if page := self.request.GET.get("page"):
            current_query["page"] = page
        floor_links = [
            (candidate, self.url("detail", candidate) + "?" + urlencode(
                current_query if candidate.pk == floor.pk else floor_query,
            ))
            for candidate in Floor.objects.filter(building=floor.building).order_by("floor_number", "pk")
        ]
        return {
            "rooms": rooms, "view": view, "filters": filters, "floor_links": floor_links, "match": match,
            "filtered": any(self.request.GET.get(name) for name in filters.fields),
            "bed_directory": reverse("accommodation:bed-list", query={
                "floor": floor.pk,
                **({"room": filters.cleaned_data["room"].pk} if filters.cleaned_data.get("room") else {}),
                **({"status": floor_query["condition"]} if "condition" in floor_query else {}),
                **({"commitment": floor_query["commitment"]} if "commitment" in floor_query else {}),
                **({"q": floor_query["q"]} if "q" in floor_query and match == "bed" else {}),
            }),
            "choose_floor": reverse("accommodation:floor-list", query={"building": floor.building_id}),
        }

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
            ("Timezone", compact_utc_offset(campus.timezone)), ("Address", campus.address),
            ("City", campus.city), ("Province", campus.province),
            ("Postal code", campus.postal_code), ("Country", campus.get_country_display()),
            ("Description", campus.description),
        ]

    def building_details(self, building):
        self.campus_parent(building.campus)
        if building.campus.is_active and building.campus.university.is_active and Policy.can_create_building(self.actor):
            self.continuation = reverse("accommodation:building-create", query={"campus": building.campus_id})
        self.actions.append((
            reverse("assignments:assignment-list") + "?" + urlencode({"building": building.pk}),
            "Assignments", False, False,
        ))
        self.actions.append((
            reverse("assignments:allocation-request-list") + "?" + urlencode({"building": building.pk}),
            "Allocations", False, False,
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
            ("Campus timezone", compact_utc_offset(building.campus.timezone)),
            ("Code", building.code), ("Building number", building.building_number),
            ("Student population", building.get_student_population_display()),
            ("Gender policy", building.get_gender_policy_display()),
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
            ("Configuration source", "Floor override" if floor.bed_configuration_override_id else "Building default"),
            ("Physical beds", Bed.objects.for_floor(floor).exclude(status=Bed.Status.RETIRED).count()),
        ]

    def room_details(self, room):
        self.floor_parent(room.floor)
        self.actions.append((
            reverse("accommodation:floor-detail", args=[room.floor_id], query={"view": "grid", "room": room.pk}),
            "Inventory map", False, False,
        ))
        self.actions.append((
            reverse("assignments:assignment-list") + "?" + urlencode({"room": room.pk}),
            "Assignments", False, False,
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
            ("Configuration source", "Room override" if room.bed_configuration_override_id else
             "Floor override" if room.floor.bed_configuration_override_id else "Building default"),
            ("Physical beds", beds.exclude(status=Bed.Status.RETIRED).count()),
            ("Beds in available condition", room.operational_capacity),
        ]

    def bed_details(self, bed, inventory):
        self.floor_parent(bed.floor)
        self.actions.append((
            reverse("assignments:assignment-list") + "?" + urlencode({"bed": bed.pk}),
            "Assignments", False, False,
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
        return [
            ("Position", bed.position), ("Room", bed.room.full_code),
            ("Inventory state", bed_state(inventory)[0]),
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
