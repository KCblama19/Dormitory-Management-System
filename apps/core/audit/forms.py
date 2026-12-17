from django import forms
from django.utils.translation import gettext_lazy as _


ROLES = {
    "ADMIN": _("Administrator"),
    "BUILDING_MANAGER": _("Building manager"),
    "BUILDING_STAFF": _("Building staff"),
    "STAFF": _("Staff"),
    "STUDENT": _("Student"),
    "SYSTEM": _("System"),
}
CATEGORIES = {
    "user": _("Accounts"), "student": _("Students"), "staff": _("Staff"),
    "academic": _("Academics"), "placement": _("Placements"),
    "inventory": _("Inventory"), "institution": _("Institution"),
    "booking": _("Bookings"), "allocation": _("Allocations"),
    "assignment": _("Accommodation lifecycle"), "transfer": _("Transfers"),
    "import": _("Imports"),
}


class AuditFilters(forms.Form):
    q = forms.CharField(label=_("Search"), max_length=150, required=False)
    source = forms.ChoiceField(label=_("History"), required=False, choices=[
        ("", _("CampusDorm events")), ("admin", _("Django admin history")),
    ])
    category = forms.ChoiceField(label=_("Event category"), required=False,
                                choices=[("", _("All categories")), *CATEGORIES.items()])
    resource = forms.CharField(label=_("Resource type"), max_length=60, required=False)
    role = forms.ChoiceField(label=_("Actor role"), required=False,
                            choices=[("", _("All roles")), *ROLES.items()])
    start = forms.DateField(label=_("From date"), required=False,
                            widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label=_("Through date"), required=False,
                          widget=forms.DateInput(attrs={"type": "date"}))
    building = forms.CharField(label=_("Building reference"), max_length=64, required=False)
    campus = forms.CharField(label=_("Campus reference"), max_length=64, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                "form-select form-select-sm" if isinstance(field.widget, forms.Select)
                else "form-control form-control-sm"
            )

    def clean(self):
        values = super().clean()
        if values.get("start") and values.get("end") and values["start"] > values["end"]:
            self.add_error("end", _("Enter an end date on or after the start date."))
        return values
