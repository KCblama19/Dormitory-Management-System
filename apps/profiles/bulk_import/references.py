
"""Resolve human-readable institutional roster references."""

from dataclasses import replace

from django.db.models import Q
from django_countries import countries

from apps.accommodations.models import Building, Campus
from apps.core.models.gender_model import Gender
from apps.profiles.bulk_import.schema import normalize_kind
from apps.profiles.bulk_import.tabular import ImportRow
from apps.university.models import University


class ReferenceResolutionError(ValueError):
    """A supplied institutional reference cannot be resolved safely."""


def _has_value(value) -> bool:
    return value is not None and value != ""


def _code(value, field: str) -> str:
    """Require institutional codes to retain their textual identity."""
    if not isinstance(value, str) or not value.strip():
        raise ReferenceResolutionError(
            f"{field}: Supply a valid text code."
        )

    return value.strip()


def _get_unique(queryset, field: str):
    """Resolve exactly one record without guessing ambiguous matches."""
    matches = list(queryset[:2])

    if not matches:
        raise ReferenceResolutionError(
            f"{field}: No matching institutional reference exists."
        )

    if len(matches) != 1:
        raise ReferenceResolutionError(
            f"{field}: Multiple matching references exist. "
            "Provide the appropriate institutional scope."
        )

    return matches[0]


def _resolve_university(value):
    code = _code(value, "university_code")

    university = _get_unique(
        University.objects.filter(code=code),
        "university_code",
    )

    if not university.is_active:
        raise ReferenceResolutionError(
            "university_code: The selected university is inactive."
        )

    return university


def _resolve_gender(value):
    code = _code(value, "gender")

    gender = _get_unique(
        Gender.objects.filter(
            Q(code__iexact=code)
            | Q(name__iexact=code)
        ),
        "gender",
    )

    if not gender.is_active:
        raise ReferenceResolutionError(
            "gender: The selected gender is inactive."
        )

    return gender


def _resolve_nationality(value) -> str:
    """
    Accept ISO alpha-2 codes or an unambiguous country name.

    Country-name matching uses the configured django-countries
    display language. No fuzzy country guesses are made.
    """
    if not isinstance(value, str) or not value.strip():
        raise ReferenceResolutionError(
            "nationality: Enter a country code or name."
        )

    value = value.strip()

    country_names = {
        code: str(name)
        for code, name in countries
    }

    if value.upper() in country_names:
        return value.upper()

    matches = [
        code
        for code, name in country_names.items()
        if name.casefold() == value.casefold()
    ]

    if len(matches) != 1:
        raise ReferenceResolutionError(
            "nationality: Use a recognized country name "
            "or ISO two-letter country code."
        )

    return matches[0]


def _resolve_student_campus(data):
    campus_code = data.pop("campus_code", None)
    university_code = data.pop("university_code", None)

    if not _has_value(campus_code):
        if _has_value(university_code):
            raise ReferenceResolutionError(
                "university_code: Supply a campus code "
                "with the university scope."
            )

        return

    if _has_value(data.get("campus_id")):
        raise ReferenceResolutionError(
            "campus_code: Supply a campus code or campus ID, "
            "not both."
        )

    queryset = Campus.objects.filter(
        code=_code(campus_code, "campus_code"),
    ).select_related("university")

    if _has_value(university_code):
        university = _resolve_university(university_code)

        queryset = queryset.filter(
            university=university,
        )

    campus = _get_unique(
        queryset,
        "campus_code",
    )

    if not campus.is_active or not campus.university.is_active:
        raise ReferenceResolutionError(
            "campus_code: The campus or its university is inactive."
        )

    data["campus_id"] = campus.pk


def _resolve_staff_building(data):
    building_code = data.pop("building_code", None)
    campus_code = data.pop("campus_code", None)
    university_code = data.pop("university_code", None)

    if not _has_value(building_code):
        if (
            _has_value(campus_code)
            or _has_value(university_code)
        ):
            raise ReferenceResolutionError(
                "building_code: Supply a building code "
                "with its institutional scope."
            )

        return

    if _has_value(data.get("building_id")):
        raise ReferenceResolutionError(
            "building_code: Supply a building code or building ID, "
            "not both."
        )

    queryset = Building.objects.filter(
        code=_code(building_code, "building_code"),
    ).select_related(
        "campus",
        "campus__university",
    )

    if _has_value(campus_code):
        queryset = queryset.filter(
            campus__code=_code(
                campus_code,
                "campus_code",
            ),
        )

    if _has_value(university_code):
        university = _resolve_university(
            university_code,
        )

        queryset = queryset.filter(
            campus__university=university,
        )

    building = _get_unique(
        queryset,
        "building_code",
    )

    if (
        not building.is_active
        or not building.campus.is_active
        or not building.campus.university.is_active
    ):
        raise ReferenceResolutionError(
            "building_code: The building or its parent "
            "institutional reference is inactive."
        )

    data["building_id"] = building.pk


def resolve_row_references(
    kind: str,
    row: ImportRow,
) -> ImportRow:
    """
    Convert supported institutional codes into legacy form inputs.

    Resolution performs database reads only. The eventual domain
    operations must revalidate and lock their references before writes.
    """
    kind = normalize_kind(kind)

    if row.error:
        return row

    data = row.values.copy()
    errors = []

    gender = data.pop("gender", None)

    if _has_value(gender):
        try:
            if _has_value(data.get("gender_id")):
                raise ReferenceResolutionError(
                    "gender: Supply a gender code or gender ID, "
                    "not both."
                )

            data["gender_id"] = (
                _resolve_gender(gender).pk
            )

        except ReferenceResolutionError as exc:
            errors.append(str(exc))

    if kind == "students":
        if _has_value(data.get("nationality")):
            try:
                data["nationality"] = _resolve_nationality(
                    data["nationality"],
                )

            except ReferenceResolutionError as exc:
                errors.append(str(exc))

        try:
            _resolve_student_campus(data)

        except ReferenceResolutionError as exc:
            errors.append(str(exc))

    else:
        try:
            _resolve_staff_building(data)

        except ReferenceResolutionError as exc:
            errors.append(str(exc))

    if errors:
        # Preserve the original mapped values for correction.
        # A rejected row must never proceed to domain execution.
        return replace(
            row,
            error=" ".join(errors),
        )

    return replace(
        row,
        values=data,
    )
