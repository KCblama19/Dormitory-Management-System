import json
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.db.models import Count, Min, Q
from django.utils import timezone

from apps.profiles.bulk_import.models import ImportBatch


class Command(BaseCommand):
    help = "Print private, aggregate import health for an authorized database operator."

    def handle(self, **options):
        status = ImportBatch.Status
        now = timezone.now()
        queued = Q(status=status.QUEUED)
        processing = Q(status=status.PROCESSING)
        try:
            stats = ImportBatch.objects.aggregate(
                queue_depth=Count("pk", filter=queued),
                oldest_queued=Min("confirmed_at", filter=queued),
                processing=Count("pk", filter=processing),
                stalled=Count("pk", filter=processing & Q(
                    updated_at__lte=now - timedelta(minutes=settings.PROFILE_IMPORT_STALL_MINUTES),
                )),
                failed=Count("pk", filter=Q(status=status.FAILED)),
                completed_with_errors=Count("pk", filter=Q(status=status.COMPLETED_WITH_ERRORS)),
            )
        except DatabaseError:
            raise CommandError("Import diagnostics could not reach the database.") from None
        oldest = stats.pop("oldest_queued")
        stats["oldest_queued_seconds"] = max(0, int((now - oldest).total_seconds())) if oldest else 0
        self.stdout.write(json.dumps(stats, sort_keys=True))
