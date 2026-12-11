"""Tests for persistent import source serialization."""

import json

from datetime import date, datetime, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.core.exceptions import ValidationError
from apps.profiles.bulk_import.payloads import (
    decode_source_values,
    encode_source_values,
    restore_import_row,
)


class ProfileImportPayloadTests(SimpleTestCase):
    def test_json_round_trip_preserves_source_types(self):
        values = {
            "student_id": "000123",
            "date_of_birth": date(2003, 4, 8),
            "campus_arrival_date": datetime(
                2026, 9, 1, 9, 30,
                tzinfo=timezone.utc,
            ),
            "year_of_study": 3,
            "legacy_number": 12.5,
            "boolean_value": True,
            "empty_value": None,
            "first_name": "Jane",
        }

        encoded = encode_source_values(values)

        # Simulate a database JSON serialization round trip.
        stored = json.loads(json.dumps(encoded))

        restored = decode_source_values(stored)

        self.assertEqual(restored, values)

        for name, original in values.items():
            self.assertIs(
                type(restored[name]),
                type(original),
            )

    def test_native_datetime_remains_distinct_from_timestamp_text(self):
        native = datetime(2026, 9, 1, 9, 30)
        textual = native.isoformat()

        restored = decode_source_values(
            encode_source_values({
                "native": native,
                "textual": textual,
            })
        )

        self.assertIsInstance(
            restored["native"],
            datetime,
        )

        self.assertIsInstance(
            restored["textual"],
            str,
        )

    def test_numeric_identifier_is_not_converted_to_text(self):
        restored = decode_source_values(
            encode_source_values({
                "student_id": 123,
            })
        )

        self.assertIs(
            type(restored["student_id"]),
            int,
        )

    def test_leading_zero_identifier_is_preserved(self):
        restored = decode_source_values(
            encode_source_values({
                "student_id": "000123",
            })
        )

        self.assertEqual(
            restored["student_id"],
            "000123",
        )

    def test_nonfinite_numbers_are_rejected(self):
        for value in (
            float("nan"),
            float("inf"),
            float("-inf"),
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    encode_source_values({
                        "year_of_study": value,
                    })

    def test_arbitrary_objects_are_rejected(self):
        with self.assertRaises(ValidationError):
            encode_source_values({
                "first_name": object(),
            })

    def test_unknown_type_marker_is_rejected(self):
        with self.assertRaises(ValidationError):
            decode_source_values({
                "date_of_birth": {
                    "type": "unknown",
                    "value": "2003-04-08",
                },
            })

    def test_invalid_temporal_value_is_rejected(self):
        with self.assertRaises(ValidationError):
            decode_source_values({
                "date_of_birth": {
                    "type": "date",
                    "value": "not-a-date",
                },
            })

    def test_restore_import_row_preserves_source_error(self):
        stored_row = SimpleNamespace(
            row_number=7,
            input_data=encode_source_values({
                "student_id": "000123",
            }),
            source_error="Replace spreadsheet formulas.",
            payload_cleared_at=None,
        )

        restored = restore_import_row(stored_row)

        self.assertEqual(restored.number, 7)

        self.assertEqual(
            restored.values["student_id"],
            "000123",
        )

        self.assertEqual(
            restored.error,
            stored_row.source_error,
        )

    def test_cleared_payload_cannot_be_restored(self):
        stored_row = SimpleNamespace(
            row_number=2,
            input_data={},
            source_error="",
            payload_cleared_at=datetime.now(timezone.utc),
        )

        with self.assertRaises(ValidationError):
            restore_import_row(stored_row)