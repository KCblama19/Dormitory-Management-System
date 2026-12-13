
"""Validate and apply common values to new institutional records."""

from collections.abc import Mapping
from datetime import date, datetime

from django import forms
from django.core.exceptions import ValidationError

from apps.profiles.bulk_import.forms import (
    StaffImportRowForm,
    StudentImportRowForm,
)
from apps.profiles.bulk_import.models import ImportBatch
from apps.profiles.bulk_import.references import CAMPUS_REFERENCE_FIELDS
from apps.profiles.bulk_import.schema import normalize_kind
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student


STUDENT_DEFAULT_FIELDS = frozenset({
    "admission_status",
    "eligibility_status",
    "academic_year",
    "program_code",
    "year_of_study",
    "enrollment_start_date",
    "expected_graduation_date",
    "campus_id",
    "building_id",
    "campus_start_date",
})


STAFF_DEFAULT_FIELDS = frozenset({
    "building_id",
    "role",
})


ENROLLMENT_DEFAULT_FIELDS = (
    "year_of_study",
    "enrollment_start_date",
    "expected_graduation_date",
)


def is_blank(value) -> bool:
    """Distinguish missing values from invalid explicit values."""
    return (
        value is None
        or (
            isinstance(value, str)
            and not value.strip()
        )
    )


def validate_batch_defaults(
    kind: str,
    defaults: Mapping,
) -> dict:
    """
    Validate administrator-selected defaults independently of row data.

    Return JSON-compatible values suitable for persistence in the
    ImportBatch.batch_defaults field.

    Reference defaults use database identifiers selected by the
    administrator. Spreadsheet references may use institutional codes.
    """
    kind = normalize_kind(kind)

    if not isinstance(defaults, Mapping):
        raise ValidationError(
            "Batch defaults must be a field-value mapping."
        )

    if kind == "students":
        allowed_fields = STUDENT_DEFAULT_FIELDS
        form_class = StudentImportRowForm

    else:
        allowed_fields = STAFF_DEFAULT_FIELDS
        form_class = StaffImportRowForm

    if set(defaults) - allowed_fields:
        raise ValidationError({
            "batch_defaults": [
                "One or more fields cannot be used as batch defaults."
            ],
        })

    normalized = {}
    errors = {}

    for name, value in defaults.items():
        if is_blank(value):
            continue

        # Defaults are selected through ordinary form controls.
        # Reject nested objects and boolean values rather than
        # allowing unintended implicit conversions.
        if (
            isinstance(value, (bool, datetime))
            or not isinstance(value, (str, int, date))
        ):
            errors[name] = [
                "Supply a valid scalar default value."
            ]
            continue

        field = form_class.base_fields[name]
        
        if (
            isinstance(field, forms.DateField)
            and not isinstance(value, (str, date))
        ) or (
            isinstance(value, date)
            and not isinstance(field, forms.DateField)
        ):
            errors[name] = [
                "Supply a value in the expected field format."
            ]
            continue
        
        try:
            cleaned = field.clean(value)

        except ValidationError as exc:
            errors[name] = exc.messages
            continue

        if cleaned is None or cleaned == "":
            continue

        if name == "campus_id":
            if (
                not cleaned.is_active
                or not cleaned.university.is_active
            ):
                errors[name] = [
                    "Select an operational campus."
                ]
                continue

        if name == "building_id":
            if (
                not cleaned.is_active
                or not cleaned.campus.is_active
                or not cleaned.campus.university.is_active
            ):
                errors[name] = [
                    "Select an operational building."
                ]
                continue

        if (
            name == "year_of_study"
            and cleaned > 32767
        ):
            errors[name] = [
                "Year of study exceeds the supported range."
            ]
            continue

        if isinstance(field, forms.ModelChoiceField):
            lookup_field = field.to_field_name or "pk"

            normalized[name] = getattr(
                cleaned,
                lookup_field,
            )

        elif isinstance(cleaned, date):
            normalized[name] = cleaned.isoformat()

        else:
            normalized[name] = cleaned

    if errors:
        raise ValidationError(errors)

    return normalized


def _fill_missing(
    data: dict,
    defaults: Mapping,
    field: str,
) -> None:
    """Apply a default without replacing an explicit source value."""
    if (
        field in defaults
        and is_blank(data.get(field))
    ):
        data[field] = defaults[field]


def _has_explicit_reference(
    data: Mapping,
    fields: tuple[str, ...],
) -> bool:
    return any(
        not is_blank(data.get(field))
        for field in fields
    )


def apply_creation_defaults(
    kind: str,
    values: Mapping,
    defaults: Mapping,
    *,
    purpose=ImportBatch.OnboardingPurpose.IDENTITY_ONLY,
) -> dict:
    """
    Return creation inputs with missing common values populated.

    The caller must pass validated defaults. This function must
    never be used to apply changes to an existing institutional profile.
    """
    kind = normalize_kind(kind)
    data = dict(values)

    if kind == "staff":
        # A source building code, ID or scope must be validated
        # as supplied. Do not combine it with another default building.
        if not _has_explicit_reference(
            data,
            (
                "building_id",
                "building_code",
                "campus_code",
                "university_code",
            ),
        ):
            _fill_missing(
                data,
                defaults,
                "building_id",
            )

        _fill_missing(data, defaults, "role")

        if is_blank(data.get("role")):
            data["role"] = Staff.Role.BUILDING_STAFF

        return data

    _fill_missing(data, defaults, "admission_status")
    _fill_missing(data, defaults, "eligibility_status")

    if is_blank(data.get("admission_status")):
        data["admission_status"] = (
            Student.AdmissionStatus.ACCEPTED
        )

    if is_blank(data.get("eligibility_status")):
        data["eligibility_status"] = (
            Student.EligibilityStatus.ELIGIBLE
            if purpose == ImportBatch.OnboardingPurpose.ACCOMMODATION_READY
            else Student.EligibilityStatus.PENDING
        )

    _fill_missing(data, defaults, "program_code")

    if not _has_explicit_reference(data, CAMPUS_REFERENCE_FIELDS):
        _fill_missing(data, defaults, "campus_id")

    has_program = not is_blank(
        data.get("program_code")
    )

    has_campus = _has_explicit_reference(
        data,
        CAMPUS_REFERENCE_FIELDS,
    )

    # Academic defaults should not accidentally introduce
    # incomplete academic records into identity-only imports.
    if has_program or has_campus:
        _fill_missing(
            data,
            defaults,
            "academic_year",
        )

    if has_program:
        for field in ENROLLMENT_DEFAULT_FIELDS:
            _fill_missing(
                data,
                defaults,
                field,
            )

    if has_campus:
        _fill_missing(
            data,
            defaults,
            "campus_start_date",
        )

    return data
