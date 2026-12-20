from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import formats, timezone
from django.utils.cache import add_never_cache_headers, patch_vary_headers

from apps.accommodations.inventory import BED_LEGEND, UNCOMMITTED, bed_inventory, bed_state
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.views.base import EDIT_ACTIONS, HierarchyView, directory_records, scoped_records
from apps.assignments.models import AllocationRequest, Assignment
from apps.assignments.selectors import assignments_visible_to
from apps.core.policies.allocation_policy import AllocationPolicy
from apps.core.policies.assignment_policy import AssignmentPolicy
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
        self.detail = None
        self.section = request.GET.get("section")
        self.primary = None
        self.secondary = None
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
            self.detail = {
                "title": str(obj), "icon": "bi-grid-1x2", "status": bed_state(inventory)[:2],
                "context": (obj.room.full_code, obj.building.name, obj.building.campus.name),
                "glance": facts,
            }
        else:
            facts = self.configuration_details(obj)
            description = (
                "Buildings set the default. Floor overrides take precedence over that "
                "default, and room overrides take precedence over both. Existing rooms "
                "retain their physical beds when a configured limit changes."
            )

        if self.detail:
            self.detail["more_actions"] = self.continuation or any(
                url not in {self.primary, self.secondary} for url, *_ in self.actions
            )
        response = TemplateResponse(request, "accommodation/detail.html", {
            "title": self.detail["title"] if self.detail else str(obj),
            "description": description, "record": obj, "detail": self.detail,
            "primary": self.primary, "secondary": self.secondary,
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

    def action(self, obj, suffix, title, policy, *, confirmation=False, primary=False):
        if policy(self.actor, obj):
            url = self.url(suffix, obj)
            self.actions.append((url, title, confirmation, suffix in {"update", "update-position"}))
            if primary:
                self.primary = url

    def active_actions(self, obj, activate, deactivate):
        self.action(
            obj, "deactivate" if obj.is_active else "activate",
            "Deactivate" if obj.is_active else "Activate",
            deactivate if obj.is_active else activate, confirmation=True,
        )

    def workspace(self, obj, *, title, icon, context, metrics, configuration, summary, glance,
                  child_model, parent, count, can_create, extra=None):
        child = child_model._meta.model_name
        label = str(child_model._meta.verbose_name_plural).capitalize()
        detail_url = self.url("detail", obj)
        child_icon = {"building": "bi-building", "floor": "bi-layers", "room": "bi-door-closed", "bed": "bi-inboxes"}[child]
        sections = {"inventory": (label, count, child_icon, detail_url)}
        if child in {"building", "floor", "bed"}:
            building = obj if isinstance(obj, Building) else getattr(obj, "building", None)
            if AssignmentPolicy.is_global_admin(self.actor) or (
                building is not None and AssignmentPolicy.works_in_building(self.actor, building)
            ):
                sections["assignments"] = ("Assignments", None, "bi-people", None)
                if isinstance(obj, Room):
                    sections["history"] = ("History", None, "bi-clock-history", None)
            if child in {"building", "floor"} and AllocationPolicy.can_view_allocation_requests(
                self.actor, building,
            ):
                sections["allocations"] = ("Allocations", None, "bi-grid", None)
        if isinstance(obj, Floor):
            sections["positions"] = ("Bed positions", Bed.objects.for_floor(obj).count(), "bi-grid", None)
        sections["settings"] = ("Settings", None, "bi-gear", None)
        selected = self.section if self.section in sections else "inventory"
        if selected == "inventory":
            inventory_query = {
                key: self.request.GET[key] for key in ("view", "room", "q", "match", "condition", "commitment", "page")
                if key in self.request.GET
            }
            sections["inventory"] = (label, count, child_icon, self.url("detail", obj) + (
                "?" + urlencode(inventory_query) if inventory_query else ""
            ))
            self.child_records(obj, child_model, parent, can_create, extra=extra)
        elif selected == "positions":
            self.child_records(obj, Bed, "room__floor", False, directory_parent="floor", show_room=True)
        elif selected != "settings":
            self.related_records(obj, selected)

        if zone := self.campus_zone():
            glance = [
                *glance,
                ("Created", formats.date_format(timezone.localtime(obj.created_at, zone).date())),
                ("Last updated", formats.date_format(timezone.localtime(obj.updated_at, zone).date())),
            ]
        self.detail = {
            "title": title, "icon": icon, "context": context, "metrics": metrics,
            "configuration": configuration, "summary": summary, "glance": glance,
            "section": selected, "section_label": sections[selected][0],
            "sections": [
                (key, label, total, symbol, url or detail_url + "?" + urlencode({"section": key}))
                for key, (label, total, symbol, url) in sections.items()
            ],
        }
        return glance + configuration

    def related_records(self, obj, section):
        model = obj._meta.model_name
        if section == "allocations":
            field = "building" if model == "building" else "building__campus"
            records = AllocationRequest.objects.filter(**{field: obj}).select_related("building")
            detail_route = "assignments:allocation-request-detail"
            ordering = "-created_at"
            directory = (
                reverse("assignments:allocation-request-list", query={"building": obj.pk, "scope": "all"})
                if model == "building" else None
            )
        else:
            field = {"campus": "bed__room__floor__building__campus", "building": "bed__room__floor__building",
                     "room": "bed__room"}[model]
            records = assignments_visible_to(self.actor).filter(**{field: obj})
            current = (Assignment.Status.RESERVED, Assignment.Status.CHECKED_IN)
            if section == "history":
                records = records.exclude(status__in=current)
            else:
                records = records.filter(status__in=current)
            detail_route = "assignments:assignment-detail"
            ordering = "-reserved_at"
            directory = reverse("assignments:assignment-list", query={model: obj.pk}) if section == "assignments" else None
        self.children = {
            "related": True, "directory": directory, "detail_route": detail_route,
            "page": self.paginate(records.order_by(ordering, "-pk")),
        }

    def paginate(self, records):
        return Paginator(records, 25).get_page(self.request.GET.get("page"))

    def child_records(self, obj, model, parent, can_create, *, extra=None, directory_parent=None, show_room=False):
        route = model._meta.model_name
        query = urlencode({directory_parent or parent: obj.pk})
        records = scoped_records(model, self.actor).filter(**{parent: obj})
        inventory = self.floor_inventory(obj, records) if model is Room else {}
        if inventory:
            records = inventory.pop("rooms")
        elif model is Floor:
            records = records.annotate(
                room_count=Count("rooms", distinct=True),
                physical_bed_count=Count("rooms__beds", distinct=True, filter=~Q(rooms__beds__status=Bed.Status.RETIRED)),
            )
        else:
            records = directory_records(records, model)
        page = self.paginate(records.order_by(*model._meta.ordering, "pk"))
        self.children = {
            "label": str(model._meta.verbose_name_plural).capitalize(),
            "directory": reverse(f"accommodation:{route}-list") + "?" + query,
            "detail_route": f"accommodation:{route}-detail",
            "route": route, "page": page, "can_view_campuses": self.admin, "show_room": show_room,
            **inventory,
        }
        if inventory:
            for room in page:
                all_beds = getattr(room, "all_inventory_beds", room.inventory_beds)
                room.physical_bed_count = sum(bed.status != Bed.Status.RETIRED for bed in all_beds)
                room.uncommitted_bed_count = sum(bed_state(bed) == UNCOMMITTED for bed in all_beds)
                for bed in room.inventory_beds:
                    bed.state_label, bed.state_tone, bed.state_icon = bed_state(bed)
        elif model in EDIT_ACTIONS:
            suffix, policy = EDIT_ACTIONS[model]
            for record in page:
                if model is Bed:
                    record.state_label, record.state_tone, record.state_icon = bed_state(record)
                    if record.status == Bed.Status.RETIRED:
                        continue
                if policy(self.actor, record):
                    record.edit_url = reverse(f"accommodation:{route}-{suffix}", args=[record.pk])
        if can_create:
            self.children["create"] = reverse(f"accommodation:{route}-create") + "?" + query
            self.children["create_label"] = f"Add {str(model._meta.verbose_name).lower()}"
            if extra:
                self.children["extra"] = reverse(f"accommodation:{route}-{extra}") + "?" + query

    def floor_inventory(self, floor, rooms):
        filters = FloorInventoryFilters(self.request.GET, rooms=rooms)
        beds = bed_inventory(Bed.objects.for_floor(floor)).order_by("position", "pk")
        all_beds = beds
        view = "table" if self.request.GET.get("view") == "table" else "grid"
        match = "room" if self.request.GET.get("match") == "room" else "bed"
        filters.fields["q"].label = "Search room positions" if match == "room" else "Search bed positions"
        floor_query = {"view": view}
        if "match" in self.request.GET:
            floor_query["match"] = match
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
        if beds is not all_beds:
            rooms = rooms.prefetch_related(Prefetch("beds", queryset=all_beds, to_attr="all_inventory_beds"))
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

    def campus_zone(self):
        try:
            return ZoneInfo(self.campus.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            return None

    def campus_details(self, campus):
        self.campus = campus
        self.parents.append((reverse("university:university-list"), campus.university.name))
        self.action(campus, "update", "Edit campus", Policy.can_update_campus, primary=True)
        self.active_actions(campus, Policy.can_activate_campus, Policy.can_deactivate_campus)
        buildings = campus.buildings.count()
        floors = Floor.objects.filter(building__campus=campus).count()
        rooms = Room.objects.filter(floor__building__campus=campus).count()
        physical = Bed.objects.filter(room__floor__building__campus=campus).exclude(status=Bed.Status.RETIRED).count()
        location = ", ".join(filter(None, (campus.city, campus.province, campus.get_country_display())))
        offset = compact_utc_offset(zone) if (zone := self.campus_zone()) else "Timezone unavailable"
        days = campus.default_check_in_grace_period_days
        return self.workspace(
            campus, title=campus.name, icon="bi-bank", context=(campus.university.name, location, campus.code),
            metrics=(("Buildings", buildings, "bi-buildings"), ("Floors", floors, "bi-layers"),
                     ("Rooms", rooms, "bi-door-closed"), ("Physical beds", physical, "bi-grid-1x2")),
            summary=(offset, f"Check-in grace period: {days} days"),
            configuration=[("Timezone", offset), ("Default check-in grace period (days)", days)],
            glance=[("University", campus.university.name), ("Campus code", campus.code), ("Location", location),
                    ("Timezone", offset), ("Address", campus.address), ("Postal code", campus.postal_code),
                    ("Description", campus.description)],
            child_model=Building, parent="campus", count=buildings,
            can_create=campus.is_active and Policy.can_create_building(self.actor),
        )

    def building_details(self, building):
        campus = building.campus
        self.campus_parent(campus)
        if campus.is_active and campus.university.is_active and Policy.can_create_building(self.actor):
            self.continuation = reverse("accommodation:building-create", query={"campus": campus.pk})
        if building.is_active and campus.is_active and campus.university.is_active:
            self.action(building, "setup", "Set up floors and rooms", Policy.can_create_floor, primary=True)
        self.action(building, "update", "Edit building", Policy.can_update_building, primary=self.primary is None)
        self.active_actions(building, Policy.can_activate_building, Policy.can_deactivate_building)
        floors = building.floors.count()
        rooms = Room.objects.filter(floor__building=building).count()
        physical = Bed.objects.for_building(building).exclude(status=Bed.Status.RETIRED).count()
        population = building.get_student_population_display()
        gender = building.get_gender_policy_display()
        return self.workspace(
            building, title=building.name, icon="bi-building",
            context=(campus.name, campus.university.name, building.code, f"No. {building.building_number}"),
            metrics=(("Floors", floors, "bi-layers"), ("Rooms", rooms, "bi-door-closed"),
                     ("Physical beds", physical, "bi-grid-1x2"),
                     ("Default bed configuration", building.default_bed_configuration, "bi-sliders"),
                     ("Configured allocation method", building.get_allocation_strategy_display(), "bi-diagram-3")),
            summary=(population, gender, f"Maximum floors: {building.max_floors}"),
            configuration=[("Student population", population), ("Gender policy", gender),
                           ("Maximum floors", building.max_floors),
                           ("Default bed configuration", building.default_bed_configuration),
                           ("Configured allocation method", building.get_allocation_strategy_display())],
            glance=[("Campus", campus.name), ("University", campus.university.name), ("Building code", building.code),
                    ("Building number", building.building_number), ("Student population", population),
                    ("Gender policy", gender), ("Campus timezone", compact_utc_offset(zone) if (zone := self.campus_zone()) else "Timezone unavailable")],
            child_model=Floor, parent="building", count=floors,
            can_create=building.is_active and Policy.can_create_floor(self.actor, building),
        )

    def floor_details(self, floor):
        building = floor.building
        self.building_parent(building)
        self.action(floor, "update", "Edit floor", Policy.can_update_floor, primary=True)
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
        rooms = floor.rooms.count()
        beds = Bed.objects.for_floor(floor)
        physical = beds.exclude(status=Bed.Status.RETIRED).count()
        configuration = floor.effective_bed_configuration
        source = "Floor override" if floor.bed_configuration_override_id else "Building default"
        gender = self.floor_gender(floor)
        restriction = "Restricted" if floor.is_restricted else "Unrestricted"
        return self.workspace(
            floor, title=f"{building.name} · Floor {floor.floor_number}", icon="bi-layers",
            context=(building.campus.name, building.campus.university.name, building.code),
            metrics=(("Rooms", rooms, "bi-door-closed"), ("Physical beds", physical, "bi-grid-1x2"),
                     ("Effective bed configuration", configuration, "bi-sliders"), ("Restriction", restriction, "bi-shield")),
            summary=(f"Maximum rooms: {floor.max_rooms_per_floor}", gender, source),
            configuration=[("Maximum rooms", floor.max_rooms_per_floor), ("Effective gender policy", gender),
                           ("Bed configuration override", floor.bed_configuration_override),
                           ("Restriction", restriction), ("Restriction note", floor.restriction_note)],
            glance=[("Building", building.name), ("Campus", building.campus.name), ("Floor number", floor.floor_number),
                    ("Rooms", rooms), ("Physical beds", physical), ("Effective bed configuration", configuration),
                    ("Configuration source", source), ("Restriction", restriction)],
            child_model=Room, parent="floor", count=rooms,
            can_create=floor.status == Floor.FloorStatus.ACTIVE and building.is_active
            and Policy.can_create_room(self.actor, floor), extra="generate",
        )

    @staticmethod
    def floor_gender(floor):
        building = floor.building
        if building.gender_policy == Building.GenderPolicy.MIXED and floor.gender_configuration:
            return f"{floor.get_gender_configuration_display()} · Floor override"
        return f"{building.get_gender_policy_display()} · Building policy"

    def room_details(self, room):
        floor = room.floor
        building = floor.building
        self.floor_parent(floor)
        self.secondary = reverse("accommodation:floor-detail", args=[floor.pk], query={"view": "grid", "room": room.pk})
        self.actions.append((self.secondary, "Inventory map", False, False))
        self.action(room, "set-bed-configuration", "Reconfigure room", Policy.can_update_room, primary=True)
        if room.bed_configuration_override_id:
            self.action(room, "remove-bed-configuration", "Use inherited configuration", Policy.can_update_room, confirmation=True)
        configuration = room.effective_bed_configuration
        beds = bed_inventory(Bed.objects.for_room(room))
        physical_beds = ~Q(status=Bed.Status.RETIRED)
        totals = beds.aggregate(
            positions=Count("pk"), physical=Count("pk", filter=physical_beds),
            occupied_count=Count("pk", filter=physical_beds & Q(occupied=True)),
            uncommitted=Count("pk", filter=Q(operational=True, occupied=False, reserved=False, held=False)),
        )
        has_position = configuration and configuration.bed_count > beds.filter(position__lte=configuration.bed_count).count()
        rate = f'{totals["occupied_count"] / totals["physical"]:.0%}' if totals["physical"] else "—"
        source = ("Room override" if room.bed_configuration_override_id else
                  "Floor override" if floor.bed_configuration_override_id else "Building default")
        gender = self.floor_gender(floor)
        restriction = "Restricted" if floor.is_restricted else "Unrestricted"
        return self.workspace(
            room, title=f"Room {room.full_code}", icon="bi-door-closed",
            context=(building.name, f"Floor {floor.floor_number}", building.campus.name, building.campus.university.name),
            metrics=(("Physical beds", totals["physical"], "bi-grid-1x2"), ("Occupied beds", totals["occupied_count"], "bi-people"),
                     ("Uncommitted beds", totals["uncommitted"], "bi-person"), ("Occupancy rate", rate, "bi-pie-chart")),
            summary=(configuration, source, restriction),
            configuration=[("Effective bed configuration", configuration), ("Configuration source", source),
                           ("Effective gender policy", gender), ("Inherited floor restriction", restriction),
                           ("Restriction note", floor.restriction_note)],
            glance=[("Building", building.name), ("Floor number", floor.floor_number), ("Room", room.full_code),
                    ("Effective bed configuration", configuration), ("Gender policy", gender),
                    ("Inherited floor condition", floor.get_status_display()), ("Inherited floor restriction", restriction)],
            child_model=Bed, parent="room", count=totals["positions"],
            can_create=bool(has_position) and floor.status == Floor.FloorStatus.ACTIVE
            and building.is_active and Policy.can_create_bed(self.actor, room),
        )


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
