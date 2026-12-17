"""Preview and execute create-only imports for the global academic catalog."""

from collections import Counter
from dataclasses import dataclass, replace

from django import forms
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.crypto import constant_time_compare, salted_hmac

from apps.core.db.locking import lock_rows
from apps.core.exceptions import ConflictError, PermissionDenied, ValidationError
from apps.core.policies import AcademicPolicy
from apps.core.policies.actor import current_actor
from apps.profiles.academic_catalog.degree_service import DegreeService
from apps.profiles.academic_catalog.department_service import DepartmentService
from apps.profiles.academic_catalog.major_service import MajorService
from apps.profiles.academic_catalog.program_service import ProgramService
from apps.profiles.bulk_import.limits import DEFAULT_IMPORT_LIMITS
from apps.profiles.bulk_import.payloads import decode_source_values, encode_source_values
from apps.profiles.bulk_import.plan_payloads import canonical_plan_json
from apps.profiles.bulk_import.tabular import ImportRow, map_source_rows, read_import_content
from apps.profiles.models import AcademicYear, Degree, Department, Major, Program
from apps.profiles.student.services.academic_year_service import AcademicYearService


CATALOG_LIMITS = replace(DEFAULT_IMPORT_LIMITS, max_rows=250)
REVIEW_SALT = "profiles.catalog-import.v1"


@dataclass(frozen=True)
class Catalog:
    label: str
    model: type
    service: type
    columns: tuple
    route: str
    dependencies: tuple = ()


CATALOGS = {
    "academic-years": Catalog("Academic years", AcademicYear, AcademicYearService,
                             ("name", "start_date", "end_date"), "academic-year-list"),
    "departments": Catalog("Departments", Department, DepartmentService,
                           ("code", "name"), "department-list"),
    "degrees": Catalog("Degrees", Degree, DegreeService,
                       ("code", "name", "academic_level", "duration_years"), "degree-list"),
    "majors": Catalog("Majors", Major, MajorService,
                      ("code", "name", "department_code"), "major-list", (("department", Department),)),
    "programs": Catalog("Programs", Program, ProgramService,
                        ("code", "name", "program_type", "instruction_language", "degree_code", "major_code"),
                        "program-list", (("degree", Degree), ("major", Major))),
}


@dataclass(frozen=True)
class CatalogRow:
    number: int
    key: str
    action: str
    detail: str = ""
    values: dict | None = None
    evidence: tuple = ()


def parse_catalog_upload(upload, catalog):
    content = upload.read(CATALOG_LIMITS.max_file_bytes + 1)
    source = read_import_content(content, upload.name, limits=CATALOG_LIMITS)
    columns = set(catalog.columns)
    if set(source.headers) != columns:
        raise ValidationError("Use the column headers from the selected catalog template.")
    return map_source_rows(
        source, mapping={name: name for name in columns}, columns=columns, required=columns,
    )


def _require_admin(actor, *, lock=False):
    fresh = current_actor(actor, lock=lock)
    if not AcademicPolicy.can_manage_academic_catalog(fresh):
        raise PermissionDenied("You do not have permission to import academic catalogs.")
    return fresh


def _record_evidence(record):
    return record._meta.label, record.pk, record.updated_at, record.is_active


def _resolve_dependencies(catalog, raw, values):
    dependencies = []
    for field, model in catalog.dependencies:
        label = str(raw.get(f"{field}_code") or "").strip()
        if not label:
            values[field] = None
            continue
        matches = list(model.objects.filter(code__iexact=label)[:2])
        if len(matches) != 1:
            raise ValidationError(f"Select an unambiguous existing {field} code.")
        values[field] = matches[0]
        dependencies.append(matches[0])
        if model is Major:
            dependencies.append(matches[0].department)
    return dependencies


