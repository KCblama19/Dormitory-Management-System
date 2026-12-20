from django import forms
from django.contrib import messages
from django.core import signing
from django.db.models import Count
from django.shortcuts import redirect

from apps.accommodations.forms.bed_forms import UpdateBedPositionForm
from apps.accommodations.forms.migration_forms import ReconfigureRoomForm
from apps.accommodations.forms.room_forms import CreateRoomForm
from apps.accommodations.models import Bed, Floor
from apps.accommodations.services.acommodation_migration_service import (
    AccommodationMigrationService as MigrationService,
)
from apps.accommodations.services.room_service import RoomService
from apps.accommodations.views.base import RecordFormView, building_scope
from apps.assignments.services.commitment_queries import beds_with_housing_commitments
from apps.core.exceptions import ValidationError


class CreateChildView(RecordFormView):
    parent_building_path = None

    def parent_choices(self, queryset):
        if self.parent_building_path is None:
            return queryset.filter(pk__in=building_scope(self.request.user))
        return queryset.filter(**{
            f"{self.parent_building_path}__in": building_scope(self.request.user),
        })


class CreateRoomView(CreateChildView):
    parent_field = "floor"
    parent_building_path = "building"
    form_class = CreateRoomForm

    def parent_choices(self, queryset):
        return super().parent_choices(queryset).filter(
            status=Floor.FloorStatus.ACTIVE, building__is_active=True,
        ).select_related("building")


class GenerateRoomsForm(CreateRoomForm):
    count = forms.IntegerField(
        min_value=1, max_value=RoomService.MAX_ROOMS_PER_REQUEST,
        help_text="All rooms and their beds are created together within the floor limit.",
    )


class GenerateRoomsView(CreateRoomView):
    form_class = GenerateRoomsForm
    description = "Create new rooms and their beds together."
    submit_label = "Confirm room generation"
    dialog_enabled = True
    dialog_fields = "accommodation/generation_dialog_fields.html"

    def get_form(self, data=None):
        form = super().get_form(data)
        if self.dialog_origin() and getattr(self, "parent", None):
            floor = form.fields["floor"]
            floor.queryset = floor.queryset.filter(pk=self.parent.pk)
        return form

    def render_form(self, form, **extra):
        floors = form.fields["floor"].queryset.select_related(
            "bed_configuration_override", "building__default_bed_configuration",
        ).annotate(room_count=Count("rooms"))
        floor_plans = {}
        for floor in floors:
            configuration = floor.effective_bed_configuration
            floor_plans[floor.pk] = {
                "remaining": (None if floor.max_rooms_per_floor is None
                              else max(0, floor.max_rooms_per_floor - floor.room_count)),
                "configuration": str(configuration),
                "beds": configuration.bed_count,
                "source": "Floor override" if floor.bed_configuration_override_id else "Building default",
            }
        return super().render_form(
            form, generation=True, floor_plans=floor_plans,
            bed_capacities=dict(form.fields["bed_configuration_override"].queryset.values_list("pk", "bed_count")),
            generation_limit=RoomService.MAX_ROOMS_PER_REQUEST,
            generation_bed_limit=RoomService.MAX_BEDS_PER_REQUEST, **extra,
        )

    def save(self, form):
        rooms = RoomService.generate_rooms(actor=self.request.user, **form.cleaned_data)
        messages.success(self.request, f"Created {len(rooms)} rooms and their beds.")
        origin = self.dialog_origin()
        if origin:
            return redirect(origin)
        return redirect("accommodation:floor-detail", pk=rooms[0].floor_id)


class BedPositionView(RecordFormView):
    form_class = UpdateBedPositionForm

    def get_form(self, data=None):
        form = super().get_form(data)
        form.fields.pop("bed")
        form.initial["position"] = self.obj.position
        return form


class FloorRestrictionView(RecordFormView):
    def get_form(self, data=None):
        form = super().get_form(data)
        form.initial["restriction_note"] = self.obj.restriction_note
        return form

    def save(self, form):
        floor = self.service(
            actor=self.request.user, floor=self.obj,
            note=form.cleaned_data["restriction_note"],
        )
        return self.success(floor)


class FloorConfigurationView(RecordFormView):
    description = "The override sets the configured limit for rooms that inherit it."

    def get_form(self, data=None):
        form = super().get_form(data)
        form.initial["bed_configuration"] = self.obj.bed_configuration_override_id
        return form

    def save(self, form):
        floor = self.service(
            actor=self.request.user, floor=self.obj,
            configuration=form.cleaned_data["bed_configuration"],
        )
        return self.success(floor)


class ReconfigureRoomView(RecordFormView):
    form_class = ReconfigureRoomForm
    description = "Select an active configuration and review the physical inventory changes."
    submit_label = "Review impact"
    review_salt = "accommodation.room-configuration"

    def get_form(self, data=None):
        form = super().get_form(data)
        form.fields.pop("room")
        return form

    def render_form(self, form, **extra):
        room = self.obj
        return super().render_form(
            form,
            configuration_chain=(
                ("Building default", room.building.default_bed_configuration),
                ("Floor override", room.floor.bed_configuration_override),
                ("Room override", room.bed_configuration_override),
                ("Effective configuration", room.effective_bed_configuration),
            ),
            **extra,
        )

    def save(self, form):
        actor = self.request.user
        configuration = form.cleaned_data["target_configuration"]
        token = self.request.POST.get("review")
        if not token:
            impact = MigrationService.inspect_room_configuration(
                actor=actor, room=self.obj, new_configuration=configuration,
            )
            affected_ids = [bed.pk for bed in impact["excess_beds"]]
            impact["blocked"] = bool(beds_with_housing_commitments(bed_ids=affected_ids))
            review = signing.dumps({
                "actor": str(actor.pk),
                "room": self.obj.pk,
                "configuration": configuration.pk,
                "count": impact["target_bed_count"],
                "positions": impact["bed_positions"],
                "retire": affected_ids,
            }, salt=self.review_salt)
            return self.render_form(form, impact=impact, review=review)

        try:
            reviewed = signing.loads(token, salt=self.review_salt, max_age=900)
        except signing.BadSignature as error:
            raise ValidationError("This review expired or is invalid. Review the impact again.") from error

        if (reviewed["actor"], reviewed["room"], reviewed["configuration"]) != (
            str(actor.pk), self.obj.pk, configuration.pk,
        ):
            raise ValidationError("The selection changed. Review the impact again.")

        result = MigrationService.reconfigure_room(
            actor=actor, room=self.obj, new_configuration=configuration,
            beds_to_remove=[Bed(pk=pk) for pk in reviewed["retire"]],
            expected_target_count=reviewed["count"],
            expected_positions=[tuple(position) for position in reviewed["positions"]],
        )
        return self.success(result["room"])


class StatusView(RecordFormView):
    submit_label = "Confirm change"

    def save(self, form):
        obj = self.service(actor=self.request.user, **{self.record_arg: self.obj})
        return self.success(obj)


class CreateBedView(CreateChildView):
    def parent_choices(self, queryset):
        return super().parent_choices(queryset).filter(
            floor__status=Floor.FloorStatus.ACTIVE, floor__building__is_active=True,
        ).select_related("floor__building")
