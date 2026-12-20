"""Forms for configuring, uploading, mapping, and confirming an import."""

from copy import deepcopy

from django import forms

from apps.accommodations.presentation import hierarchy_choice_labels
from apps.core.forms import StyledFormMixin
from apps.profiles.bulk_import.defaults import STAFF_DEFAULT_FIELDS, STUDENT_DEFAULT_FIELDS
from apps.profiles.bulk_import.forms import StaffImportRowForm, StudentImportRowForm
from apps.profiles.bulk_import.limits import DEFAULT_IMPORT_LIMITS
from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.references import ReferenceResolutionError, parse_reference_mappings
from apps.university.models import University
from apps.profiles.bulk_import.schema import allowed_columns, suggest_column_mapping, template_columns


class ImportConfigurationForm(StyledFormMixin, forms.Form):
    operation_mode = forms.ChoiceField(choices=ImportBatch.OperationMode.choices)
    purpose = forms.ChoiceField(
        label="Onboarding purpose", choices=ImportBatch.OnboardingPurpose.choices,
    )
    university_context = forms.ModelChoiceField(
        queryset=University.objects.filter(is_active=True),
        required=False, empty_label="Any university",
        help_text="Scopes campus and building lookups across all rows.",
    )
    reference_mappings = forms.CharField(
        required=False, max_length=12000, widget=forms.Textarea(attrs={"rows": 4}),
        help_text=(
            "One mapping per line. Enter source campus = existing campus name or code. "
            "For buildings, enter existing campus | source building = existing building name or code."
        ),
    )
    expected_check_in = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Required when preparing students for accommodation.",
    )

    def __init__(self, *args, kind, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind = kind
        if kind == "students":
            defaults = STUDENT_DEFAULT_FIELDS
            source_fields = StudentImportRowForm.base_fields
        else:
            defaults = STAFF_DEFAULT_FIELDS
            source_fields = StaffImportRowForm.base_fields
            del self.fields["purpose"]
            del self.fields["expected_check_in"]
            del self.fields["university_context"]
            del self.fields["reference_mappings"]

        self.default_names = [name for name in source_fields if name in defaults]
        for name in self.default_names:
            field = deepcopy(source_fields[name])
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(attrs={"type": "date"})
            if isinstance(field, forms.ModelChoiceField):
                hierarchy_choice_labels(field)
                if field.empty_label == "---------":
                    field.empty_label = "No default"
            elif isinstance(field, forms.ChoiceField):
                # An optional select needs a blank choice so the browser
                # does not submit a creation default the user never chose.
                field.choices = [("", "No default"), *field.choices]
            field.required = False
            self.fields[name] = field
        self.accommodation_defaults = [
            "campus_id", "building_id", "campus_start_date", "admission_status", "eligibility_status"
        ] if kind == "students" else self.default_names
        self.academic_defaults = [name for name in self.default_names if name not in self.accommodation_defaults]
        if kind == "students":
            for name, label in (
                ("campus_id", "Default campus"), ("building_id", "Default building"),
                ("campus_start_date", "Placement start date"), ("expected_check_in", "Target check-in date"),
                ("admission_status", "Default admission"), ("eligibility_status", "Default housing eligibility"),
            ):
                self.fields[name].label = label
            self.fields["campus_start_date"].help_text = "Effective placement date for new rows that omit it."
            self.fields["expected_check_in"].help_text = (
                "Required for accommodation-ready imports. Used to check readiness for that day."
            )
            self.order_fields([
                "operation_mode", "purpose", "university_context",
                "campus_id", "building_id", "campus_start_date", "expected_check_in",
                "admission_status", "eligibility_status", "reference_mappings", *self.academic_defaults,
            ])
        for field in self.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class

    @property
    def show_advanced(self):
        return any(self[name].errors for name in self.academic_defaults)

    def clean(self):
        cleaned = super().clean()
        purpose = cleaned.get("purpose", ImportBatch.OnboardingPurpose.IDENTITY_ONLY)
        expected = cleaned.get("expected_check_in")
        if purpose == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY and expected is None:
            self.add_error("expected_check_in", "Select the target check-in date.")
        defaults = {}
        for name in self.default_names:
            value = cleaned.get(name)
            if value is None or value == "":
                continue
            if cleaned.get("operation_mode") == ImportBatch.OperationMode.UPDATE_ONLY:
                self.add_error(name, "Creation defaults are unavailable in update-only imports.")
                continue
            field = self.fields[name]
            if isinstance(field, forms.ModelChoiceField):
                value = getattr(value, field.to_field_name or "pk")
            defaults[name] = value

        reference_config = {}
        if self.kind == "students":
            university = cleaned.get("university_context")
            campus = cleaned.get("campus_id")
            building = cleaned.get("building_id")
            if university and campus and campus.university_id != university.pk:
                self.add_error("campus_id", "Select a default campus within the university context.")
            if university and building and building.campus.university_id != university.pk:
                self.add_error("building_id", "Select a default building within the university context.")
            elif campus and building and building.campus_id != campus.pk:
                self.add_error("building_id", "Select a default building on the default campus.")
            try:
                reference_config = parse_reference_mappings(
                    cleaned.get("reference_mappings", ""), university.pk if university else None,
                )
            except ReferenceResolutionError as exc:
                self.add_error("reference_mappings", str(exc))

        cleaned["configuration"] = {
            "kind": self.kind,
            "operation_mode": cleaned.get("operation_mode"),
            "purpose": purpose,
            "expected_check_in": expected,
            "defaults": defaults,
            "reference_config": reference_config,
        }
        return cleaned


class RosterUploadForm(StyledFormMixin, forms.Form):
    roster = forms.FileField(
        label="Roster file",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,.xlsx"}),
        help_text="Choose a UTF-8 CSV or Excel workbook up to 10 MiB.",
    )

    def clean_roster(self):
        roster = self.cleaned_data["roster"]
        if roster.size > DEFAULT_IMPORT_LIMITS.max_file_bytes:
            raise forms.ValidationError("The roster exceeds 10 MiB.")
        return roster


class WorksheetForm(StyledFormMixin, forms.Form):
    sheet = forms.ChoiceField(label="Worksheet")

    def __init__(self, *args, sheets, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sheet"].choices = [(sheet, sheet) for sheet in sheets]


class MappingForm(StyledFormMixin, forms.Form):
    def __init__(self, *args, kind, headers, **kwargs):
        super().__init__(*args, **kwargs)
        identity = "student_id" if kind == "students" else "staff_id"
        self.suggestions = suggest_column_mapping(kind, headers)
        columns = template_columns(kind)
        fields = (*columns, *sorted(allowed_columns(kind) - set(columns)))
        choices = [("", "Leave unmapped"), *((header, header) for header in headers)]
        for name in fields:
            label = name.replace("_", " ").capitalize()
            self.fields[name] = forms.ChoiceField(
                choices=choices, required=name == identity,
                label=label, initial=self.suggestions.get(name),
            )
        for field in self.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class

    def clean(self):
        cleaned = super().clean()
        mapped = [value for value in cleaned.values() if value]
        if len(mapped) != len(set(mapped)):
            raise forms.ValidationError("Map each source column to at most one field.")
        return cleaned


class RevisionForm(forms.Form):
    expected_revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    approve_partial = forms.BooleanField(
        required=False, label="Process only the valid rows and leave invalid rows unchanged.",
    )


class ReauthenticationForm(StyledFormMixin, forms.Form):
    password = forms.CharField(
        label="Current administrator password", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class ImportHistoryForm(StyledFormMixin, forms.Form):
    kind = forms.ChoiceField(required=False, choices=[("", "All types"), *ImportBatch.Kind.choices])
    operation_mode = forms.ChoiceField(
        required=False, choices=[("", "All operations"), *ImportBatch.OperationMode.choices],
    )
    status = forms.ChoiceField(
        required=False, choices=[("", "All statuses"), *ImportBatch.Status.choices],
    )
    since = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}),
        label="Created on or after",
    )
