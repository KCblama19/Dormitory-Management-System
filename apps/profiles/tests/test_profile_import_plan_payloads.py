"""Tests for reviewed institutional import plan serialization."""

import json

from dataclasses import replace
from datetime import date, datetime, timezone

from django.test import SimpleTestCase

from apps.core.exceptions import ValidationError

from apps.profiles.bulk_import.academic_updates import (
    AcademicUpdatePlan,
)
from apps.profiles.bulk_import.plan_payloads import (
    PLAN_SCHEMA_VERSION,
    canonical_plan_json,
    matches_reviewed_plan,
    serialize_reviewed_plan,
)
from apps.profiles.bulk_import.planner import (
    PlannedImportRow,
)
from apps.profiles.bulk_import.readiness import (
    AccommodationReadiness,
)
from apps.profiles.bulk_import.updates import (
    ProfileUpdatePlan,
)


class ProfileImportPlanPayloadTests(SimpleTestCase):
    def make_creation_plan(self):
        """Represent a reviewed creation candidate."""
        return PlannedImportRow(
            number=2,
            identifier="000123",
            action="CREATE",
            source_values={
                "student_id": "000123",
                "first_name": "Jane",
                "date_of_birth": date(2003, 4, 8),
            },
            creation_values={
                "student_id": "000123",
                "first_name": "Jane",
                "date_of_birth": date(2003, 4, 8),
                "admission_status": "PENDING",
            },
            creation_state={
                "validated_values": {
                    "gender_id": {
                        "pk": "1",
                        "is_active": True,
                    },
                },
                "legacy_account": None,
            },
            readiness=AccommodationReadiness(
                ready=False,
                blockers={
                    "admission_status": [
                        "Admission must be accepted.",
                    ],
                },
            ),
            warnings=[
                "Accommodation prerequisites are incomplete.",
            ],
            credential_expected=True,
        )

    def make_update_plan(self):
        """Represent combined personal and academic changes."""
        profile_plan = ProfileUpdatePlan(
            kind="students",
            row_number=5,
            identifier="000456",
            profile_pk=10,
            expected_state="profile-fingerprint",
            source_values={
                "student_id": "000456",
                "last_name": "Johnson",
            },
            changes={
                "last_name": {
                    "before": "Mensah",
                    "after": "Johnson",
                },
            },
        )

        academic_plan = AcademicUpdatePlan(
            row_number=5,
            identifier="000456",
            student_pk=10,
            academic_year_pk=3,
            enrollment_action="CREATE",
            campus_action="CREATE",
            progression_source_pk=None,
            enrollment_values={
                "program_id": 7,
                "start_date": "2026-09-01",
            },
            campus_values={
                "campus_id": 2,
                "start_date": "2026-09-01",
            },
            source_values={
                "student_id": "000456",
                "program_code": "CS",
                "campus_code": "MAIN",
                "enrollment_start_date": date(2026, 9, 1),
            },
            expected_state={
                "profile": "profile-fingerprint",
                "enrollments": [],
                "placements": [],
            },
        )

        return PlannedImportRow(
            number=5,
            identifier="000456",
            action="UPDATE",
            source_values={
                **profile_plan.source_values,
                **academic_plan.source_values,
            },
            profile_plan=profile_plan,
            academic_plan=academic_plan,
            readiness=AccommodationReadiness(
                ready=True,
            ),
            readiness_state={
                "account_usable": True,
            },
        )

    def test_creation_plan_survives_json_round_trip(self):
        plan = self.make_creation_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        restored = json.loads(json.dumps(payload))

        self.assertEqual(
            restored["schema_version"],
            PLAN_SCHEMA_VERSION,
        )

        self.assertEqual(restored["revision"], 2)
        self.assertEqual(restored["action"], "CREATE")
        self.assertEqual(restored["identifier"], "000123")
        self.assertTrue(restored["credential_expected"])

        self.assertEqual(
            restored["source_values"]["date_of_birth"],
            {
                "type": "date",
                "value": "2003-04-08",
            },
        )

        self.assertTrue(
            matches_reviewed_plan(
                restored,
                plan,
                revision=2,
            )
        )

    def test_combined_update_preserves_both_nested_plans(self):
        plan = self.make_update_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=3,
        )

        self.assertEqual(
            payload["profile_plan"]["changes"],
            plan.profile_plan.changes,
        )

        self.assertEqual(
            payload["academic_plan"]["enrollment_action"],
            "CREATE",
        )

        self.assertEqual(
            payload["academic_plan"]["campus_action"],
            "CREATE",
        )

        self.assertEqual(
            payload["academic_plan"]["expected_state"],
            plan.academic_plan.expected_state,
        )

        self.assertFalse(
            payload["credential_expected"],
        )

        self.assertTrue(
            matches_reviewed_plan(
                json.loads(json.dumps(payload)),
                plan,
                revision=3,
            )
        )

    def test_changed_profile_fingerprint_rejects_match(self):
        plan = self.make_update_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        changed_profile_plan = replace(
            plan.profile_plan,
            expected_state="changed-fingerprint",
        )

        current_plan = replace(
            plan,
            profile_plan=changed_profile_plan,
        )

        self.assertFalse(
            matches_reviewed_plan(
                payload,
                current_plan,
                revision=2,
            )
        )

    def test_changed_reference_snapshot_rejects_match(self):
        plan = self.make_creation_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        current_plan = replace(
            plan,
            creation_state={
                **plan.creation_state,
                "validated_values": {
                    "gender_id": {
                        "pk": "2",
                        "is_active": True,
                    },
                },
            },
        )

        self.assertFalse(
            matches_reviewed_plan(
                payload,
                current_plan,
                revision=2,
            )
        )

    def test_changed_credential_expectation_rejects_match(self):
        plan = self.make_creation_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        self.assertFalse(
            matches_reviewed_plan(
                payload,
                replace(
                    plan,
                    credential_expected=False,
                ),
                revision=2,
            )
        )

    def test_unknown_schema_version_rejects_match(self):
        plan = self.make_creation_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        payload["schema_version"] = 999

        self.assertFalse(
            matches_reviewed_plan(
                payload,
                plan,
                revision=2,
            )
        )

    def test_stale_preview_revision_rejects_match(self):
        plan = self.make_creation_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        self.assertFalse(
            matches_reviewed_plan(
                payload,
                plan,
                revision=3,
            )
        )

    def test_invalid_row_cannot_be_serialized(self):
        invalid = PlannedImportRow(
            number=2,
            identifier="000123",
            errors={
                "first_name": [
                    "A first name is required.",
                ],
            },
        )

        with self.assertRaises(ValidationError):
            serialize_reviewed_plan(
                invalid,
                revision=2,
            )

    def test_dictionary_order_does_not_affect_comparison(self):
        first = {
            "action": "CREATE",
            "reference": {
                "pk": 1,
                "active": True,
            },
        }

        second = {
            "reference": {
                "active": True,
                "pk": 1,
            },
            "action": "CREATE",
        }

        self.assertEqual(
            canonical_plan_json(first),
            canonical_plan_json(second),
        )

    def test_native_date_and_text_are_not_interchangeable(self):
        plan = self.make_creation_plan()

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        changed = replace(
            plan,
            source_values={
                **plan.source_values,
                "date_of_birth": "2003-04-08",
            },
        )

        self.assertFalse(
            matches_reviewed_plan(
                payload,
                changed,
                revision=2,
            )
        )

    def test_datetime_source_preserves_timezone_offset(self):
        timestamp = datetime(
            2026, 9, 1, 9, 30,
            tzinfo=timezone.utc,
        )

        plan = self.make_creation_plan()

        plan = replace(
            plan,
            source_values={
                **plan.source_values,
                "date_of_birth": timestamp,
            },
        )

        payload = serialize_reviewed_plan(
            plan,
            revision=2,
        )

        self.assertEqual(
            payload["source_values"]["date_of_birth"],
            {
                "type": "datetime",
                "value": timestamp.isoformat(),
            },
        )

    def test_arbitrary_snapshot_object_is_rejected(self):
        plan = replace(
            self.make_creation_plan(),
            creation_state={
                "reference": object(),
            },
        )

        with self.assertRaises(ValidationError):
            serialize_reviewed_plan(
                plan,
                revision=2,
            )