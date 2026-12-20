from django import forms
from django.db.models import Q

from apps.accommodations.models import Campus


class CampusBuildingSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        if hasattr(value, "instance"):
            option["attrs"]["data-campus"] = value.instance.campus_id
        return option


def campus_choices_for(buildings, *, include=None):
    """Derive campus choices from the caller's authorized building scope."""
    scope = Q(pk__in=buildings.order_by().values("campus_id"))
    if include is not None:
        scope |= Q(pk=include)
    return Campus.objects.filter(scope).select_related("university").order_by(
        "name", "university__name", "code", "pk",
    )


class ScopedCampusChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, campus):
        return f"{campus.name} · {campus.code} · {campus.university.code}"


def bind_campus_building(form, building_name="building"):
    """Link the native controls by rendered name, including prefixed forms."""
    form.fields["campus"].widget.attrs["data-searchable"] = ""
    field = form.fields[building_name]
    field.widget = CampusBuildingSelect({
        **field.widget.attrs, "data-campus-control": form.add_prefix("campus"), "data-searchable": "",
    })
    field.widget.choices = field.choices


def validate_campus_building(form, data, building_name="building"):
    building = data.get(building_name)
    campus = data.get("campus")
    if building and (campus is None or building.campus_id != campus.pk):
        form.add_error(building_name, "Select a building on the chosen campus.")