def _plan_row(catalog, row, key, duplicate):
    if row.error or duplicate:
        return CatalogRow(row.number, key, "INVALID", row.error or "This key appears more than once.")
    try:
        values = {}
        for column in catalog.columns:
            if column in {f"{field}_code" for field, _ in catalog.dependencies}:
                continue
            field = catalog.model._meta.get_field(column)
            form_field = field.formfield()
            if isinstance(form_field, forms.DateField):
                form_field.input_formats = ("%Y-%m-%d",)
            values[column] = form_field.clean(row.values.get(column))
        dependencies = _resolve_dependencies(catalog, row.values, values)
        candidate = catalog.model(**values)
        existing = list(catalog.model.objects.filter(**{f"{catalog.columns[0]}__iexact": key})[:2])
        if len(existing) > 1:
            return CatalogRow(row.number, key, "CONFLICT", "Multiple existing records match this key.")
        evidence = tuple(_record_evidence(record) for record in (*dependencies, *existing))
        if existing:
            if all(getattr(existing[0], field) == value for field, value in values.items()):
                return CatalogRow(row.number, key, "SKIP", "An identical record exists.", values, evidence)
            return CatalogRow(row.number, key, "CONFLICT", "An existing record has different values.")
        if any(not record.is_active for record in dependencies):
            raise ValidationError("Referenced catalog records must be active for creation.")
        candidate.full_clean(validate_unique=False)
        return CatalogRow(row.number, key, "CREATE", values=values, evidence=evidence)
    except DjangoValidationError as exc:
        return CatalogRow(row.number, key, "INVALID", " ".join(exc.messages))
    except ValidationError as exc:
        return CatalogRow(row.number, key, "INVALID", str(exc.message))


def _plan(catalog, rows):
    keys = [str(row.values.get(catalog.columns[0]) or "").strip() for row in rows]
    counts = Counter(key.casefold() for key in keys if key)
    plan = [
        _plan_row(catalog, row, key, counts[key.casefold()] > 1)
        for row, key in zip(rows, keys, strict=True)
    ]
    if catalog.model is Major:
        majors = Counter(
            (row.values["department"].pk, row.values["name"])
            for row in plan if row.action == "CREATE"
        )
        plan = [
            replace(row, action="INVALID", detail="This major name repeats within the department.", values=None)
            if row.action == "CREATE" and majors[(row.values["department"].pk, row.values["name"])] > 1
            else row
            for row in plan
        ]
    return plan


def _digest(plan):
    evidence = [(row.number, row.key, row.action, row.evidence) for row in plan]
    return salted_hmac(REVIEW_SALT, canonical_plan_json({"rows": evidence}), algorithm="sha256").hexdigest()


def preview_catalog_import(*, actor, kind, rows):
    actor = _require_admin(actor)
    plan = _plan(CATALOGS[kind], rows)
    token = None
    if any(row.action == "CREATE" for row in plan) and all(row.action in {"CREATE", "SKIP"} for row in plan):
        token = signing.dumps({
            "actor": str(actor.pk),
            "kind": kind,
            "rows": [(row.number, encode_source_values(row.values)) for row in rows],
            "evidence": _digest(plan),
        }, salt=REVIEW_SALT, compress=True)
    return plan, token


@transaction.atomic
def execute_catalog_import(*, actor, kind, token):
    actor = _require_admin(actor, lock=True)
    try:
        reviewed = signing.loads(token, salt=REVIEW_SALT, max_age=1800)
    except signing.BadSignature as exc:
        raise ValidationError("The catalog review is invalid or expired. Upload the file again.") from exc
    if reviewed["actor"] != str(actor.pk) or reviewed["kind"] != kind:
        raise PermissionDenied("This catalog review belongs to a different administrator or catalog.")
    rows = [ImportRow(number, decode_source_values(values)) for number, values in reviewed["rows"]]
    catalog = CATALOGS[kind]
    plan = _plan(catalog, rows)
    if not constant_time_compare(_digest(plan), reviewed["evidence"]):
        raise ConflictError("The catalog changed after preview. Upload the file again.")

    # Catalog writers acquire parent locks before dependent records.
    for model in (AcademicYear, Department, Degree, Major, Program):
        pks = {
            pk for row in plan for label, pk, _, _ in row.evidence if label == model._meta.label
        }
        try:
            lock_rows(model, pks, mode="shared")
        except model.DoesNotExist as exc:
            raise ConflictError("The catalog changed after preview. Upload the file again.") from exc
    plan = _plan(catalog, rows)
    if not constant_time_compare(_digest(plan), reviewed["evidence"]):
        raise ConflictError("The catalog changed after preview. Upload the file again.")

    creates = sorted((row for row in plan if row.action == "CREATE"), key=lambda row: row.key)
    for row in creates:
        catalog.service.create(actor=actor, **row.values)
    return len(creates)
