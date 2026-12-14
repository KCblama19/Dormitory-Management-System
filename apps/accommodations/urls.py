from django.urls import path

from apps.accommodations.forms.bed_configuration_forms import BedConfigurationForm
from apps.accommodations.forms.bed_forms import CreateBedForm
from apps.accommodations.forms.building_forms import BuildingForm
from apps.accommodations.forms.campus_forms import CampusForm
from apps.accommodations.forms.floor_forms import (
    CreateFloorForm, FloorBedConfigurationForm, FloorForm, FloorRestrictionForm,
)
from apps.accommodations.forms.room_forms import CreateRoomForm
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.services.bed_config_service import BedConfigurationService
from apps.accommodations.services.bed_service import BedService
from apps.accommodations.services.building_service import BuildingService
from apps.accommodations.services.campus_service import CampusService
from apps.accommodations.services.floor_service import FloorService
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.views.base import DirectoryView, RecordFormView
from apps.accommodations.views.building_setup import BuildingCreateView, BuildingSetupView
from apps.accommodations.views.geography import campus_locations
from apps.accommodations.views.operations import (
    BedPositionView, CreateBedView, CreateChildView, CreateRoomView,
    FloorConfigurationView, FloorRestrictionView, GenerateRoomsView,
    ReconfigureRoomView, StatusView,
)
from apps.accommodations.views.records import RecordDetailView
from apps.core.policies.accommodation_policy import AccommodationPolicy as Policy
from apps.university.models import University


app_name = "accommodation"

campus_views = dict(model=Campus, route="campus", label="campus", plural="Campuses")
building_views = dict(model=Building, route="building", label="building", plural="Buildings")
floor_views = dict(model=Floor, route="floor", label="floor", plural="Floors")
room_views = dict(model=Room, route="room", label="room", plural="Rooms")
bed_views = dict(model=Bed, route="bed", label="bed", plural="Beds")
bed_configuration_views = dict(model=BedConfiguration, route="bed-configuration", label="bed configuration", plural="Bed configurations")


