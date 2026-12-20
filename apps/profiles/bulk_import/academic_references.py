from django import forms
from django.db.models import Q

from apps.core.exceptions import ValidationError
from apps.profiles.bulk_import.defaults import is_blank
from apps.profiles.bulk_import.schema import REFERENCE_COLUMNS
from apps.profiles.models import AcademicYear, Program, StudentAcademicReference
from apps.profiles.student.services.academic_reference_service import (
    academic_reference,
    has_designated_primary,
    validate_reference_values,
)


class ReferenceColumns(forms.Form):
    reference_program = forms.CharField(required=False, max_length=255)
    admission_cohort = forms.CharField(required=False, max_length=20)
    reference_year_of_study = forms.IntegerField(required=False, min_value=1, max_value=32767)
    reference_expected_graduation_date = forms.DateField(required=False, input_formats=("%Y-%m-%d",))


FORMAL_FIELDS = ("program_code", "enrollment_start_date", "year_of_study", "expected_graduation_date")


def plan_reference(values, student=None, *, formal_values=None):
    """Return typed changes and the evidence that a roster reviewer inspected."""
    supplied = {key: values[key] for key in REFERENCE_COLUMNS if not is_blank(values.get(key))}
    formal_values = values if formal_values is None else formal_values
    formal = any(not is_blank(formal_values.get(key)) for key in FORMAL_FIELDS)
    if not supplied and not (student and formal):
        return None
    if formal and set(supplied) - {"admission_cohort"}:
        raise ValidationError("Basic program fields cannot be combined with formal enrollment fields.")
    form = ReferenceColumns(supplied)
    if not form.is_valid():
        raise ValidationError(form.errors)
    existing = academic_reference(student) if student else None
    reference = existing or StudentAcademicReference()
    authoritative = bool(student and has_designated_primary(student))
    if authoritative and set(supplied) - {"admission_cohort"}:
        raise ValidationError("Use enrollment operations to change program, year of study or graduation.")

    changes = {}
    targets = {}
    for column, field, model in (
        ("admission_cohort", "admission_cohort_id", AcademicYear),
        ("reference_program", "program_id", Program),
    ):
        if column not in supplied:
            continue
        label = form.cleaned_data[column]
        match = Q(name__iexact=label)
        if model is Program:
            match |= Q(code__iexact=label)
        candidates = list(model.objects.filter(match)[:2])
        if len(candidates) != 1:
            raise ValidationError({column: ["Enter an unambiguous existing catalog name or code."]})
        target = candidates[0]
        changes[field] = target.pk
        targets[column] = {"pk": target.pk, "name": target.name, "version": target.updated_at}
    for field in ("year_of_study", "expected_graduation_date"):
        column = f"reference_{field}"
        if column in supplied:
            changes[field] = form.cleaned_data[column]
    changes = {field: value for field, value in changes.items() if getattr(reference, field) != value}
    validate_reference_values(student, reference, changes)
    return {
        "changes": changes,
        "targets": targets,
        "version": existing.updated_at if existing else None,
        "primary_designated": authoritative,
    }
