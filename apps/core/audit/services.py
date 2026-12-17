from datetime import date, datetime
from uuid import UUID

from django.db import connection

from apps.core.models.audit import AuditRecord


# Only these typed fields can enter or leave the ledger as contextual data.
SAFE_FIELDS = frozenset({
    "assignment_id", "destination_assignment_id", "destination_building_id",
    "destination_bed_id", "student_id", "initiator_id",
    "program_id", "year_of_study", "expected_graduation_date", "admission_cohort_id",
    "building_id", "campus_id", "allocation_id", "booking_id", "batch_id",
    "count", "success_count", "error_count", "opens_at", "closes_at",
    "academic_year_id", "floor_count", "room_count", "bed_count", "position", "reason_recorded",
    "approved", "accepted", "is_active", "eligible", "deadline",
})
SAFE_ENUMS = {
    "account_status": {"ACTIVE", "LOCKED", "SUSPENDED", "INACTIVE", "UNCLAIMED", "PENDING"},
    "staff_role": {"BUILDING_MANAGER", "BUILDING_STAFF"},
}


def safe_context(values):
    if not isinstance(values, dict):
        return {}
    allowed = {}
    for field, value in values.items():
        if field in SAFE_ENUMS and (value is None or isinstance(value, str) and value in SAFE_ENUMS[field]):
            allowed[field] = value
        if field not in SAFE_FIELDS:
            continue
        if value is None or isinstance(value, (bool, int, date, UUID)):
            allowed[field] = value
        elif isinstance(value, str):
            try:
                if field.endswith("_id"):
                    allowed[field] = str(UUID(value))
                elif field in {"opens_at", "closes_at"}:
                    allowed[field] = datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
                elif field in {"deadline", "expected_graduation_date"}:
                    allowed[field] = date.fromisoformat(value).isoformat()
            except ValueError:
                continue
    return allowed


def record(event, resource, *, actor, building=None, campus=None, context=None, previous=None, new=None):
    """Add an event at a successful transition, using the operation's authority."""
    if not connection.in_atomic_block:
        raise RuntimeError("Audit events require an enclosing transaction.")
    account_type = actor.account_type if actor is not None else "SYSTEM"
    role = account_type
    if account_type == "STAFF":
        role = getattr(getattr(actor, "staff_profile", None), "role", account_type)
    if role not in {"ADMIN", "STUDENT", "STAFF", "BUILDING_MANAGER", "BUILDING_STAFF", "SYSTEM"}:
        role = account_type
    return AuditRecord.objects.create(
        event=event,
        resource_type=resource._meta.model_name,
        reference=str(resource.pk),
        actor_reference=str(actor.pk) if actor is not None else "",
        actor_name=(actor.get_username() or "") if actor is not None else "",
        actor_role=role,
        building_reference=str(building.pk) if building is not None else "",
        campus_reference=str(building.campus_id) if building is not None else str(campus.pk) if campus is not None else "",
        context={
            "details": safe_context(context),
            "previous": safe_context(previous),
            "new": safe_context(new),
        },
    )
