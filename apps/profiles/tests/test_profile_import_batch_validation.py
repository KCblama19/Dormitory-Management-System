"""Integration tests for durable institutional import previews."""

from datetime import date, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User

from apps.core.exceptions import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from apps.core.models.gender_model import Gender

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
from apps.profiles.bulk_import.plan_payloads import (
    PLAN_SCHEMA_VERSION,
    matches_reviewed_plan,
)
from apps.profiles.bulk_import.planner import (
    plan_import,
)
from apps.profiles.bulk_import.tabular import (
    ImportSource,
    SourceRow,
)

from apps.profiles.staff.models.staff_models import Staff

from apps.profiles.student.models.campus_assignment import (
    StudentAssignCampus,
)
from apps.profiles.student.models.enrollment import (
    StudentEnrollment,
)
from apps.profiles.student.models.student_models import Student


class ProfileImportBatchValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="batch-validation@example.com",
            password="BatchValidationPassword123!",
            date_of_birth=date(1980, 1, 1),
        )

        cls.other_admin = User.objects.create_superuser(
            email="other-import-admin@example.com",
            password="OtherImportAdminPassword123!",
            date_of_birth=date(1985, 1, 1),
        )

        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={
                "name": "Male",
            },
        )

        cls.account = User.objects.create_student(
            email="existing-preview@example.com",
            date_of_birth=date(2003, 4, 8),
            password="ExistingPreviewPassword123!",
        )

        cls.student = Student.objects.create(
            user=cls.account,
            student_id="0000000001",
            first_name="Amara",
            last_name="Mensah",
            gender=cls.gender,
            nationality="LR",
        )

    def new_student(self, identifier="0000000002"):
        """Return a valid institutional creation candidate."""
        return {
            "student_id": identifier,
            "first_name": "Sarah",
            "last_name": "Williams",
            "date_of_birth": date(2004, 1, 1),
            "gender": "M",
            "nationality": "GH",
        }

    def stage(self, *values, **options):
        """
        Stage a source roster through the actual mapping service.

        Blank values are retained because mixed rosters may contain
        different required fields for creation and update operations.
        """
        columns = tuple(
            dict.fromkeys(
                key
                for row in values
                for key in row
            )
        )

        source = ImportSource(
            filename="preview.xlsx",
            file_format="XLSX",
            size_bytes=2048,
            sha256="b" * 64,
            sheet_name="Students",
            headers=columns,
            rows=tuple(
                SourceRow(
                    number=number,
                    cells=tuple(
                        row.get(column)
                        for column in columns
                    ),
                )
                for number, row in enumerate(
                    values,
                    start=2,
                )
            ),
        )

        kwargs = {
            "actor": self.admin,
            "kind": ImportBatch.Kind.STUDENTS,
            "operation_mode": (
                ImportBatch.OperationMode.CREATE_AND_UPDATE
            ),
            "source": source,
            "mapping": {
                column: column
                for column in columns
            },
        }

        kwargs.update(options)

        return ImportBatchService.create_draft(
            **kwargs,
        )

    def validate(self, batch, **overrides):
        """Validate the supplied batch using its current revision."""
        kwargs = {
            "actor": self.admin,
            "batch_id": batch.pk,
            "expected_revision": batch.preview_revision,
        }

        kwargs.update(overrides)

        return ImportBatchService.validate_batch(
            **kwargs,
        )

    def test_mixed_roster_persists_reviewed_results(self):
        batch = self.stage(
            self.new_student(),
            {
                "student_id": self.student.student_id,
                "last_name": "Johnson",
            },
            {
                "student_id": "INVALID",
            },
        )

        validated = self.validate(batch)
        validated.refresh_from_db()

        self.assertEqual(
            validated.status,
            ImportBatch.Status.AWAITING_CONFIRMATION,
        )

        self.assertEqual(validated.preview_revision, 2)
        self.assertEqual(validated.total_rows, 3)
        self.assertEqual(validated.valid_rows, 2)
        self.assertEqual(validated.invalid_rows, 1)
        self.assertEqual(validated.processed_rows, 0)

        self.assertIsNotNone(
            validated.validation_completed_at,
        )

        self.assertIsNone(validated.confirmed_at)

        creation = validated.rows.get(row_number=2)
        update = validated.rows.get(row_number=3)
        invalid = validated.rows.get(row_number=4)

        self.assertEqual(
            creation.status,
            ImportBatchRow.Status.VALID,
        )

        self.assertEqual(
            creation.planned_action,
            ImportBatchRow.PlannedAction.CREATE,
        )

        self.assertEqual(
            creation.plan_data["revision"],
            validated.preview_revision,
        )

        self.assertEqual(
            creation.plan_data["schema_version"],
            PLAN_SCHEMA_VERSION,
        )

        self.assertTrue(
            creation.plan_data["credential_expected"],
        )

        self.assertEqual(
            update.planned_action,
            ImportBatchRow.PlannedAction.UPDATE,
        )

        self.assertEqual(
            update.plan_data["profile_plan"]["changes"],
            {
                "last_name": {
                    "before": "Mensah",
                    "after": "Johnson",
                },
            },
        )

        self.assertEqual(
            invalid.status,
            ImportBatchRow.Status.INVALID,
        )

        self.assertTrue(invalid.validation_errors)
        self.assertEqual(invalid.plan_data, {})
        self.assertEqual(invalid.planned_action, "")

    def test_validation_performs_no_institutional_writes(self):
        batch = self.stage(
            self.new_student(),
            {
                "student_id": self.student.student_id,
                "last_name": "Johnson",
            },
        )

        models = (
            User,
            Student,
            Staff,
            StudentEnrollment,
            StudentAssignCampus,
        )

        original_counts = {
            model: model.objects.count()
            for model in models
        }

        original_updated_at = self.student.updated_at

        self.validate(batch)

        for model, count in original_counts.items():
            self.assertEqual(
                model.objects.count(),
                count,
            )

        self.student.refresh_from_db()

        self.assertEqual(
            self.student.last_name,
            "Mensah",
        )

        self.assertEqual(
            self.student.updated_at,
            original_updated_at,
        )

    def test_stored_plan_matches_fresh_planner_result(self):
        batch = self.stage(
            self.new_student(),
        )

        batch = self.validate(batch)

        stored_row = batch.rows.get()

        fresh = plan_import(
            actor=self.admin,
            kind=batch.kind,
            operation_mode=batch.operation_mode,
            rows=[
                restore_import_row(stored_row),
            ],
            defaults=batch.batch_defaults,
            purpose=batch.onboarding_purpose,
            expected_check_in=batch.expected_check_in,
        )

        self.assertTrue(
            matches_reviewed_plan(
                stored_row.plan_data,
                fresh.rows[0],
                revision=batch.preview_revision,
            )
        )

    def test_unchanged_existing_student_becomes_skip_plan(self):
        batch = self.stage({
            "student_id": self.student.student_id,
        })

        batch = self.validate(batch)

        row = batch.rows.get()

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.VALID,
        )

        self.assertEqual(
            row.planned_action,
            ImportBatchRow.PlannedAction.SKIP,
        )

        self.assertFalse(
            row.plan_data["credential_expected"],
        )

    def test_all_invalid_rows_fail_validation(self):
        batch = self.stage({
            "student_id": "INVALID",
        })

        batch = self.validate(batch)

        self.assertEqual(
            batch.status,
            ImportBatch.Status.VALIDATION_FAILED,
        )

        self.assertEqual(batch.valid_rows, 0)
        self.assertEqual(batch.invalid_rows, 1)
        self.assertTrue(batch.failure_message)

        row = batch.rows.get()

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.INVALID,
        )

        self.assertEqual(row.plan_data, {})

    def test_revalidation_advances_revision(self):
        batch = self.stage(
            self.new_student(),
        )

        first = self.validate(batch)
        old_payload = first.rows.get().plan_data

        second = self.validate(first)
        new_payload = second.rows.get().plan_data

        self.assertEqual(first.preview_revision, 2)
        self.assertEqual(second.preview_revision, 3)

        self.assertEqual(
            old_payload["revision"],
            2,
        )

        self.assertEqual(
            new_payload["revision"],
            3,
        )

        self.assertEqual(second.rows.count(), 1)

    def test_stale_revision_cannot_replace_current_preview(self):
        batch = self.stage(
            self.new_student(),
        )

        validated = self.validate(batch)

        original_payload = (
            validated.rows.get().plan_data
        )

        with self.assertRaises(ConflictError):
            self.validate(
                validated,
                expected_revision=1,
            )

        validated.refresh_from_db()

        self.assertEqual(
            validated.preview_revision,
            2,
        )

        self.assertEqual(
            validated.rows.get().plan_data,
            original_payload,
        )

    def test_nonowner_administrator_cannot_validate(self):
        batch = self.stage(
            self.new_student(),
        )

        with self.assertRaises(PermissionDenied):
            self.validate(
                batch,
                actor=self.other_admin,
            )

        batch.refresh_from_db()

        self.assertEqual(
            batch.status,
            ImportBatch.Status.DRAFT,
        )

    def test_revoked_administrator_cannot_validate(self):
        batch = self.stage(
            self.new_student(),
        )

        User.objects.filter(
            pk=self.admin.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.validate(batch)

    def test_expired_batch_cannot_be_validated(self):
        batch = self.stage(
            self.new_student(),
        )

        ImportBatch.objects.filter(
            pk=batch.pk,
        ).update(
            expires_at=(
                timezone.now() - timedelta(seconds=1)
            ),
        )

        with self.assertRaises(ConflictError):
            self.validate(batch)

        batch.refresh_from_db()

        self.assertEqual(batch.preview_revision, 1)

    def test_cancelled_batch_cannot_be_validated(self):
        batch = self.stage(
            self.new_student(),
        )

        ImportBatch.objects.filter(
            pk=batch.pk,
        ).update(
            status=ImportBatch.Status.CANCELLED,
        )

        with self.assertRaises(ConflictError):
            self.validate(batch)

    def test_confirmed_batch_cannot_be_revalidated(self):
        batch = self.stage(
            self.new_student(),
        )

        batch = self.validate(batch)

        ImportBatch.objects.filter(
            pk=batch.pk,
        ).update(
            confirmed_by=self.admin,
            confirmed_at=timezone.now(),
            confirmed_revision=batch.preview_revision,
        )

        with self.assertRaises(ConflictError):
            self.validate(batch)

    def test_original_source_errors_survive_revalidation(self):
        batch = self.stage(
            self.new_student(),
        )

        # Simulate a recoverable error retained by the parser.
        batch.rows.update(
            source_error="Replace spreadsheet formulas with values.",
        )

        batch = self.validate(batch)

        self.assertEqual(batch.invalid_rows, 1)

        batch = self.validate(batch)
        row = batch.rows.get()

        self.assertIn(
            "Replace spreadsheet formulas with values.",
            row.validation_errors["__all__"],
        )

        self.assertEqual(
            row.source_error,
            "Replace spreadsheet formulas with values.",
        )

    def test_duplicate_identifiers_remain_invalid(self):
        batch = self.stage(
            self.new_student(),
            self.new_student(),
        )

        batch = self.validate(batch)

        self.assertEqual(batch.valid_rows, 0)
        self.assertEqual(batch.invalid_rows, 2)

        for row in batch.rows.all():
            self.assertIn(
                "student_id",
                row.validation_errors,
            )

            self.assertEqual(row.plan_data, {})

    def test_revalidation_removes_stale_valid_plan(self):
        candidate = self.new_student()

        batch = self.stage(candidate)
        batch = self.validate(batch)

        self.assertEqual(batch.valid_rows, 1)

        # Introduce an institutional change outside this batch.
        # The existing profile now conflicts with the proposed data.
        account = User.objects.create_student(
            date_of_birth=date(2000, 1, 1),
            password="ConflictingAccountPassword123!",
        )

        Student.objects.create(
            user=account,
            student_id=candidate["student_id"],
            first_name="Different",
            last_name="Student",
            gender=self.gender,
            nationality="LR",
        )

        batch = self.validate(batch)

        row = batch.rows.get()

        self.assertEqual(batch.valid_rows, 0)

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.INVALID,
        )

        self.assertEqual(row.plan_data, {})
        self.assertEqual(row.planned_action, "")

    def test_configuration_failure_invalidates_previous_preview(self):
        batch = self.stage(
            self.new_student(),
        )

        batch = self.validate(batch)

        with patch(
            "apps.profiles.bulk_import.batch_service.plan_import",
            side_effect=ValidationError(
                "Batch configuration is invalid."
            ),
        ):
            batch = self.validate(batch)

        self.assertEqual(
            batch.status,
            ImportBatch.Status.VALIDATION_FAILED,
        )

        self.assertEqual(batch.preview_revision, 3)
        self.assertEqual(batch.valid_rows, 0)
        self.assertEqual(batch.invalid_rows, 0)

        row = batch.rows.get()

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.PENDING,
        )

        self.assertEqual(row.plan_data, {})
        self.assertEqual(row.planned_action, "")

        self.assertEqual(
            restore_import_row(row).values["student_id"],
            "0000000002",
        )

    def test_unexpected_failure_preserves_committed_preview(self):
        batch = self.stage(
            self.new_student(),
        )

        batch = self.validate(batch)

        old_payload = batch.rows.get().plan_data

        with patch(
            "apps.profiles.bulk_import.batch_service.plan_import",
            side_effect=RuntimeError(
                "Simulated unexpected application failure."
            ),
        ):
            with self.assertRaises(RuntimeError):
                self.validate(batch)

        batch.refresh_from_db()

        self.assertEqual(
            batch.status,
            ImportBatch.Status.AWAITING_CONFIRMATION,
        )

        self.assertEqual(batch.preview_revision, 2)

        self.assertEqual(
            batch.rows.get().plan_data,
            old_payload,
        )

    def test_plan_serialization_failure_rolls_back_validation(self):
        batch = self.stage(
            self.new_student(),
        )

        with patch(
            "apps.profiles.bulk_import.batch_service."
            "serialize_reviewed_plan",
            side_effect=ValidationError(
                "Simulated serialization failure."
            ),
        ):
            with self.assertRaises(ValidationError):
                self.validate(batch)

        batch.refresh_from_db()

        self.assertEqual(
            batch.status,
            ImportBatch.Status.DRAFT,
        )

        self.assertEqual(batch.preview_revision, 1)
        self.assertEqual(batch.valid_rows, 0)

        row = batch.rows.get()

        self.assertEqual(
            row.status,
            ImportBatchRow.Status.PENDING,
        )

        self.assertEqual(row.plan_data, {})

    def test_cleared_source_payload_cannot_be_validated(self):
        batch = self.stage(
            self.new_student(),
        )

        batch.rows.update(
            input_data={},
            plan_data={},
            payload_cleared_at=timezone.now(),
        )

        with self.assertRaises(ConflictError):
            self.validate(batch)