from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from apps.core.exceptions import PermissionDenied
from apps.profiles.bulk_import.credentials import CredentialKeyError
from apps.profiles.bulk_import.execution import ACTIVE_BATCHES, process_next_row
from apps.profiles.bulk_import.models import ImportBatch


class Command(BaseCommand):
    help = "Process queued and interrupted profile imports once."

    def handle(self, **options):
        batches = (
            ImportBatch.objects.filter(status__in=ACTIVE_BATCHES)
            .select_related("confirmed_by")
            .order_by("confirmed_at")
        )
        blocked = 0
        processed = 0
        for batch in batches:
            try:
                while process_next_row(batch.pk, batch.confirmed_by):
                    processed += 1
            except PermissionDenied:
                blocked += 1
                self.stderr.write(f"Batch {batch.pk} paused because its confirmer lacks authority.")
            except CredentialKeyError as exc:
                raise CommandError(str(exc)) from None
            except DatabaseError:
                raise CommandError(
                    f"Database operation interrupted batch {batch.pk}. "
                    "Check database health and rerun this command to resume."
                ) from None
            except Exception:
                raise CommandError(
                    f"Batch {batch.pk} stopped on an unexpected worker error. "
                    "Review the deployment and run focused tests before retrying."
                ) from None

        self.stdout.write(f"Processed {processed} rows. Batches paused for authority: {blocked}.")
