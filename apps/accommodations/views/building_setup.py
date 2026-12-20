from django import forms
from django.contrib import messages
from django.core import signing
from django.shortcuts import redirect

from apps.accommodations.forms.floor_forms import CreateFloorForm
from apps.accommodations.models import Building
from apps.accommodations.services.building_setup_service import BuildingSetupService
from apps.accommodations.views.base import RecordFormView
from apps.core.exceptions import ValidationError
from apps.core.policies import AccommodationPolicy as Policy


class BuildingSetupForm(CreateFloorForm):
    floor_count = forms.IntegerField(min_value=1, max_value=BuildingSetupService.MAX_FLOORS, label="New floors")
    max_rooms_per_floor = forms.IntegerField(
        min_value=1, max_value=BuildingSetupService.MAX_FLOOR_ROOM_CAPACITY,
        label="Maximum rooms per new floor",
    )
    rooms_per_floor = forms.IntegerField(
        min_value=0, max_value=BuildingSetupService.MAX_ROOMS, label="Rooms to generate per new floor",
    )
    review = forms.CharField(widget=forms.HiddenInput)
    field_order = [
        "floor_count", "max_rooms_per_floor", "rooms_per_floor",
        "bed_configuration_override", "gender_configuration",
    ]

    def __init__(self, *args, building, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop("building")
        self.fields["bed_configuration_override"].empty_label = "Inherit building default"
        if building.gender_policy != Building.GenderPolicy.MIXED:
            self.fields["gender_configuration"].choices = [("", "Inherit building policy")]
        else:
            choices = self.fields["gender_configuration"].choices
            self.fields["gender_configuration"].choices = [("", "Inherit building policy"), *choices]


class BuildingCreateView(RecordFormView):
    create_detail = True

    def render_form(self, form, **extra):
        return super().render_form(form, building_create=True, **extra)

    def success(self, obj):
        if self.request.POST.get("continue_to_setup") == "1":
            messages.success(self.request, "Building saved.")
            return redirect(self.url("setup", obj))
        return super().success(obj)


class BuildingSetupView(RecordFormView):
    model = Building
    route = "building"
    label = "building"
    title = "Set up floors and rooms"
    description = "Generate new floors with the same room capacity and bed configuration."
    form_class = BuildingSetupForm
    policy = Policy.can_create_floor
    submit_label = "Generate inventory"
    review_salt = "accommodation.building-setup"

    def get_form(self, data=None):
        form = self.form_class(data, building=self.obj)
        self.inventory = BuildingSetupService.inventory(self.obj)
        self.remaining = max(0, self.obj.max_floors - len(self.inventory))
        choices = form.fields["bed_configuration_override"].queryset
        self.configurations = dict(choices.values_list("pk", "bed_count"))
        default = self.obj.default_bed_configuration
        self.configurations[default.pk] = default.bed_count
        form.initial.update({
            "floor_count": min(self.remaining, BuildingSetupService.MAX_FLOORS),
            "max_rooms_per_floor": 20,
            "rooms_per_floor": 20,
            "review": signing.dumps({
                "building": self.obj.pk, "inventory": self.inventory,
                "default": default.pk,
                "configurations": self.configurations,
            }, salt=self.review_salt, compress=True),
        })
        return form

    def render_form(self, form, **extra):
        return super().render_form(
            form, setup=True, existing_floors=len(self.inventory), remaining=self.remaining,
            bed_capacities=self.configurations,
            setup_limits={
                "floors": BuildingSetupService.MAX_FLOORS, "rooms": BuildingSetupService.MAX_ROOMS,
                "beds": BuildingSetupService.MAX_BEDS, "remaining": self.remaining,
            },
            **extra,
        )

    def save(self, form):
        values = dict(form.cleaned_data)
        try:
            snapshot = signing.loads(values.pop("review"), salt=self.review_salt)
        except signing.BadSignature as exc:
            raise ValidationError("Reload setup before submitting inventory.") from exc
        if snapshot["building"] != self.obj.pk:
            raise ValidationError("The reviewed setup belongs to a different building.")
        override = values["bed_configuration_override"]
        config_id = override.pk if override else snapshot["default"]
        expected = [config_id, snapshot["configurations"].get(str(config_id))]
        floors, rooms, beds = BuildingSetupService.generate(
            actor=self.request.user, building=self.obj, expected_inventory=snapshot["inventory"],
            expected_configuration=expected, **values,
        )
        messages.success(self.request, f"Created {floors} floors, {rooms} rooms and {beds} beds.")
        return redirect(self.url("detail", self.obj))
