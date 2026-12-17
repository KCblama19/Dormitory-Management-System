from django import forms
from django.utils.translation import gettext_lazy as _

from apps.accommodations.models import Campus
from apps.accommodations.location_forms import (
    ScopedCampusChoiceField, bind_campus_building, campus_choices_for, validate_campus_building,
)
from apps.university.models import University


class ReportFilters(forms.Form):
    def __init__(self, data, *, report, buildings, administrator):
        super().__init__(data)
        if report.location:
            campuses = (
                Campus.objects.select_related("university").order_by("name", "university__name", "code", "pk")
                if administrator else campus_choices_for(buildings)
            )
            self.fields["university"] = forms.ModelChoiceField(
                label=_("University"), required=False, empty_label=_("All universities"),
                queryset=University.objects.filter(pk__in=campuses.order_by().values("university_id"))
                .order_by("name", "pk"),
            )
            self.fields["campus"] = ScopedCampusChoiceField(
                label=_("Campus"), required=False, queryset=campuses, empty_label=_("All campuses"),
            )
            self.fields["building"] = forms.ModelChoiceField(
                label=_("Building"), required=False, empty_label=_("All buildings"),
                queryset=buildings.select_related("campus").order_by("campus__name", "name", "pk"),
            )
            bind_campus_building(self)
        if report.history:
            for key, label in (("from_date", _("From date")), ("to_date", _("Through date"))):
                self.fields[key] = forms.DateField(
                    label=label, required=False, input_formats=["%Y-%m-%d"],
                    widget=forms.DateInput(attrs={"type": "date"}),
                )
        if report.search:
            self.fields["q"] = forms.CharField(label=report.search, max_length=100, required=False)
        for key, label, choices in report.choices:
            default_label = _("Building") if key == "breakdown" else _("All")
            self.fields[key] = forms.ChoiceField(
                label=label, choices=[("", default_label), *choices], required=False,
            )
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                "form-select form-select-sm" if isinstance(field.widget, forms.Select)
                else "form-control form-control-sm"
            )

    def clean(self):
        data = super().clean()
        validate_campus_building(self, data)
        university, campus = data.get("university"), data.get("campus")
        if university and campus and campus.university_id != university.pk:
            self.add_error("campus", _("Select a campus in the chosen university."))
        start, end = data.get("from_date"), data.get("to_date")
        if start and end and end < start:
            self.add_error("to_date", _("Enter a date on or after the start date."))
        return data

    def applied(self):
        for name, value in self.cleaned_data.items():
            if not value:
                continue
            field = self.fields[name]
            if isinstance(field, forms.ChoiceField) and not isinstance(field, forms.ModelChoiceField):
                value = dict(field.choices)[value]
            yield field.label, value
