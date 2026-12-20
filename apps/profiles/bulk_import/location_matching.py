"""Describe unresolved student locations using the importer's reference resolver."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from django import forms

from apps.accommodations.models import Building, Campus
from apps.core.models.gender_model import Gender
from apps.profiles.bulk_import.defaults import apply_creation_defaults
from apps.profiles.bulk_import.references import (
    BUILDING_REFERENCE_FIELDS, CAMPUS_REFERENCE_FIELDS, ReferenceResolutionError,
    _by_id, _has_value, _resolve_gender, _resolve_nationality,
    resolve_student_building, resolve_student_campus, student_campus_scope,
)
from apps.profiles.bulk_import.schema import allowed_columns
from apps.profiles.bulk_import.tabular import map_source_rows
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.building_placement_service import assess_building_compatibility


@dataclass
class ReferenceMatch:
    key: str
    label: str
    campus: Campus | None = None
    rows: int = 0
    unresolved: int = 0
    allowed_ids: set | None = None

    def include_targets(self, ids):
        self.allowed_ids = set(ids) if self.allowed_ids is None else self.allowed_ids & ids


def campus_choice(campus):
    location = ", ".join(part for part in (str(campus.city), str(campus.country.name)) if part)
    return f"{campus.name} ({campus.code}) · {campus.university.name} ({campus.university.code})" + (
        f" · {location}" if location else ""
    )


class LocationMatchForm(forms.Form):
    """Accept a canonical ID only from the choices recomputed for this source."""

    def __init__(self, *args, matches, targets, **kwargs):
        super().__init__(*args, **kwargs)
        self.entries = []
        for index, match in enumerate(matches):
            name = f"location_{index}"
            self.fields[name] = forms.TypedChoiceField(
                choices=[("", "Leave for review"), *(
                    (pk, label) for pk, label in targets.items() if pk in match.allowed_ids
                )],
                coerce=int, required=False,
                label=f"Match {match.label}",
                widget=forms.Select(attrs={"class": "form-select"}),
            )
            self.entries.append((match, self[name]))


def reference_config(configuration, state):
    existing = configuration.get("reference_config", {})
    campus_aliases = {**existing.get("campus_aliases", {}), **state.get("campus", {})}
    building_aliases = {scope: dict(aliases) for scope, aliases in existing.get("building_aliases", {}).items()}
    for compound, pk in state.get("building", {}).items():
        scope, label = compound.split(":", 1)
        building_aliases.setdefault(scope, {})[label] = pk
    result = dict(existing)
    if campus_aliases:
        result["campus_aliases"] = campus_aliases
    if building_aliases:
        result["building_aliases"] = building_aliases
    return result


def _source_label(values, fields):
    supplied = [name for name in fields if _has_value(values.get(name))]
    if len(supplied) == 1 and not supplied[0].endswith("_id"):
        value = values[supplied[0]]
        if isinstance(value, str):
            return value.strip()
    return ""


def inspect_locations(source, mapping, configuration, state, *, stage):
    """Read mapped location values without staging a batch or provisioning records."""
    config = reference_config(configuration, state)
    defaults = configuration["defaults"]
    rows = map_source_rows(source, mapping=mapping, columns=allowed_columns("students"), required={"student_id"})
    identifiers = {row.values.get("student_id") for row in rows if isinstance(row.values.get("student_id"), str)}
    existing = {
        student.student_id: student
        for student in Student.objects.filter(student_id__in={value.strip() for value in identifiers}).select_related("gender")
    }
    campuses = {item.pk: item for item in Campus.objects.active().with_university().filter(
        university__is_active=True,
    ).order_by("name", "code", "pk")}
    buildings = {}
    if stage == "building":
        for building in Building.objects.active().filter(campus_id__in=campuses).order_by("name", "code", "pk"):
            buildings.setdefault(building.campus_id, {})[building.pk] = building

    @lru_cache(maxsize=len(rows) or 1)
    def campus_result(university_code, values):
        values = {**dict(values), "university_code": university_code}
        scope = student_campus_scope(values, config)
        try:
            campus = resolve_student_campus(values, config, scope)
        except ReferenceResolutionError:
            campus = None
        return campus, scope

    @lru_cache(maxsize=len(rows) or 1)
    def building_result(campus, values):
        try:
            return resolve_student_building(dict(values), config, campus)
        except ReferenceResolutionError:
            return None

    @lru_cache(maxsize=len(rows) or 1)
    def demographics(nationality, gender, gender_id):
        return (
            _resolve_nationality(nationality) if _has_value(nationality) else None,
            _resolve_gender(gender) if _has_value(gender) else (
                _by_id(Gender.objects.all(), gender_id, "gender_id") if _has_value(gender_id) else None
            ),
        )

    matches = {}
    recognized = Counter()
    targets = {pk: campus_choice(campus) for pk, campus in campuses.items()} if stage == "campus" else {}
    for row in rows:
        if row.error:
            continue
        values = row.values
        student = existing.get(str(values.get("student_id", "")).strip())
        if student is None and configuration["operation_mode"] != "UPDATE_ONLY":
            values = apply_creation_defaults("students", values, defaults, purpose=configuration["purpose"])
        campus_values = tuple((name, values.get(name)) for name in CAMPUS_REFERENCE_FIELDS)
        try:
            campus, scope = campus_result(values.get("university_code"), campus_values)
        except ReferenceResolutionError:
            continue
        if stage == "campus":
            label = _source_label(values, CAMPUS_REFERENCE_FIELDS)
            if campus:
                recognized[label or "Campus from ID or default", targets[campus.pk]] += 1
            if not label:
                continue
            key = label.casefold()
            match = matches.setdefault(key, ReferenceMatch(key, label))
            ids = {campus.pk} if campus else set(scope.filter(pk__in=campuses).values_list("pk", flat=True))
            resolved = campus
        elif campus:
            label = _source_label(values, BUILDING_REFERENCE_FIELDS)
            if not label:
                continue
            key = f"{campus.pk}:{label.casefold()}"
            match = matches.setdefault(key, ReferenceMatch(key, label, campus))
            resolved = building_result(campus, tuple((name, values.get(name)) for name in BUILDING_REFERENCE_FIELDS))
            available = buildings.get(campus.pk, {})
            targets.update({pk: f"{building.name} ({building.code})" for pk, building in available.items()})
            if resolved:
                ids = {resolved.pk}
                recognized[label, f"{targets[resolved.pk]} · {campus_choice(campus)}"] += 1
            else:
                try:
                    nationality, gender = demographics(*(values.get(name) for name in ("nationality", "gender", "gender_id")))
                except ReferenceResolutionError:
                    nationality, gender = None, None
                if student:
                    nationality = nationality or student.nationality
                    gender = gender or student.gender
                ids = {pk for pk, building in available.items() if not assess_building_compatibility(
                    building=building, campus=campus, nationality=nationality, gender=gender,
                )}
        else:
            continue
        match.rows += 1
        match.unresolved += not resolved
        match.include_targets(ids)

    decided = state.get(stage, {})
    skipped = state.get(f"skipped_{stage}", [])
    pending = [match for key, match in matches.items() if match.unresolved and key not in decided and key not in skipped]
    return pending, targets, recognized
