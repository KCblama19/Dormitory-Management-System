import re
from datetime import datetime, time, timedelta

from django.contrib.admin.models import LogEntry
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.models.audit import AuditRecord

from .events import EVENTS, RESOURCES
from .forms import ROLES
from .services import safe_context


LEGACY_ACTIONS = {
    1: ("django_admin.added", _("Admin record added")),
    2: ("django_admin.changed", _("Admin record changed")),
    3: ("django_admin.deleted", _("Admin record deleted")),
}
SAFE_REFERENCE = re.compile(r"(?:[0-9]{1,20}|[a-fA-F0-9-]{36})\Z")


def legacy_history():
    # The unrestricted object representation and change message can contain PII.
    return LogEntry.objects.select_related("content_type").only(
        "pk", "action_time", "user_id", "content_type__model", "object_id", "action_flag",
    )


def directory(filters, *, legacy):
    query = filters.get("q")
    if legacy:
        records = legacy_history()
        if any(filters.get(name) for name in ("role", "category", "building", "campus")):
            records = records.none()
        if filters.get("resource"):
            records = records.filter(content_type__model__iexact=filters["resource"])
        if query:
            matches = Q(content_type__model__icontains=query)
            if SAFE_REFERENCE.fullmatch(query):
                matches |= Q(object_id=query)
                if len(query) == 36:
                    from uuid import UUID
                    try:
                        matches |= Q(user_id=UUID(query))
                    except ValueError:
                        pass
            for flag, (event, _) in LEGACY_ACTIONS.items():
                if query.lower() in event:
                    matches |= Q(action_flag=flag)
            records = records.filter(matches)
        date_field = "action_time"
    else:
        records = AuditRecord.objects.defer("context")
        for name, field in (
            ("role", "actor_role"), ("resource", "resource_type"),
            ("building", "building_reference"), ("campus", "campus_reference"),
        ):
            if filters.get(name):
                records = records.filter(**{field: filters[name]})
        if filters.get("category"):
            records = records.filter(event__startswith=filters["category"] + ".")
        if query:
            records = records.filter(
                Q(event__icontains=query) | Q(resource_type__icontains=query)
                | Q(reference__iexact=query) | Q(actor_name__icontains=query)
                | Q(actor_reference__iexact=query)
            )
        date_field = "recorded_at"

    for key, comparison, offset in (("start", "gte", 0), ("end", "lt", 1)):
        day = filters.get(key)
        if day and not (offset and day == day.max):
            boundary = timezone.make_aware(datetime.combine(day + timedelta(days=offset), time.min))
            records = records.filter(**{f"{date_field}__{comparison}": boundary})
    return records.order_by(f"-{date_field}", "-pk")


def present(row, *, legacy=False, detail=False):
    if legacy:
        event, title = LEGACY_ACTIONS.get(row.action_flag, ("django_admin.recorded", _("Admin action recorded")))
        resource = row.content_type.model if row.content_type else ""
        reference = row.object_id if row.object_id and SAFE_REFERENCE.fullmatch(row.object_id) else ""
        return {
            "pk": row.pk, "legacy": True, "event": event, "title": title,
            "resource": RESOURCES.get(resource, _("Administrative record")),
            "reference": reference, "actor_reference": str(row.user_id),
            "recorded_at": row.action_time,
        }

    result = {
        "pk": row.pk, "event": row.event, "title": EVENTS.get(row.event, _("Recorded action")),
        "resource": RESOURCES.get(row.resource_type, _("Domain record")),
        "reference": row.reference, "actor_reference": row.actor_reference,
        "actor_name": row.actor_name, "role": ROLES.get(row.actor_role),
        "recorded_at": row.recorded_at, "campus": row.campus_reference,
        "building": row.building_reference,
    }
    if detail:
        metadata = row.context if isinstance(row.context, dict) else {}
        previous = safe_context(metadata.get("previous"))
        new = safe_context(metadata.get("new"))
        result["changes"] = [
            (field.replace("_", " ").capitalize(), previous.get(field), new.get(field))
            for field in sorted(previous.keys() | new.keys())
        ]
        result["details"] = [
            (field.replace("_", " ").capitalize(), value)
            for field, value in safe_context(metadata.get("details")).items()
        ]
    return result
