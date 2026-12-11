"""Integration tests for persistent import draft staging."""

from dataclasses import replace
from datetime import date, datetime

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from apps.profiles.bulk_import.batch_service import (
    ImportBatchService,
)
from apps.profiles.bulk_import.models import (
    ImportBatch,
    ImportBatchRow,
)
from apps.profiles.bulk_import.payloads import (
    restore_import_row,
)
from apps.profiles.bulk_import.tabular import (
    ImportFileError,
    ImportSource,
    SourceRow,
)
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.student_models import Student


class ProfileImportStagingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="import-staging@example.com",
            password="ImportStagingPassword123!",
            date_of_birth=date(1980, 1, 1),
        )

    def make_source(self, *, rows=None):
        """Represent a bounded, parsed Excel worksheet."""
        if rows is None:
            rows = (
                SourceRow(
                    number=2,
                    cells=(
                        "000123",
                        "Jane",
                        date(2003, 4, 8),
                        None,
                    ),
                ),
            )

        return ImportSource(
            filename="students.xlsx",
            file_format="XLSX",
            size_bytes=1024,
            sha256="a" * 64,
            sheet_name="Students",
            headers=(
                "student number",
                "given name",
                "dob",
                "arrival",
            ),
            rows=tuple(rows),
        )

    def stage(self, **overrides):
        """Create a draft using the public staging service."""
        data = {
            "actor": self.admin,
            "kind": ImportBatch.Kind.STUDENTS,
            "operation_mode": (
                ImportBatch.OperationMode.CREATE_ONLY
            ),
            "source": self.make_source(),
            "mapping": {
                "student_id": "student number",
                "first_name": "given name",
                "date_of_birth": "dob",
                "campus_arrival_date": "arrival",
            },
        }

        data.update(overrides)

        return ImportBatchService.create_draft(**data)

    def test_draft_persists_source_metadata_and_rows(self):
        batch = self.stage()

        batch.refresh_from_db()

        self.assertEqual(
            batch.status,
            ImportBatch.Status.DRAFT,
        )

        self.assertEqual(batch.created_by, self.admin)
        self.assertEqual(batch.kind, ImportBatch.Kind.STUDENTS)
        self.assertEqual(batch.source_filename, "students.xlsx")
        self.assertEqual(batch.source_sheet_name, "Students")
        self.assertEqual(batch.source_format, "XLSX")
        self.assertEqual(batch.source_sha256, "a" * 64)
        self.assertEqual(batch.source_size_bytes, 1024)
        self.assertEqual(batch.total_rows, 1)
        self.assertEqual(batch.valid_rows, 0)
        self.assertEqual(batch.invalid_rows, 0)
        self.assertEqual(batch.preview_revision, 1)
        self.assertIsNone(batch.confirmed_at)
        self.assertIsNone(batch.confirmed_by)

        row = batch.rows.get()

        self.assertEqual(row.row_number, 2)
        self.assertEqual(row.institutional_id, "000123")

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.PENDING,
        )

        self.assertEqual(row.plan_data, {})

        restored = restore_import_row(row)

        self.assertEqual(
            restored.values["student_id"],
            "000123",
        )

        self.assertEqual(
            restored.values["date_of_birth"],
            date(2003, 4, 8),
        )

    def test_staging_does_not_create_institutional_records(self):
        user_count = User.objects.count()
        student_count = Student.objects.count()
        staff_count = Staff.objects.count()

        self.stage()

        self.assertEqual(
            User.objects.count(),
            user_count,
        )

        self.assertEqual(
            Student.objects.count(),
            student_count,
        )

        self.assertEqual(
            Staff.objects.count(),
            staff_count,
        )

    def test_native_excel_arrival_error_is_preserved(self):
        source = self.make_source(
            rows=(
                SourceRow(
                    number=2,
                    cells=(
                        "000123",
                        "Jane",
                        date(2003, 4, 8),
                        datetime(2026, 9, 1, 9, 30),
                    ),
                ),
            ),
        )

        batch = self.stage(source=source)
        row = batch.rows.get()

        restored = restore_import_row(row)

        self.assertIn(
            "campus_arrival_date",
            restored.error,
        )

        self.assertIsInstance(
            restored.values["campus_arrival_date"],
            datetime,
        )

    def test_source_errors_and_duplicate_ids_remain_available(self):
        source = self.make_source(
            rows=(
                SourceRow(
                    number=2,
                    cells=(
                        "000123",
                        "Jane",
                        date(2003, 4, 8),
                        None,
                    ),
                ),
                SourceRow(
                    number=5,
                    cells=(
                        "000123",
                        None,
                        None,
                        None,
                    ),
                    error="The source row contains invalid data.",
                ),
            ),
        )

        batch = self.stage(source=source)

        self.assertEqual(batch.total_rows, 2)

        self.assertEqual(
            batch.rows.filter(
                institutional_id="000123",
            ).count(),
            2,
        )

        invalid_source = batch.rows.get(row_number=5)

        self.assertEqual(
            invalid_source.source_error,
            "The source row contains invalid data.",
        )

        # Business validation has not yet taken place.
        self.assertEqual(
            invalid_source.status,
            ImportBatchRow.Status.PENDING,
        )

    def test_overlong_identifier_does_not_break_staging(self):
        identifier = "000123456789999"

        source = self.make_source(
            rows=(
                SourceRow(
                    number=2,
                    cells=(
                        identifier,
                        "Jane",
                        date(2003, 4, 8),
                        None,
                    ),
                ),
            ),
        )

        batch = self.stage(source=source)
        row = batch.rows.get()

        self.assertEqual(row.institutional_id, "")

        self.assertEqual(
            restore_import_row(row).values["student_id"],
            identifier,
        )

    def test_missing_identifier_mapping_rejects_batch(self):
        with self.assertRaises(ImportFileError):
            self.stage(
                mapping={
                    "first_name": "given name",
                },
            )

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_update_only_requires_only_identifier_mapping(self):
        batch = self.stage(
            operation_mode=(
                ImportBatch.OperationMode.UPDATE_ONLY
            ),
            mapping={
                "student_id": "student number",
            },
        )

        self.assertEqual(batch.total_rows, 1)

        self.assertEqual(
            restore_import_row(batch.rows.get()).values,
            {"student_id": "000123"},
        )

    def test_update_only_rejects_creation_defaults(self):
        with self.assertRaises(ValidationError):
            self.stage(
                operation_mode=(
                    ImportBatch.OperationMode.UPDATE_ONLY
                ),
                defaults={
                    "admission_status": "PENDING",
                },
            )

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_missing_actor_cannot_stage_import(self):
        with self.assertRaises(PermissionDenied):
            self.stage(actor=None)

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_revoked_administrator_authority_is_rechecked(self):
        User.objects.filter(
            pk=self.admin.pk,
        ).update(is_active=False)

        # The supplied actor instance still has its previous state.
        with self.assertRaises(PermissionDenied):
            self.stage()

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_repeated_source_row_numbers_are_rejected(self):
        row = self.make_source().rows[0]

        source = self.make_source(
            rows=(row, row),
        )

        with self.assertRaises(ValidationError):
            self.stage(source=source)

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_empty_source_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.stage(
                source=self.make_source(rows=()),
            )

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_filesystem_path_is_not_retained(self):
        source = replace(
            self.make_source(),
            filename=r"C:\private\rosters\students.xlsx",
        )

        batch = self.stage(source=source)

        self.assertEqual(
            batch.source_filename,
            "students.xlsx",
        )

    @override_settings(
        PROFILE_IMPORT_PREVIEW_TTL_HOURS=12,
    )
    def test_draft_uses_configured_retention_period(self):
        batch = self.stage()

        remaining = (
            batch.expires_at - batch.created_at
        ).total_seconds()

        self.assertAlmostEqual(
            remaining,
            12 * 60 * 60,
            delta=5,
        )

    def test_invalid_source_metadata_leaves_no_draft(self):
        source = replace(
            self.make_source(),
            sha256="not-a-checksum",
        )

        with self.assertRaises(ValidationError):
            self.stage(source=source)

        self.assertFalse(
            ImportBatch.objects.exists(),
        )

    def test_purged_row_cannot_retain_execution_plan(self):
        batch = self.stage()
        row = batch.rows.get()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImportBatchRow.objects.filter(
                    pk=row.pk,
                ).update(
                    input_data={},
                    plan_data={
                        "action": "CREATE",
                    },
                    payload_cleared_at=timezone.now(),
                )

        row.refresh_from_db()

        self.assertIsNone(row.payload_cleared_at)