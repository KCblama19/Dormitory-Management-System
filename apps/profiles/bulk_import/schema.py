
"""Supported roster columns and conservative header suggestions."""

import re

from apps.profiles.bulk_import.forms import (
    StaffImportRowForm,
    StudentImportRowForm,
)


REFERENCE_COLUMNS = (
    "reference_program",
    "admission_cohort",
    "reference_year_of_study",
    "reference_expected_graduation_date",
)


STUDENT_TEMPLATE_COLUMNS = (
    "student_id",
    "first_name",
    "middle_name",
    "last_name",
    "date_of_birth",
    "gender",
    "nationality",
    "account_email",
    "campus",
    "building",
    "campus_start_date",
)


ADVANCED_STUDENT_TEMPLATE_COLUMNS = (
    "student_id",
    "first_name",
    "middle_name",
    "last_name",
    "date_of_birth",
    "gender",
    "nationality",
    "account_email",
    "admission_status",
    "eligibility_status",
    "academic_year",
    "program_code",
    "year_of_study",
    "enrollment_start_date",
    "expected_graduation_date",
    "university_code",
    "campus_code",
    "building_id",
    "campus_start_date",
    "campus_arrival_date",
    "bio",
    "campus",
    "building",
    "building_code",
    *REFERENCE_COLUMNS,
)


STAFF_TEMPLATE_COLUMNS = (
    "staff_id",
    "first_name",
    "middle_name",
    "last_name",
    "date_of_birth",
    "gender",
    "account_email",
    "university_code",
    "campus_code",
    "building_code",
    "role",
)


COMMON_ALIASES = {
    "first_name": (
        "given name",
        "given names",
        "firstname",
        "forename",
    ),
    "middle_name": (
        "middle names",
        "middlename",
    ),
    "last_name": (
        "surname",
        "family name",
        "lastname",
    ),
    "date_of_birth": (
        "dob",
        "birth date",
        "birthdate",
        "birthday",
    ),
    "gender": (
        "sex",
        "gender code",
    ),
    "account_email": (
        "email",
        "email address",
        "institutional email",
        "mail",
    ),
    "university_code": (
        "university",
        "institution code",
    ),
    "campus_code": (
        "campus",
        "campus identifier",
    ),
}


STUDENT_ALIASES = {
    "student_id": (
        "student number",
        "student identifier",
        "student no",
        "registration number",
        "matriculation number",
    ),
    "nationality": (
        "country",
        "country code",
        "citizenship",
    ),
    "academic_year": (
        "academic session",
        "school year",
    ),
    "program_code": (
        "programme code",
        "course code",
        "program",
        "programme",
    ),
    "year_of_study": (
        "study year",
        "year level",
    ),
    "enrollment_start_date": (
        "enrolment start date",
        "enrollment date",
        "enrolment date",
    ),
    "expected_graduation_date": (
        "expected graduation",
        "graduation date",
    ),
    "campus_start_date": (
        "campus placement date",
        "campus assignment date",
    ),
    "campus_arrival_date": (
        "arrival date",
        "actual arrival",
        "arrival timestamp",
    ),
    "admission_status": (
        "admission",
    ),
    "eligibility_status": (
        "housing eligibility",
        "accommodation eligibility",
    ),
}


STAFF_ALIASES = {
    "staff_id": (
        "staff number",
        "employee id",
        "employee number",
        "staff identifier",
    ),
    "building_code": (
        "building",
        "dormitory code",
    ),
    "role": (
        "staff role",
        "building role",
    ),
}


def normalize_kind(kind: str) -> str:
    """
    Support both legacy CLI values and ImportBatch choice values.
    """
    value = kind.strip().lower()

    if value not in {"students", "staff"}:
        raise ValueError("Unsupported profile import type.")

    return value


def template_columns(kind: str, *, advanced=False) -> tuple[str, ...]:
    """Return the preferred human-readable import schema."""
    kind = normalize_kind(kind)

    if kind == "students":
        return ADVANCED_STUDENT_TEMPLATE_COLUMNS if advanced else STUDENT_TEMPLATE_COLUMNS

    if advanced:
        raise ValueError("Advanced templates are available for student imports.")

    return STAFF_TEMPLATE_COLUMNS


def allowed_columns(kind: str) -> set[str]:
    """
    Include preferred reference codes and existing legacy fields.

    Do not accept arbitrary model attributes as importable columns.
    """
    kind = normalize_kind(kind)

    form_class = (
        StudentImportRowForm
        if kind == "students"
        else StaffImportRowForm
    )

    reference_columns = {"university_code", "campus_code", "building_code", "gender"}
    if kind == "students":
        reference_columns.update(("campus", "building", *REFERENCE_COLUMNS))
    return reference_columns | set(form_class.base_fields)


def _header_key(value: str) -> str:
    """Match common formatting variations in source headers."""
    return re.sub(
        r"[\W_]+",
        " ",
        value.casefold(),
    ).strip()


def suggest_column_mapping(
    kind: str,
    headers,
) -> dict[str, str]:
    """
    Suggest canonical-field-to-source-header mappings.

    A field is suggested only when its source column is unambiguous.
    Suggestions never authorize importing a field.
    """
    kind = normalize_kind(kind)

    aliases = {
        **COMMON_ALIASES,
        **(
            STUDENT_ALIASES
            if kind == "students"
            else STAFF_ALIASES
        ),
    }

    available = allowed_columns(kind)
    candidates = {}
    exact_fields = {_header_key(field) for field in available}

    for target in sorted(available):
        accepted = {
            _header_key(target),
            *(
                _header_key(alias)
                for alias in aliases.get(target, ())
            ),
        }

        matches = [
            header
            for header in headers
            if header and _header_key(header) in accepted
            and (_header_key(header) == _header_key(target)
                 or _header_key(header) not in exact_fields)
        ]

        if len(matches) == 1:
            candidates[target] = matches[0]

    # Do not suggest a source column if more than one target
    # field could receive it.
    return {
        target: source
        for target, source in candidates.items()
        if list(candidates.values()).count(source) == 1
    }
