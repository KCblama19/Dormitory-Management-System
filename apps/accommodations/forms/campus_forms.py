from django import forms

from apps.accommodations.geography import (
    NO_REGION, OTHER, country_timezones, places_for_region, region_choices,
)
from apps.accommodations.models.campus.campus_model import Campus
from apps.core.forms import StyledFormMixin, TimezoneSelect
from apps.core.timezones import timezone_choices


class CampusForm(StyledFormMixin, forms.ModelForm):
    location_enabled = True
    region_id = forms.ChoiceField(label="Province/state/region", required=False)
    place_id = forms.ChoiceField(label="City/locality", required=False)
    province = forms.CharField(label="Region name (other)", required=False, max_length=100)
    city = forms.CharField(label="City/locality name (other)", required=False, max_length=100)
    timezone = forms.ChoiceField(
        label="Campus timezone",
        widget=TimezoneSelect,
        help_text="Used for campus deadlines. Select a timezone or accept the location suggestion.",
    )

    class Meta:
        model = Campus
        fields = (
            "university",
            "name",
            "code",
            "country",
            "region_id",
            "province",
            "place_id",
            "city",
            "address",
            "postal_code",
            "timezone",
            "default_check_in_grace_period_days",
            "description",
        )
        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 4},
            ),
        }
        
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # A campus's parent university is selected only during creation.
        # Editing an existing campus must not change its parent.
        if self.instance and self.instance.pk:
            self.fields.pop("university")
            self.initial["region_id"] = OTHER if self.instance.province else NO_REGION
            self.initial["place_id"] = OTHER

        country = str(self["country"].value() or "")
        regions = region_choices(country)
        region = self["region_id"].value()
        self.fields["region_id"].choices = [
            ("", "Select a region"), *regions,
            (OTHER, "Other / Not listed"), (NO_REGION, "Not applicable"),
        ]
        self.places = {row[0]: row for row in places_for_region(country, region)}
        self.fields["place_id"].choices = [
            ("", "Select a city/locality"),
            *((key, row[1]) for key, row in self.places.items()),
            (OTHER, "Other / Not listed"),
        ]
        self.regions = dict(regions)
        zones = dict(timezone_choices())
        local = [zone for zone in country_timezones().get(country, []) if zone in zones]
        self.fields["timezone"].choices = [
            ("", "Select a timezone"),
            *((zone, zones[zone]) for zone in local),
            *((zone, label) for zone, label in zones.items() if zone not in local),
        ]

    def clean(self):
        values = super().clean()
        region = values.pop("region_id", "")
        place_id = values.pop("place_id", "")
        if region == NO_REGION:
            values["province"] = ""
        elif region in self.regions:
            values["province"] = self.regions[region]
        elif region == OTHER and not values.get("province") and "province" not in self.errors:
            self.add_error("province", "Enter the region name.")
        if place_id in self.places:
            values["city"] = self.places[place_id][1]
        elif not values.get("city") and "city" not in self.errors and "place_id" not in self.errors:
            self.add_error("city", "Select a city/locality or enter its name.")
        return values

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_name(self):
        return self.cleaned_data["name"].strip()