urlpatterns = [
    path("campuses/locations/", campus_locations, name="campus-locations"),
    path(
        "campuses/",
        DirectoryView.as_view(
            **campus_views,
            parent_field="university",
            parent_model=University,
            search_fields=("name", "code", "city",),
            create_policy=Policy.can_create_campus,
        ),
        name="campus-list",
    ),
    path(
        "campuses/<int:pk>/",
        RecordDetailView.as_view(**campus_views),
        name="campus-detail",
    ),
    path(
        "campuses/create/",
        RecordFormView.as_view(
            **campus_views,
            title="Add campus",
            create_detail=True,
            dialog_enabled=True,
            form_class=CampusForm,
            service=CampusService.create_campus,
            submit_label="Add campus",
            parent_field="university",
            policy=Policy.can_create_campus,
        ),
        name="campus-create",
    ),
    path(
        "campuses/<int:pk>/update/",
        RecordFormView.as_view(
            **campus_views,
            title="Edit campus",
            dialog_enabled=True,
            form_class=CampusForm,
            service=CampusService.update_campus,
            policy=Policy.can_update_campus,
            record_arg="campus",
        ),
        name="campus-update",
    ),
    path(
        "campuses/<int:pk>/activate/",
        StatusView.as_view(
            **campus_views,
            title="Activate campus",
            policy=Policy.can_activate_campus,
            service=CampusService.activate_campus,
            record_arg="campus",
        ),
        name="campus-activate",
    ),
    path(
        "campuses/<int:pk>/deactivate/",
        StatusView.as_view(
            **campus_views,
            title="Deactivate campus",
            policy=Policy.can_deactivate_campus,
            service=CampusService.deactivate_campus,
            record_arg="campus",
        ),
        name="campus-deactivate",
    ),

    path(
        "buildings/",
        DirectoryView.as_view(
            **building_views,
            parent_field="campus",
            parent_model=Campus,
            search_fields=("name", "code", "building_number",),
            create_policy=Policy.can_create_building,
        ),
        name="building-list",
    ),
    path(
        "buildings/<int:pk>/",
        RecordDetailView.as_view(**building_views),
        name="building-detail",
    ),
    path(
        "buildings/create/",
        BuildingCreateView.as_view(
            **building_views,
            title="Add building",
            dialog_enabled=True,
            form_class=BuildingForm,
            service=BuildingService.create_building,
            submit_label="Add building",
            parent_field="campus",
            policy=Policy.can_create_building,
        ),
        name="building-create",
    ),
    path("buildings/<int:pk>/setup/", BuildingSetupView.as_view(), name="building-setup"),
    path(
        "buildings/<int:pk>/update/",
        RecordFormView.as_view(
            **building_views,
            title="Edit building",
            dialog_enabled=True,
            form_class=BuildingForm,
            service=BuildingService.update_building,
            policy=Policy.can_update_building,
            record_arg="building",
        ),
        name="building-update",
    ),
    path(
        "buildings/<int:pk>/activate/",
        StatusView.as_view(
            **building_views,
            title="Activate building",
            policy=Policy.can_activate_building,
            service=BuildingService.activate_building,
            record_arg="building",
        ),
        name="building-activate",
    ),
    path(
        "buildings/<int:pk>/deactivate/",
        StatusView.as_view(
            **building_views,
            title="Deactivate building",
            policy=Policy.can_deactivate_building,
            service=BuildingService.deactivate_building,
            record_arg="building",
        ),
        name="building-deactivate",
    ),

    path(
        "floors/",
        DirectoryView.as_view(
            **floor_views,
            parent_field="building",
            parent_model=Building,
            search_fields=("floor_number",),
        ),
        name="floor-list",
    ),
    path(
        "floors/<int:pk>/",
        RecordDetailView.as_view(**floor_views),
        name="floor-detail",
    ),
    path(
        "floors/create/",
        CreateChildView.as_view(
            **floor_views,
            title="Add floor",
            dialog_enabled=True,
            form_class=CreateFloorForm,
            service=FloorService.create_floor,
            submit_label="Add floor",
            parent_field="building",
        ),
        name="floor-create",
    ),
    path(
        "floors/<int:pk>/update/",
        RecordFormView.as_view(
            **floor_views,
            title="Edit floor",
            dialog_enabled=True,
            form_class=FloorForm,
            service=FloorService.update_floor,
            policy=Policy.can_update_floor,
            record_arg="floor",
        ),
        name="floor-update",
    ),
    path(
        "floors/<int:pk>/activate/",
        StatusView.as_view(
            **floor_views,
            title="Activate floor",
            policy=Policy.can_activate_floor,
            service=FloorService.activate_floor,
            record_arg="floor",
        ),
        name="floor-activate",
    ),
    path(
        "floors/<int:pk>/deactivate/",
        StatusView.as_view(
            **floor_views,
            title="Deactivate floor",
            policy=Policy.can_deactivate_floor,
            service=FloorService.deactivate_floor,
            record_arg="floor",
        ),
        name="floor-deactivate",
    ),
    path(
        "floors/<int:pk>/maintenance/",
        StatusView.as_view(
            **floor_views,
            title="Set floor maintenance",
            policy=Policy.can_set_floor_maintenance,
            service=FloorService.set_maintenance,
            record_arg="floor",
        ),
        name="floor-maintenance",
    ),
    path(
        "floors/<int:pk>/restrict/",
        FloorRestrictionView.as_view(
            **floor_views,
            title="Set floor restriction",
            policy=Policy.can_set_floor_restriction,
            service=FloorService.set_restriction,
            record_arg="floor",
            form_class=FloorRestrictionForm,
        ),
        name="floor-set-restriction",
    ),
    path(
        "floors/<int:pk>/remove-restriction/",
        StatusView.as_view(
            **floor_views,
            title="Clear floor restriction",
            policy=Policy.can_remove_floor_restriction,
            service=FloorService.remove_restriction,
            record_arg="floor",
        ),
        name="floor-remove-restriction",
    ),
    path(
        "floors/<int:pk>/bed-configuration/",
        FloorConfigurationView.as_view(
            **floor_views,
            title="Set floor configuration override",
            policy=Policy.can_change_floor_bed_configuration,
            service=FloorService.set_bed_configuration_override,
            record_arg="floor",
            form_class=FloorBedConfigurationForm,
        ),
        name="floor-set-bed-configuration",
    ),
    path(
        "floors/<int:pk>/remove-bed-configuration/",
        StatusView.as_view(
            **floor_views,
            title="Clear floor configuration override",
            policy=Policy.can_change_floor_bed_configuration,
            service=FloorService.remove_bed_configuration_override,
            record_arg="floor",
        ),
        name="floor-remove-bed-configuration",
    ),

    path(
        "rooms/",
        DirectoryView.as_view(
            **room_views,
            parent_field="floor",
            parent_model=Floor,
            search_fields=("position", "floor__building__code"),
        ),
        name="room-list",
    ),
    path(
        "rooms/<int:pk>/",
        RecordDetailView.as_view(**room_views),
        name="room-detail",
    ),
    path(
        "rooms/create/",
        CreateRoomView.as_view(
            **room_views,
            title="Add room",
            dialog_enabled=True,
            form_class=CreateRoomForm,
            service=RoomService.create_room,
            submit_label="Add room",
            parent_field="floor",
        ),
        name="room-create",
    ),
    path(
        "rooms/generate/",
        GenerateRoomsView.as_view(
            **room_views,
            title="Generate rooms",
            submit_label="Confirm room generation",
        ),
        name="room-generate",
    ),
    path(
        "rooms/<int:pk>/bed-configuration/",
        ReconfigureRoomView.as_view(
            **room_views,
            title="Reconfigure room",
            policy=Policy.can_update_room,
        ),
        name="room-set-bed-configuration",
    ),
    path(
        "rooms/<int:pk>/update/",
        ReconfigureRoomView.as_view(
            **room_views,
            title="Reconfigure room",
            policy=Policy.can_update_room,
        ),
        name="room-update",
    ),
    path(
        "rooms/<int:pk>/remove-bed-configuration/",
        StatusView.as_view(
            **room_views,
            title="Use inherited configuration",
            policy=Policy.can_update_room,
            service=RoomService.remove_bed_configuration_override,
            record_arg="room",
            description="This changes the configured limit. Existing physical beds are retained.",
        ),
        name="room-remove-bed-configuration",
    ),

    path(
        "beds/",
        DirectoryView.as_view(
            **bed_views,
            parent_field="room",
            parent_model=Room,
            search_fields=("position", "room__floor__building__code"),
        ),
        name="bed-list",
    ),
    path(
        "beds/<int:pk>/",
        RecordDetailView.as_view(**bed_views),
        name="bed-detail",
    ),
    path(
        "beds/create/",
        CreateBedView.as_view(
            **bed_views,
            title="Add bed",
            dialog_enabled=True,
            form_class=CreateBedForm,
            service=BedService.create_bed,
            submit_label="Add bed",
            parent_field="room",
            parent_building_path="floor__building",
        ),
        name="bed-create",
    ),
    path(
        "beds/<int:pk>/update-position/",
        BedPositionView.as_view(
            **bed_views,
            title="Edit bed position",
            dialog_enabled=True,
            policy=Policy.can_change_bed_position,
            service=BedService.update_bed_position,
            record_arg="bed",
        ),
        name="bed-update-position",
    ),
    path(
        "beds/<int:pk>/available/",
        StatusView.as_view(
            **bed_views,
            title="Set available condition",
            policy=Policy.can_manage_bed_operations,
            service=BedService.set_available,
            record_arg="bed",
        ),
        name="bed-set-available",
    ),
    path(
        "beds/<int:pk>/maintenance/",
        StatusView.as_view(
            **bed_views,
            title="Set bed maintenance",
            policy=Policy.can_manage_bed_operations,
            service=BedService.set_maintenance,
            record_arg="bed",
        ),
        name="bed-set-maintenance",
    ),
    path(
        "beds/<int:pk>/out-of-service/",
        StatusView.as_view(
            **bed_views,
            title="Take bed out of service",
            policy=Policy.can_manage_bed_operations,
            service=BedService.set_out_of_service,
            record_arg="bed",
        ),
        name="bed-set-out-of-service",
    ),
    path(
        "beds/<int:pk>/restore/",
        StatusView.as_view(
            **bed_views,
            title="Restore bed to service",
            policy=Policy.can_manage_bed_operations,
            service=BedService.restore_bed,
            record_arg="bed",
        ),
        name="bed-restore",
    ),

    path(
        "bed-configurations/",
        DirectoryView.as_view(
            **bed_configuration_views,
            search_fields=("name",),
            create_policy=Policy.can_create_bed_configuration,
        ),
        name="bed-configuration-list",
    ),
    path(
        "bed-configurations/<int:pk>/",
        RecordDetailView.as_view(**bed_configuration_views),
        name="bed-configuration-detail",
    ),
    path(
        "bed-configurations/create/",
        RecordFormView.as_view(
            **bed_configuration_views,
            title="Add bed configuration",
            dialog_enabled=True,
            form_class=BedConfigurationForm,
            service=BedConfigurationService.create_configuration,
            submit_label="Add bed configuration",
            policy=Policy.can_create_bed_configuration,
        ),
        name="bed-configuration-create",
    ),
    path(
        "bed-configurations/<int:pk>/update/",
        RecordFormView.as_view(
            **bed_configuration_views,
            title="Edit bed configuration",
            dialog_enabled=True,
            form_class=BedConfigurationForm,
            service=BedConfigurationService.update_configuration,
            policy=Policy.can_update_bed_configuration,
            record_arg="configuration",
        ),
        name="bed-configuration-update",
    ),
    path(
        "bed-configurations/<int:pk>/activate/",
        StatusView.as_view(
            **bed_configuration_views,
            title="Activate bed configuration",
            policy=Policy.can_activate_bed_configuration,
            service=BedConfigurationService.activate_configuration,
            record_arg="configuration",
        ),
        name="bed-configuration-activate",
    ),
    path(
        "bed-configurations/<int:pk>/deactivate/",
        StatusView.as_view(
            **bed_configuration_views,
            title="Deactivate bed configuration",
            policy=Policy.can_deactivate_bed_configuration,
            service=BedConfigurationService.deactivate_configuration,
            record_arg="configuration",
        ),
        name="bed-configuration-deactivate",
    ),
]
