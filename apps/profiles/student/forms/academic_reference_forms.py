from django import forms
from django.db.models import Q

from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.program import Program
from apps.profiles.student.services.academic_reference_service import has_designated_primary


class AcademicReferenceForm(forms.Form):
    version = forms.CharField(required=False, widget=forms.HiddenInput)
    admission_cohort = forms.ModelChoiceField(queryset=AcademicYear.objects.none(), required=False)
    program = forms.ModelChoiceField(queryset=Program.objects.none(), required=False)
    year_of_study = forms.IntegerField(required=False, min_value=1, max_value=32767)
    expected_graduation_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def __init__(self, *args, student, reference, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["version"] = reference.updated_at.isoformat() if reference else ""
        self.enrollment_managed = has_designated_primary(student)
        if self.enrollment_managed:
            for field in ("program", "year_of_study", "expected_graduation_date"):
                del self.fields[field]
        for field, model in (("admission_cohort", AcademicYear), ("program", Program)):
            if field in self.fields:
                selected = getattr(reference, f"{field}_id", None)
                self.fields[field].queryset = model.objects.filter(Q(is_active=True) | Q(pk=selected))
                self.initial[field] = selected
        for field in ("year_of_study", "expected_graduation_date"):
            if field in self.fields:
                self.initial[field] = getattr(reference, field, None)
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                "form-select" if isinstance(field, forms.ModelChoiceField) else "form-control"
            )

    def reference_values(self):
        values = self.cleaned_data.copy()
        values.pop("version")
        for field in ("admission_cohort", "program"):
            if field in values:
                values[f"{field}_id"] = getattr(values.pop(field), "pk", None)
        return values
