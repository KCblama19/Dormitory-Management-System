"""Orchestrate the persistent institutional import lifecycle."""

import ntpath
import re
from hashlib import sha256

from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.exceptions import (
    ImproperlyConfigured,
    ValidationError as DjangoValidationError,
)
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from apps.core.audit.services import record
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)

from apps.profiles.bulk_import.defaults import (
    validate_batch_defaults,
)
from apps.profiles.bulk_import.limits import (
    DEFAULT_IMPORT_LIMITS,
)
from apps.profiles.bulk_import.models import (
    ImportBatch,
    ImportBatchRow,
)
from apps.profiles.bulk_import.payloads import (
    encode_source_values,
    restore_import_row,
)
from apps.profiles.bulk_import.references import ReferenceResolutionError, validate_reference_config
from apps.profiles.bulk_import.schema import (
    allowed_columns,
    normalize_kind,
)
from apps.profiles.bulk_import.tabular import (
    ImportSource,
    map_source_rows,
    normalize_header,
)
from apps.profiles.bulk_import.updates import (
    _require_admin,
)
from apps.profiles.bulk_import.plan_payloads import (
    PLAN_SCHEMA_VERSION,
    canonical_plan_json,
    serialize_reviewed_plan,
)
from apps.profiles.bulk_import.planner import (
    plan_import,
)


_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


def _preview_expiry(now):
    """Calculate the retention deadline for an unconfirmed batch."""
    hours = getattr(
        settings,
        "PROFILE_IMPORT_PREVIEW_TTL_HOURS",
        24,
    )

    if (
        isinstance(hours, bool)
        or not isinstance(hours, int)
        or hours <= 0
    ):
        raise ImproperlyConfigured(
            "PROFILE_IMPORT_PREVIEW_TTL_HOURS must be "
            "a positive integer."
        )

    return now + timedelta(hours=hours)


def _safe_filename(filename: str) -> str:
    """
    Retain only a display filename.

    Uploaded filesystem paths and control characters do not belong
    in persistent import metadata.
    """
    filename = ntpath.basename(filename)
    filename = _CONTROL_CHARACTERS.sub("", filename).strip()

    return filename[:255] or "import"


def _history_identifier(value) -> str:
    """
    Preserve valid textual IDs for historical searches.

    Invalid identifiers remain in the temporary source payload for
    validation. Never truncate them into a potentially valid ID.
    """
    if not isinstance(value, str):
        return ""

    value = value.strip()

    if (
        not value
        or len(value) > 10
        or _CONTROL_CHARACTERS.search(value)
    ):
        return ""

    return value



def configuration_digest(batch, *, legacy=False, student_contract=3):
    configuration = {
        "schema": batch.schema_version,
        "kind": batch.kind,
        "mode": batch.operation_mode,
        "purpose": batch.onboarding_purpose,
        "check_in": batch.expected_check_in,
        "defaults": batch.batch_defaults,
        "mapping": batch.column_mapping,
    }
    if batch.kind == ImportBatch.Kind.STUDENTS and not legacy:
        # Older student reviews must be previewed again under this contract.
        configuration["student_reference_contract"] = student_contract
        configuration["reference_config"] = batch.reference_config
    return sha256(canonical_plan_json(configuration).encode()).hexdigest()


