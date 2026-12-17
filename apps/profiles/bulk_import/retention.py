"""Remove expired private payloads while retaining batch metadata."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.profiles.bulk_import.models import ImportBatch, ImportCredential, ImportUpload


UNCONFIRMED = (
    ImportBatch.Status.DRAFT,
    ImportBatch.Status.VALIDATING,
    ImportBatch.Status.AWAITING_CONFIRMATION,
    ImportBatch.Status.VALIDATION_FAILED,
)
TERMINAL = (
    ImportBatch.Status.COMPLETED,
    ImportBatch.Status.COMPLETED_WITH_ERRORS,
    ImportBatch.Status.FAILED,
    ImportBatch.Status.CANCELLED,
    ImportBatch.Status.EXPIRED,
)


def report_available(batch, now):
    if batch.status in TERMINAL:
        return (
            batch.completed_at is not None
            and batch.completed_at + timedelta(hours=settings.PROFILE_IMPORT_REPORT_TTL_HOURS) > now
            and batch.status not in (ImportBatch.Status.CANCELLED, ImportBatch.Status.EXPIRED)
        )
    if batch.status in UNCONFIRMED:
        return batch.expires_at is not None and batch.expires_at > now
    return True


def purge_payload(batch, now):
    """The caller holds the batch lock, which also protects its row payload."""
    batch.rows.filter(payload_cleared_at__isnull=True).update(
        input_data={}, plan_data={}, source_error="", validation_errors={}, warnings=[],
        institutional_id="", result_message="", payload_cleared_at=now,
    )
    batch.source_filename = ""
    batch.source_sheet_name = ""
    batch.column_mapping = {}
    batch.batch_defaults = {}


def cleanup_imports():
    now = timezone.now()
    cutoff = now - timedelta(hours=settings.PROFILE_IMPORT_REPORT_TTL_HOURS)
    candidates = ImportBatch.objects.filter(
        Q(status__in=UNCONFIRMED, expires_at__lte=now)
        | Q(status__in=TERMINAL, completed_at__lte=cutoff, rows__payload_cleared_at__isnull=True)
    ).order_by().values_list("pk", flat=True).distinct()

    for batch_id in candidates.iterator(chunk_size=250):
        with transaction.atomic():
            batch = ImportBatch.objects.select_for_update().get(pk=batch_id)
            if report_available(batch, now):
                continue
            if batch.status in UNCONFIRMED:
                batch.status = ImportBatch.Status.EXPIRED
                batch.completed_at = now
            purge_payload(batch, now)
            batch.save()

    ImportUpload.objects.filter(expires_at__lte=now).delete()
    ImportCredential.objects.filter(
        expires_at__lte=now, row__batch__status__in=TERMINAL,
    ).delete()
