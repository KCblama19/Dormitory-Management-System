"""Lossless JSON serialization for persistent import source payloads."""

import math

from datetime import date, datetime

from django.views.decorators.debug import sensitive_variables

from apps.core.exceptions import ValidationError
from apps.profiles.bulk_import.tabular import ImportRow


@sensitive_variables()
def _encode_value(value):
    """
    Preserve native spreadsheet date and datetime types.

    Ordinary JSON scalars retain their original types. Temporal values
    receive explicit type markers so that validation after persistence
    behaves the same way as validation against the original spreadsheet.
    """
    if isinstance(value, datetime):
        return {
            "type": "datetime",
            "value": value.isoformat(),
        }

    if isinstance(value, date):
        return {
            "type": "date",
            "value": value.isoformat(),
        }

    if value is None or isinstance(value, (str, bool, int)):
        return value

    if isinstance(value, float) and math.isfinite(value):
        return value

    raise ValidationError(
        "The import contains an unsupported source value."
    )


@sensitive_variables()
def _decode_value(value):
    """Restore a supported value from its persistent representation."""
    if value is None or isinstance(value, (str, bool, int)):
        return value

    if isinstance(value, float) and math.isfinite(value):
        return value

    if not isinstance(value, dict):
        raise ValidationError(
            "The stored import payload has an invalid format."
        )

    if set(value) != {"type", "value"}:
        raise ValidationError(
            "The stored import payload contains an invalid type marker."
        )

    value_type = value["type"]
    encoded = value["value"]

    if not isinstance(encoded, str):
        raise ValidationError(
            "The stored temporal value has an invalid format."
        )

    try:
        if value_type == "date":
            return date.fromisoformat(encoded)

        if value_type == "datetime":
            return datetime.fromisoformat(encoded)

    except ValueError as exc:
        raise ValidationError(
            "The stored temporal value could not be restored."
        ) from exc

    raise ValidationError(
        "The stored import payload uses an unsupported value type."
    )


@sensitive_variables()
def encode_source_values(values: dict) -> dict:
    """Convert mapped source values into JSON-compatible data."""
    if not isinstance(values, dict):
        raise ValidationError(
            "Import source values must be a field-value mapping."
        )

    if any(not isinstance(name, str) for name in values):
        raise ValidationError(
            "Import source field names must be text."
        )

    return {
        name: _encode_value(value)
        for name, value in values.items()
    }


@sensitive_variables()
def decode_source_values(payload: dict) -> dict:
    """Restore mapped source values without implicit type conversion."""
    if not isinstance(payload, dict):
        raise ValidationError(
            "The stored import payload is invalid."
        )

    if any(not isinstance(name, str) for name in payload):
        raise ValidationError(
            "The stored import field names are invalid."
        )

    return {
        name: _decode_value(value)
        for name, value in payload.items()
    }


@sensitive_variables()
def restore_import_row(batch_row) -> ImportRow:
    """
    Reconstruct an ImportRow for internal planning.

    Authorization belongs to the batch service. This helper only
    restores data from an already authorized persistent record.
    """
    if batch_row.payload_cleared_at is not None:
        raise ValidationError(
            "The source payload is no longer available."
        )

    return ImportRow(
        number=batch_row.row_number,
        values=decode_source_values(batch_row.input_data),
        error=batch_row.source_error,
    )