class ImportBatchService:
    """
    Manage persistent import operations.

    Batch records contain administrative configuration and history.
    Row records contain temporary source data and, after validation,
    the server-side execution instructions.
    """

    @classmethod
    @sensitive_variables()
    @transaction.atomic
    def create_draft(
        cls,
        *,
        actor,
        kind: str,
        operation_mode: str,
        source: ImportSource,
        mapping: dict,
        defaults: dict | None = None,
        purpose: str = (
            ImportBatch.OnboardingPurpose.IDENTITY_ONLY
        ),
        expected_check_in: date | None = None,
        reference_config: dict | None = None,
    ) -> ImportBatch:
        """
        Persist a parsed and mapped source as an import draft.

        The source must originate from the bounded server-side
        parser. No account, profile, enrollment or campus placement
        is created during this operation.
        """
        actor = _require_admin(actor, lock=True)

        try:
            kind = normalize_kind(kind)

        except (ValueError, AttributeError) as exc:
            raise ValidationError(
                "Select a supported import type."
            ) from exc

        if operation_mode not in ImportBatch.OperationMode.values:
            raise ValidationError(
                "Select a valid import operation mode."
            )

        if purpose not in ImportBatch.OnboardingPurpose.values:
            raise ValidationError(
                "Select a valid onboarding purpose."
            )

        if (
            kind == "staff"
            and purpose
            != ImportBatch.OnboardingPurpose.IDENTITY_ONLY
        ):
            raise ValidationError(
                "Accommodation readiness applies only to students."
            )

        if expected_check_in is not None and (
            isinstance(expected_check_in, datetime)
            or not isinstance(expected_check_in, date)
        ):
            raise ValidationError(
                "Supply a valid expected check-in date."
            )

        if (
            kind == "staff"
            and expected_check_in is not None
        ):
            raise ValidationError(
                "Staff imports do not require a check-in date."
            )

        normalized_defaults = cls._validate_defaults(
            kind=kind,
            operation_mode=operation_mode,
            defaults=defaults,
        )

        reference_config = {} if reference_config is None else reference_config
        try:
            validate_reference_config(kind, reference_config)
        except ReferenceResolutionError as exc:
            raise ValidationError(str(exc)) from exc

        cls._validate_source(source)

        if not isinstance(mapping, dict):
            raise ValidationError(
                "Column mapping must be a field-value mapping."
            )

        identity_field = (
            "student_id"
            if kind == "students"
            else "staff_id"
        )

        # Only the institutional identifier is mandatory at the
        # mapping stage. The planner determines which additional
        # fields are required for each row's intended operation.
        mapped_rows = map_source_rows(
            source,
            mapping=mapping,
            columns=allowed_columns(kind),
            required={identity_field},
        )

        normalized_mapping = {
            field: normalize_header(header)
            for field, header in mapping.items()
        }

        now = timezone.now()

        batch = ImportBatch(
            created_by=actor,
            kind=kind.upper(),
            operation_mode=operation_mode,
            onboarding_purpose=purpose,
            expected_check_in=expected_check_in,
            status=ImportBatch.Status.DRAFT,
            source_filename=_safe_filename(source.filename),
            source_sheet_name=source.sheet_name or "",
            source_format=source.file_format,
            source_sha256=source.sha256,
            source_size_bytes=source.size_bytes,
            column_mapping=normalized_mapping,
            batch_defaults=normalized_defaults,
            reference_config=reference_config,
            total_rows=len(mapped_rows),
            expires_at=_preview_expiry(now),
        )

        try:
            batch.full_clean()

        except DjangoValidationError as exc:
            raise ValidationError(
                exc.message_dict
            ) from exc

        batch.save()

        # Individual source errors do not prevent staging the batch.
        # Preserve them so the planner can classify every source row,
        # including malformed rows with identifiable duplicate IDs.
        persistent_rows = [
            ImportBatchRow(
                batch=batch,
                row_number=row.number,
                institutional_id=_history_identifier(
                    row.values.get(identity_field)
                ),
                input_data=encode_source_values(row.values),
                source_error=row.error,
                status=ImportBatchRow.Status.PENDING,
            )
            for row in mapped_rows
        ]

        ImportBatchRow.objects.bulk_create(
            persistent_rows,
            batch_size=500,
        )

        return batch

    @staticmethod
    def _lock_owned_batch(*, actor, batch_id) -> ImportBatch:
        """
        Retrieve an import batch under an exclusive database row lock.

        Administrative authority must already have been refreshed.
        Actionable import payloads are restricted to their creator,
        including when another global administrator knows the batch ID.
        """
        try:
            batch = (
                ImportBatch.objects
                .select_for_update()
                .get(pk=batch_id)
            )

        except (
            ImportBatch.DoesNotExist,
            DjangoValidationError,
            ValueError,
            TypeError,
        ) as exc:
            raise NotFoundError(
                "The requested import batch was not found."
            ) from exc

        if batch.created_by_id != actor.pk:
            raise PermissionDenied(
                "Only the administrator who created this import "
                "may modify its preview."
            )

        return batch

    @staticmethod
    def _validate_preview_request(
        *,
        batch,
        expected_revision,
    ) -> None:
        """Reject expired, stale or immutable import previews."""
        if (
            type(expected_revision) is not int
            or expected_revision != batch.preview_revision
        ):
            raise ConflictError(
                "The import preview has changed. "
                "Reload the batch before continuing."
            )

        allowed_statuses = {
            ImportBatch.Status.DRAFT,
            ImportBatch.Status.AWAITING_CONFIRMATION,
            ImportBatch.Status.VALIDATION_FAILED,
        }

        if batch.status not in allowed_statuses:
            raise ConflictError(
                "The import cannot be validated in its current state."
            )

        if (
            batch.confirmed_by_id is not None
            or batch.confirmed_at is not None
            or batch.confirmed_revision is not None
            or batch.processed_rows != 0
        ):
            raise ConflictError(
                "A confirmed or processed import cannot be revalidated."
            )

        if (
            batch.expires_at is None
            or batch.expires_at <= timezone.now()
        ):
            raise ConflictError(
                "The import preview has expired. "
                "Create a new import using the source file."
            )

        if batch.schema_version != 1:
            raise ValidationError(
                "The stored import schema is no longer supported."
            )

    @staticmethod
    def _validate_defaults(
        *,
        kind,
        operation_mode,
        defaults,
    ) -> dict:
        """Validate creation defaults using the existing contract."""
        defaults = {} if defaults is None else defaults

        try:
            normalized = validate_batch_defaults(
                kind,
                defaults,
            )

        except DjangoValidationError as exc:
            errors = (
                exc.message_dict
                if hasattr(exc, "error_dict")
                else exc.messages
            )

            raise ValidationError(errors) from exc

        if (
            operation_mode
            == ImportBatch.OperationMode.UPDATE_ONLY
            and normalized
        ):
            raise ValidationError(
                "Update-only imports cannot use creation defaults."
            )

        return normalized

    @classmethod
    @sensitive_variables()
    @transaction.atomic
    def validate_batch(
        cls,
        *,
        actor,
        batch_id,
        expected_revision: int,
    ) -> ImportBatch:
        """
        Validate a persistent source and save its reviewed row plans.

        The entire preview is published atomically. An interrupted
        validation cannot leave partially updated plans or counters.

        No institutional records are created or modified here.
        """
        actor = _require_admin(actor, lock=True)

        batch = cls._lock_owned_batch(
            actor=actor,
            batch_id=batch_id,
        )

        cls._validate_preview_request(
            batch=batch,
            expected_revision=expected_revision,
        )

        # Lock rows only after locking their parent batch. All batch
        # lifecycle operations must follow this same ordering.
        stored_rows = list(
            batch.rows
            .select_for_update()
            .order_by("row_number")
        )

        if (
            not stored_rows
            or len(stored_rows) != batch.total_rows
            or len(stored_rows) > DEFAULT_IMPORT_LIMITS.max_rows
        ):
            raise ConflictError(
                "The stored source roster is incomplete or invalid."
            )

        allowed_row_statuses = {
            ImportBatchRow.Status.PENDING,
            ImportBatchRow.Status.VALID,
            ImportBatchRow.Status.INVALID,
        }

        if any(
            row.status not in allowed_row_statuses
            or row.processed_at is not None
            or row.payload_cleared_at is not None
            for row in stored_rows
        ):
            raise ConflictError(
                "One or more source rows can no longer be validated."
            )

        # Reconstruct the original source types and parsing errors
        # before invoking the institutional planner.
        source_rows = [
            restore_import_row(row)
            for row in stored_rows
        ]

        next_revision = batch.preview_revision + 1

        batch.status = ImportBatch.Status.VALIDATING

        batch.save(
            update_fields=[
                "status",
                "updated_at",
            ],
        )

        try:
            # The planner is read-only. A nested savepoint additionally
            # isolates any database changes if expected validation fails.
            with transaction.atomic():
                plan = plan_import(
                    actor=actor,
                    kind=batch.kind,
                    operation_mode=batch.operation_mode,
                    rows=source_rows,
                    defaults=batch.batch_defaults,
                    purpose=batch.onboarding_purpose,
                    reference_config=batch.reference_config,
                    expected_check_in=batch.expected_check_in,
                )

        except (ValidationError, DjangoValidationError):
            # Batch-level configuration failures invalidate the
            # previous preview. Do not expose arbitrary exception text,
            # which may contain private values.
            return cls._record_validation_failure(
                batch=batch,
                stored_rows=stored_rows,
                revision=next_revision,
            )

        if batch.expires_at <= timezone.now():
            # Do not publish a preview that expired during validation.
            # Raising here restores the previously committed batch state.
            raise ConflictError(
                "The import expired during validation."
            )

        planned_rows = {
            row.number: row
            for row in plan.rows
        }

        if (
            len(plan.rows) != len(stored_rows)
            or len(planned_rows) != len(stored_rows)
            or set(planned_rows) != {
                row.row_number
                for row in stored_rows
            }
        ):
            raise ConflictError(
                "The planner returned inconsistent source row results."
            )

        if (
            plan.kind != normalize_kind(batch.kind)
            or plan.operation_mode != batch.operation_mode
            or plan.purpose != batch.onboarding_purpose
            or plan.expected_check_in != batch.expected_check_in
        ):
            raise ConflictError(
                "The planner returned an unexpected batch configuration."
            )

        now = timezone.now()

        for row in stored_rows:
            planned = planned_rows[row.row_number]

            row.institutional_id = _history_identifier(
                planned.identifier,
            )

            row.validation_errors = planned.errors
            row.warnings = planned.warnings
            row.result_message = ""
            row.updated_at = now

            if planned.is_valid:
                row.status = ImportBatchRow.Status.VALID
                row.planned_action = planned.action

                row.plan_data = serialize_reviewed_plan(
                    planned,
                    revision=next_revision,
                )

            else:
                # Invalid rows are preserved for reporting, but must
                # never retain previously executable instructions.
                row.status = ImportBatchRow.Status.INVALID
                row.planned_action = ""
                row.plan_data = {}

        ImportBatchRow.objects.bulk_update(
            stored_rows,
            fields=[
                "institutional_id",
                "status",
                "planned_action",
                "plan_data",
                "validation_errors",
                "warnings",
                "result_message",
                "updated_at",
            ],
            batch_size=500,
        )

        batch.reviewed_configuration = configuration_digest(batch)
        batch.preview_revision = next_revision
        batch.valid_rows = plan.valid_rows
        batch.invalid_rows = plan.invalid_rows
        batch.validation_completed_at = now

        if plan.valid_rows:
            batch.status = (
                ImportBatch.Status.AWAITING_CONFIRMATION
            )

            batch.failure_message = ""

        else:
            batch.status = ImportBatch.Status.VALIDATION_FAILED

            batch.failure_message = (
                "No source rows are eligible for processing."
            )

        batch.save(
            update_fields=[
                "reviewed_configuration",
                "preview_revision",
                "valid_rows",
                "invalid_rows",
                "validation_completed_at",
                "status",
                "failure_message",
                "updated_at",
            ],
        )

        return batch


    @staticmethod
    @sensitive_variables()
    def _record_validation_failure(
        *,
        batch,
        stored_rows,
        revision,
    ) -> ImportBatch:
        """
        Invalidate a preview when its configuration fails validation.

        This helper runs inside the batch validation transaction.
        Original source data and parsing errors remain available.
        """
        now = timezone.now()

        for row in stored_rows:
            row.status = ImportBatchRow.Status.PENDING
            row.planned_action = ""
            row.plan_data = {}
            row.validation_errors = {}
            row.warnings = []
            row.result_message = ""
            row.updated_at = now

        ImportBatchRow.objects.bulk_update(
            stored_rows,
            fields=[
                "status",
                "planned_action",
                "plan_data",
                "validation_errors",
                "warnings",
                "result_message",
                "updated_at",
            ],
            batch_size=500,
        )

        batch.status = ImportBatch.Status.VALIDATION_FAILED
        batch.reviewed_configuration = ""
        batch.preview_revision = revision
        batch.valid_rows = 0
        batch.invalid_rows = 0
        batch.validation_completed_at = now

        batch.failure_message = (
            "The import configuration could not be validated. "
            "Review the selected defaults and onboarding requirements."
        )

        batch.save(
            update_fields=[
                "status",
                "reviewed_configuration",
                "preview_revision",
                "valid_rows",
                "invalid_rows",
                "validation_completed_at",
                "failure_message",
                "updated_at",
            ],
        )

        return batch

    @classmethod
    @transaction.atomic
    def confirm(cls, *, actor, batch_id, expected_revision, approve_partial=False):
        actor = _require_admin(actor, lock=True)
        batch = cls._lock_owned_batch(actor=actor, batch_id=batch_id)
        cls._validate_preview_request(batch=batch, expected_revision=expected_revision)

        if batch.status != ImportBatch.Status.AWAITING_CONFIRMATION:
            raise ConflictError("Validate the import before confirming.")
        if batch.invalid_rows and approve_partial is not True:
            raise ValidationError("Acknowledge that only valid rows will be processed.")

        if batch.reviewed_configuration != configuration_digest(batch):
            raise ConflictError("The batch configuration changed. Validate it again.")

        valid = invalid = 0
        for row in batch.rows.select_for_update().order_by("row_number"):
            if (
                row.status == ImportBatchRow.Status.INVALID
                and not row.plan_data
                and not row.planned_action
                and not row.processed_at
            ):
                invalid += 1
                continue

            plan = row.plan_data
            if (
                row.status != ImportBatchRow.Status.VALID
                or row.processed_at
                or row.payload_cleared_at
                or not isinstance(plan, dict)
                or plan.get("schema_version") != PLAN_SCHEMA_VERSION
                or plan.get("revision") != expected_revision
                or plan.get("row_number") != row.row_number
                or plan.get("identifier") != row.institutional_id
                or plan.get("action") != row.planned_action
                or row.planned_action not in ImportBatchRow.PlannedAction.values
            ):
                raise ConflictError("The stored preview has changed. Validate it again.")
            valid += 1

        if (
            not valid
            or valid != batch.valid_rows
            or invalid != batch.invalid_rows
            or valid + invalid != batch.total_rows
        ):
            raise ConflictError("The stored preview totals have changed. Validate it again.")

        batch.confirmed_by = actor
        batch.confirmed_at = timezone.now()
        batch.confirmed_revision = expected_revision
        batch.partial_approved = bool(invalid)
        batch.status = ImportBatch.Status.QUEUED
        batch.save()
        record("import.confirmed", batch, actor=actor, context={"count": valid, "error_count": invalid})
        return batch

    @classmethod
    @transaction.atomic
    def cancel(cls, *, actor, batch_id, expected_revision):
        from apps.profiles.bulk_import.retention import purge_payload

        actor = _require_admin(actor, lock=True)
        batch = cls._lock_owned_batch(actor=actor, batch_id=batch_id)
        cls._validate_preview_request(batch=batch, expected_revision=expected_revision)
        batch.status = ImportBatch.Status.CANCELLED
        batch.completed_at = timezone.now()
        purge_payload(batch, batch.completed_at)
        batch.save()
        return batch

    @staticmethod
    def _validate_source(source: ImportSource) -> None:
        """
        Enforce staging boundaries independently of file parsing.

        The parser remains responsible for validating actual file
        contents, archive safety, worksheet cells and headers.
        """
        if not isinstance(source, ImportSource):
            raise ValidationError(
                "A parsed import source is required."
            )

        limits = DEFAULT_IMPORT_LIMITS

        if (
            not source.rows
            or len(source.rows) > limits.max_rows
        ):
            raise ValidationError(
                "The source contains an unsupported number of rows."
            )

        if (
            source.size_bytes <= 0
            or source.size_bytes > limits.max_file_bytes
        ):
            raise ValidationError(
                "The source file exceeds the permitted size "
                "or is empty."
            )

        if (
            not source.headers
            or len(source.headers) > limits.max_columns
        ):
            raise ValidationError(
                "The source contains an invalid number of columns."
            )

        if source.file_format not in ImportBatch.SourceFormat.values:
            raise ValidationError(
                "The source file format is not supported."
            )

        if (
            source.file_format == ImportBatch.SourceFormat.CSV
            and source.sheet_name is not None
        ):
            raise ValidationError(
                "CSV imports cannot reference an Excel worksheet."
            )

        seen = set()

        for row in source.rows:
            number = row.number

            if (
                type(number) is not int
                or number < 2
                or number > limits.max_scan_rows
                or number in seen
            ):
                raise ValidationError(
                    "The source contains invalid or repeated "
                    "row numbers."
                )

            seen.add(number)
