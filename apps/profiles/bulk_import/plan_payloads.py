"""Persistent representations of reviewed institutional import plans."""

import json
import math

from datetime import date, datetime
from uuid import UUID

from django.utils.functional import Promise
from django.views.decorators.debug import sensitive_variables

from apps.core.exceptions import ValidationError

from apps.profiles.bulk_import.payloads import (
    encode_source_values,
)
from apps.profiles.bulk_import.planner import (
    PlannedImportRow,
)


PLAN_SCHEMA_VERSION = 1


@sensitive_variables()
def _json_value(value):
    """
    Normalize planner snapshots into JSON-compatible primitives.

    Institutional model instances and arbitrary Python objects are
    not permitted in persistent execution plans.
    """
    if value is None:
        return None

    if isinstance(value, (str, bool, int)):
        return value

    if isinstance(value, float) and math.isfinite(value):
        return value

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, Promise):
        return str(value)

    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise ValidationError(
                "Import plan keys must contain text."
            )

        return {
            key: _json_value(item)
            for key, item in value.items()
        }

    if isinstance(value, (tuple, list)):
        return [
            _json_value(item)
            for item in value
        ]

    raise ValidationError(
        "The import plan contains an unsupported value."
    )


@sensitive_variables()
def _serialize_profile_plan(plan):
    """Preserve reviewed personal corrections and their preconditions."""
    if plan is None:
        return None

    return {
        "kind": plan.kind,
        "row_number": plan.row_number,
        "identifier": plan.identifier,
        "profile_pk": _json_value(plan.profile_pk),
        "expected_state": plan.expected_state,
        "source_values": encode_source_values(
            plan.source_values,
        ),
        "changes": _json_value(plan.changes),
    }


@sensitive_variables()
def _serialize_academic_plan(plan):
    """Preserve reviewed academic operations and reference snapshots."""
    if plan is None:
        return None

    return {
        "row_number": plan.row_number,
        "identifier": plan.identifier,
        "student_pk": _json_value(plan.student_pk),
        "academic_year_pk": _json_value(
            plan.academic_year_pk,
        ),
        "enrollment_action": plan.enrollment_action,
        "campus_action": plan.campus_action,
        "progression_source_pk": _json_value(
            plan.progression_source_pk,
        ),
        "enrollment_values": _json_value(
            plan.enrollment_values,
        ),
        "campus_values": _json_value(
            plan.campus_values,
        ),
        "source_values": encode_source_values(
            plan.source_values,
        ),
        "expected_state": _json_value(
            plan.expected_state,
        ),
    }


def _serialize_readiness(readiness):
    """Preserve the reviewed accommodation readiness assessment."""
    if readiness is None:
        return None

    return {
        "ready": readiness.ready,
        "blockers": _json_value(readiness.blockers),
    }


@sensitive_variables()
def serialize_reviewed_plan(
    plan: PlannedImportRow,
    *,
    revision: int,
) -> dict:
    """
    Serialize a valid row for later transactional execution.

    Invalid rows must never receive executable plans. The stored
    revision identifies the exact preview the administrator reviews.
    """
    if not isinstance(plan, PlannedImportRow):
        raise ValidationError(
            "A classified import row is required."
        )

    if not plan.is_valid:
        raise ValidationError(
            "Invalid import rows cannot become execution plans."
        )

    if type(revision) is not int or revision < 1:
        raise ValidationError(
            "The import preview revision is invalid."
        )

    payload = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "revision": revision,
        "row_number": plan.number,
        "identifier": plan.identifier,
        "action": plan.action,
        "source_values": encode_source_values(
            plan.source_values,
        ),
        "creation_values": encode_source_values(
            plan.creation_values,
        ),
        "creation_state": _json_value(
            plan.creation_state,
        ),
        "profile_plan": _serialize_profile_plan(
            plan.profile_plan,
        ),
        "academic_plan": _serialize_academic_plan(
            plan.academic_plan,
        ),
        "readiness": _serialize_readiness(
            plan.readiness,
        ),
        "readiness_state": _json_value(
            plan.readiness_state,
        ),
        "credential_expected": plan.credential_expected,
        "warnings": _json_value(plan.warnings),
    }
    if plan.reference_context is not None:
        payload["reference_context"] = _json_value(plan.reference_context)
    if plan.academic_reference_plan is not None:
        payload["academic_reference_plan"] = _json_value(plan.academic_reference_plan)
    return payload


@sensitive_variables()
def canonical_plan_json(payload: dict) -> str:
    """
    Produce deterministic JSON for reviewed-plan comparisons.

    Dictionary ordering must not cause two equivalent plans to
    appear different after a PostgreSQL JSON round trip.
    """
    if not isinstance(payload, dict):
        raise ValidationError(
            "The stored import plan is invalid."
        )

    return json.dumps(
        _json_value(payload),
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
        allow_nan=False,
    )


@sensitive_variables()
def matches_reviewed_plan(
    stored_plan: dict,
    current_plan: PlannedImportRow,
    *,
    revision: int,
) -> bool:
    """
    Determine whether a freshly calculated plan matches the preview.

    This comparison is not authorization and does not acquire
    institutional locks. The future executor must perform it inside
    the appropriate transactional execution context.
    """
    if not isinstance(stored_plan, dict):
        return False

    if (
        stored_plan.get("schema_version") != PLAN_SCHEMA_VERSION
        or stored_plan.get("revision") != revision
        or not current_plan.is_valid
    ):
        return False

    current_payload = serialize_reviewed_plan(
        current_plan,
        revision=revision,
    )

    return (
        canonical_plan_json(stored_plan)
        == canonical_plan_json(current_payload)
    )
