
"""Resolve human-readable institutional roster references."""

from dataclasses import replace

from django.core.exceptions import ValidationError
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
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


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


def _by_id(queryset, value, field):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ReferenceResolutionError(f"{field}: Supply a valid institutional ID.")
    try:
        return _get_unique(queryset.filter(pk=value), field)
    except (ValidationError, ValueError, OverflowError) as exc:
        raise ReferenceResolutionError(f"{field}: Supply a valid institutional ID.") from exc


def validate_reference_config(kind, config):
    """Validate the stored batch configuration before reading any roster rows."""
    if not isinstance(config, dict) or set(config) - {"university_id", "campus_aliases", "building_aliases"}:
        raise ReferenceResolutionError("Invalid batch reference configuration.")
    if kind == "staff" and config:
        raise ReferenceResolutionError("Batch reference configuration applies only to student imports.")

    def valid_aliases(aliases):
        return isinstance(aliases, dict) and all(
            isinstance(label, str) and label and label == label.strip().casefold()
            and type(pk) is int and pk > 0
            for label, pk in aliases.items()
        )

    buildings = config.get("building_aliases", {})
    if (
        not valid_aliases(config.get("campus_aliases", {}))
        or not isinstance(buildings, dict)
        or not all(
            isinstance(key, str) and key.isascii() and key.isdecimal() and valid_aliases(aliases)
            for key, aliases in buildings.items()
        )
    ):
        raise ReferenceResolutionError("Invalid batch reference mappings.")
    return get_university_context(config)


def get_university_context(reference_config):
    value = reference_config.get("university_id")
    if value is None:
        return None
    university = _by_id(University.objects.all(), value, "university_context")
    if not university.is_active:
        raise ReferenceResolutionError("university_context: The selected university is inactive.")
    return university


def _student_reference(data, fields, queryset, aliases, *, default=None):
    supplied = [field for field in fields if _has_value(data.get(field))]
    if len(supplied) > 1:
        raise ReferenceResolutionError(
            f"{fields[0]}: Supply a name/code or legacy ID, not both. Use one reference column."
        )

    if supplied:
        field = supplied[0]
        value = data[field]
    elif default is not None:
        field = fields[-1]
        value = default
    else:
        return None

    if field.endswith("_id"):
        return _by_id(queryset, value, field)

    text = _code(value, field)
    alias_id = aliases.get(text.casefold())
    if alias_id is not None:
        return _by_id(queryset, alias_id, field)

    match = Q(code__iexact=text)
    if not field.endswith("_code"):
        match |= Q(name__iexact=text)
    return _get_unique(queryset.filter(match), field)


CAMPUS_REFERENCE_FIELDS = ("campus", "campus_code", "campus_id")
BUILDING_REFERENCE_FIELDS = ("building", "building_code", "building_id")


def student_campus_scope(data, reference_config):
    university = get_university_context(reference_config)
    university_code = data.get("university_code")
    if _has_value(university_code):
        code = _code(university_code, "university_code")
        explicit = _get_unique(University.objects.filter(code__iexact=code), "university_code")
        if university and explicit.pk != university.pk:
            raise ReferenceResolutionError("university_code: The row conflicts with the selected university context.")
        if not explicit.is_active:
            raise ReferenceResolutionError("university_code: The selected university is inactive.")
        university = explicit

    campuses = Campus.objects.select_related("university")
    return campuses.filter(university=university) if university else campuses


def resolve_student_campus(data, reference_config, campuses):
    campus = _student_reference(
        data, CAMPUS_REFERENCE_FIELDS, campuses,
        reference_config.get("campus_aliases", {}),
    )
    if campus and (not campus.is_active or not campus.university.is_active):
        raise ReferenceResolutionError("campus: The campus or its university is inactive.")
    return campus


def resolve_student_building(data, reference_config, campus, default_building=None, *, require_building=False):
    has_building = any(_has_value(data.get(field)) for field in BUILDING_REFERENCE_FIELDS)

    buildings = Building.objects.filter(campus=campus)
    if default_building is not None and not has_building and not buildings.filter(pk=default_building).exists():
        if require_building:
            raise ReferenceResolutionError(
                "building: The default building belongs to another campus. Supply a building on this row."
            )
        default_building = None
    try:
        building = _student_reference(
            data, BUILDING_REFERENCE_FIELDS, buildings,
            reference_config.get("building_aliases", {}).get(str(campus.pk), {}),
            default=default_building,
        )
    except ReferenceResolutionError as exc:
        raise ReferenceResolutionError(f"{exc} Choose a building within the resolved campus.") from exc

    if building and not building.is_active:
        raise ReferenceResolutionError("building: The building is inactive.")
    return building


def _resolve_student_placement(data, reference_config, default_building, *, require_building=False):
    campuses = student_campus_scope(data, reference_config)
    campus = resolve_student_campus(data, reference_config, campuses)
    university_code = data.pop("university_code", None)
    if campus is None:
        if any(_has_value(data.get(field)) for field in BUILDING_REFERENCE_FIELDS) or (
            require_building and default_building is not None
        ):
            raise ReferenceResolutionError("building: Supply a row campus or select a default campus.")
        if _has_value(university_code):
            raise ReferenceResolutionError("university_code: Supply a campus with the row university code.")
        return

    building = resolve_student_building(
        data, reference_config, campus, default_building, require_building=require_building,
    )

    for field in CAMPUS_REFERENCE_FIELDS + BUILDING_REFERENCE_FIELDS:
        data.pop(field, None)
    data["campus_id"] = campus.pk
    if building:
        data["building_id"] = building.pk


def parse_reference_mappings(text, university_id):
    """Bind batch-local source labels to the records named by the administrator."""
    config = {"university_id": university_id} if university_id is not None else {}
    campus_aliases = {}
    building_aliases = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        source, separator, target = (part.strip() for part in line.partition("="))
        campus, scope, label = (part.strip() for part in source.partition("|"))
        if not separator or not campus or not target or (scope and not label):
            raise ReferenceResolutionError(f"Line {number}: Enter a source label and target separated by =.")

        values = {"campus": campus, "building": target} if scope else {"campus": target}
        _resolve_student_placement(values, config, None)
        if scope:
            aliases = building_aliases.setdefault(str(values["campus_id"]), {})
            key, pk = label.casefold(), values["building_id"]
        else:
            aliases = campus_aliases
            key, pk = campus.casefold(), values["campus_id"]
        if key in aliases:
            raise ReferenceResolutionError(f"Line {number}: Each source label can be mapped only once per scope.")
        aliases[key] = pk

    if campus_aliases:
        config["campus_aliases"] = campus_aliases
    if building_aliases:
        config["building_aliases"] = building_aliases
    return config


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
    *,
    reference_config=None,
    default_building=None,
    require_building=False,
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
            _resolve_student_placement(
                data, reference_config or {}, default_building, require_building=require_building,
            )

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
