"""Orchestrate the persistent institutional import lifecycle."""

import ntpath
import re

from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.exceptions import (
    ImproperlyConfigured,
    ValidationError as DjangoValidationError,
)
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.core.exceptions import ValidationError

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
)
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