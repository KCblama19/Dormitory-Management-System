import logging
import signal
from threading import Event
from time import monotonic
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections, connection, transaction

from apps.core.db.advisory import exclusive_execution
from apps.core.exceptions import PermissionDenied
from apps.notifications.services import Audience, publish
from apps.profiles.bulk_import.credentials import CredentialKeyError, credential_cipher
from apps.profiles.bulk_import.execution import ACTIVE_BATCHES, process_next_row
from apps.profiles.bulk_import.models import ImportBatch
from config.operational_logging import event


IMPORT_LOCK_NAMESPACE = 13401


class Command(BaseCommand):
    help = "Process queued and interrupted profile imports, once or continuously."

    def add_arguments(self, parser):
        parser.add_argument("--continuous", action="store_true")
        parser.add_argument("--interval", type=int, default=5)
        parser.add_argument("--row-quantum", type=int, default=25)
        parser.add_argument("--batch", type=UUID)

    def handle(self, **options):
        interval = options["interval"]
        quantum = options["row_quantum"]
        if not 1 <= interval <= 300 or not 1 <= quantum <= 500:
            raise CommandError("Use --interval 1–300 and --row-quantum 1–500.")
        if options["continuous"] and options["batch"] is not None:
            raise CommandError("Use --batch for a one-off recovery run.")
        if options["continuous"] and connection.in_atomic_block:
            raise CommandError("Run continuous processing outside an enclosing transaction.")
        if connection.vendor != "postgresql":
            raise CommandError("Profile import processing requires PostgreSQL.")
        if options["continuous"]:
            try:
                credential_cipher()
            except CredentialKeyError:
                raise CommandError("Configure the import credential key before starting.", returncode=2) from None
        stop = Event()
        previous_handlers = {}
        if options["continuous"]:
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[signum] = signal.signal(signum, lambda *_: stop.set())

        event("import_worker_start", task="profile_imports")
        try:
            self._run(stop, options, interval, quantum)
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
            event("import_worker_stop", task="profile_imports")

    def _run(self, stop, options, interval, quantum):
        delay = interval
        while not stop.is_set():
            if not connection.in_atomic_block:
                close_old_connections()
            try:
                if options["continuous"]:
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '5s'")
                        cursor.execute("SET statement_timeout = '60s'")
                processed, blocked = self._sweep(stop, options["batch"], quantum)
            except OperationalError as exc:
                state = getattr(exc.__cause__, "sqlstate", None)
                if state and not state.startswith(("08", "57")) and state not in {"40001", "40P01", "55P03"}:
                    raise CommandError("Import SQL failed. Review worker operations before restarting.", returncode=2) from None
                if not connection.in_atomic_block:
                    connection.close()
                event("import_worker_database_interruption", level=logging.WARNING, outcome="retry")
                if not options["continuous"]:
                    raise CommandError("Database operation interrupted. Check database health and rerun to resume.") from None
                stop.wait(delay)
                delay = min(delay * 2, 60)
                continue
            except CredentialKeyError:
                raise CommandError("Configure the import credential key before restarting.", returncode=2) from None
            except Exception:
                event("import_worker_stopped", level=logging.ERROR, outcome="operator_review")
                raise CommandError("Import worker stopped. Review operational logs before restarting.", returncode=2) from None
            delay = interval
            event("import_worker_sweep", rows=processed, blocked=blocked, outcome="ok")
            if not options["continuous"]:
                self.stdout.write(f"Processed {processed} rows. Batches paused for authority: {blocked}.")
                if not processed or stop.is_set():
                    return
            elif not processed:
                stop.wait(interval)

    def _sweep(self, stop, batch_id, quantum):
        candidates = ImportBatch.objects.filter(status__in=ACTIVE_BATCHES).order_by("pk")
        if batch_id is not None:
            candidates = candidates.filter(pk=batch_id)
        processed = blocked = 0
        last_pk = None
        # Fetch small keyset pages without a server-side cursor spanning row
        # commits. Reconsider concurrently queued jobs on the next sweep.
        while not stop.is_set():
            remaining = candidates.filter(pk__gt=last_pk) if last_pk else candidates
            jobs = list(remaining.select_related("confirmed_by").only("pk", "status", "confirmed_by")[:50])
            if not jobs:
                break
            for batch in jobs:
                if stop.is_set():
                    break
                last_pk = batch.pk
                lock_id = int.from_bytes(batch.pk.bytes[:4], "big", signed=True)
                with exclusive_execution(IMPORT_LOCK_NAMESPACE, lock_id) as acquired:
                    if not acquired:
                        continue
                    batch.refresh_from_db(fields=("status",))
                    if batch.status not in ACTIVE_BATCHES:
                        continue
                    start = monotonic()
                    rows = 0
                    try:
                        while rows < quantum and not stop.is_set():
                            if not process_next_row(batch.pk, batch.confirmed_by):
                                batch.refresh_from_db(fields=("status", "processing_started_at", "completed_at"))
                                if batch.completed_at:
                                    started = batch.processing_started_at or batch.completed_at
                                    event("import_job_finalized", job_id=str(batch.pk), outcome=batch.status,
                                          duration_ms=round((batch.completed_at - started).total_seconds() * 1000, 2))
                                break
                            rows += 1
                    except PermissionDenied:
                        blocked += 1
                        event("import_job_paused", job_id=str(batch.pk), outcome="authority", level=logging.WARNING)
                    except Exception as exc:
                        event("import_job_interrupted", job_id=str(batch.pk), rows=rows,
                              outcome="requires_check", level=logging.ERROR)
                        # A job-specific application failure can be recorded
                        # independently after the failed row write rolls back.
                        if batch.kind == ImportBatch.Kind.STUDENTS and not isinstance(
                            exc, (OperationalError, CredentialKeyError)
                        ):
                            with transaction.atomic():
                                publish("import_interrupted", target=batch.pk, recipients=[batch.confirmed_by_id],
                                        audience=Audience.ADMIN)
                        raise
                    processed += rows
                    if rows:
                        event("import_job_progress", job_id=str(batch.pk), rows=rows,
                              duration_ms=round((monotonic() - start) * 1000, 2), outcome="committed")
        return processed, blocked
