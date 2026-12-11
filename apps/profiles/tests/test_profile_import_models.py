
"""Database integrity tests for persistent profile import records."""

from datetime import date, datetime, timezone

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.models import User
from apps.profiles.bulk_import.models import (
    ImportBatch,
    ImportBatchRow,
)


class ProfileImportModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="import-model-admin@example.com",
            password="ImportModelPassword123!",
            date_of_birth=date(1980, 1, 1),
        )

    def create_batch(self, **overrides):
        """Create a valid student import batch for model tests."""
        data = {
            "created_by": self.admin,
            "kind": ImportBatch.Kind.STUDENTS,
        }
        data.update(overrides)

        return ImportBatch.objects.create(**data)

    def test_models_are_registered_with_profiles_application(self):
        self.assertIs(
            apps.get_model("profiles", "ImportBatch"),
            ImportBatch,
        )

        self.assertIs(
            apps.get_model("profiles", "ImportBatchRow"),
            ImportBatchRow,
        )

    def test_batch_uses_uuid_and_expected_defaults(self):
        batch = self.create_batch()

        self.assertEqual(batch.status, ImportBatch.Status.DRAFT)

        self.assertEqual(
            batch.operation_mode,
            ImportBatch.OperationMode.CREATE_ONLY,
        )

        self.assertEqual(batch.total_rows, 0)
        self.assertEqual(batch.valid_rows, 0)
        self.assertEqual(batch.invalid_rows, 0)

        self.assertIsNotNone(batch.pk)

        self.assertEqual(
            batch.schema_version,
            1,
        )

        self.assertEqual(
            batch.preview_revision,
            1,
        )

    def test_batch_counters_cannot_exceed_total_rows(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_batch(
                    total_rows=2,
                    valid_rows=2,
                    invalid_rows=1,
                )

    def test_batch_outcomes_cannot_exceed_valid_rows(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_batch(
                    total_rows=3,
                    valid_rows=2,
                    created_rows=2,
                    failed_rows=1,
                )

    def test_confirmation_requires_matching_preview_revision(self):
        batch = self.create_batch()

        batch.confirmed_by = self.admin
        batch.confirmed_at = datetime.now(timezone.utc)
        batch.confirmed_revision = batch.preview_revision + 1

        with self.assertRaises(ValidationError):
            batch.full_clean()

    def test_processing_requires_administrator_confirmation(self):
        batch = self.create_batch(
            status=ImportBatch.Status.PROCESSING,
        )

        with self.assertRaises(ValidationError):
            batch.full_clean()

    def test_import_row_has_expected_defaults(self):
        batch = self.create_batch()

        row = ImportBatchRow.objects.create(
            batch=batch,
            row_number=2,
            institutional_id="000001",
        )

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.PENDING,
        )

        self.assertEqual(row.input_data, {})
        self.assertEqual(row.validation_errors, {})
        self.assertEqual(row.warnings, [])

    def test_source_row_numbers_are_unique_within_batch(self):
        batch = self.create_batch()

        ImportBatchRow.objects.create(
            batch=batch,
            row_number=2,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImportBatchRow.objects.create(
                    batch=batch,
                    row_number=2,
                )

    def test_import_row_rejects_invalid_source_row_number(self):
        batch = self.create_batch()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImportBatchRow.objects.create(
                    batch=batch,
                    row_number=1,
                )

    def test_student_batch_cannot_reference_staff_profile(self):
        batch = self.create_batch()

        row = ImportBatchRow(
            batch=batch,
            row_number=2,
            staff_id=100,
        )

        with self.assertRaises(ValidationError):
            row.clean()

    def test_staff_batch_cannot_reference_student_profile(self):
        batch = self.create_batch(
            kind=ImportBatch.Kind.STAFF,
        )

        row = ImportBatchRow(
            batch=batch,
            row_number=2,
            student_id=100,
        )

        with self.assertRaises(ValidationError):
            row.clean()

    def test_row_cannot_reference_both_profile_types(self):
        batch = self.create_batch()

        row = ImportBatchRow(
            batch=batch,
            row_number=2,
            student_id=100,
            staff_id=200,
        )

        with self.assertRaises(ValidationError):
            row.clean()

    def test_row_payload_supports_excel_date_values(self):
        batch = self.create_batch()

        row = ImportBatchRow.objects.create(
            batch=batch,
            row_number=2,
            input_data={
                "date_of_birth": date(2003, 4, 8),
                "arrival": datetime(
                    2026, 9, 1, 9, 30,
                    tzinfo=timezone.utc,
                ),
            },
        )

        row.refresh_from_db()

        self.assertEqual(
            row.input_data["date_of_birth"],
            "2003-04-08",
        )

        self.assertIn(
            "2026-09-01T09:30:00",
            row.input_data["arrival"],
        )

    def test_cleared_payload_must_not_contain_personal_data(self):
        batch = self.create_batch()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImportBatchRow.objects.create(
                    batch=batch,
                    row_number=2,
                    input_data={
                        "first_name": "Private Student",
                    },
                    payload_cleared_at=datetime.now(timezone.utc),
                )

    def test_batch_cannot_be_deleted_while_rows_exist(self):
        batch = self.create_batch()

        ImportBatchRow.objects.create(
            batch=batch,
            row_number=2,
        )

        with self.assertRaises(ProtectedError):
            batch.delete()

        self.assertTrue(
            ImportBatch.objects.filter(pk=batch.pk).exists(),
        )

    def test_row_string_representation_does_not_expose_personal_data(self):
        batch = self.create_batch()

        row = ImportBatchRow.objects.create(
            batch=batch,
            row_number=2,
            input_data={
                "first_name": "Private Student Name",
            },
        )

        self.assertNotIn(
            "Private Student Name",
            str(row),
        )
