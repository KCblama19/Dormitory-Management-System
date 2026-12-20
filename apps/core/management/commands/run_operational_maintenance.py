import logging
from time import monotonic

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import AuthThrottleBucket
from apps.core.db.advisory import exclusive_execution
from config.operational_logging import event


TASKS = {
    "housing": ("process_booking_deadlines", "process_assignment_deadlines"),
    "private-artifacts": ("cleanup_profile_imports", "clear_auth_budgets"),
    "sessions": ("clearsessions",),
}
RETENTION_BATCH_SIZE = 500


class Command(BaseCommand):
    help = "Run a selected group of existing lifecycle or retention operations."

    def add_arguments(self, parser):
        parser.add_argument("group", choices=TASKS)

    def handle(self, **options):
        failed = []
        for task in TASKS[options["group"]]:
            # Explicit stable IDs allow independent schedulers to coexist.
            identifiers = {
                "process_booking_deadlines": 1, "process_assignment_deadlines": 2,
                "cleanup_profile_imports": 3, "clear_auth_budgets": 4, "clearsessions": 5,
            }
            start = monotonic()
            try:
                with exclusive_execution(13402, identifiers[task]) as acquired:
                    if not acquired:
                        event("maintenance_run", task=task, outcome="already_running")
                        continue
                    event("maintenance_start", task=task)
                    if task == "clear_auth_budgets":
                        self._clear_auth_budgets()
                    else:
                        call_command(task, stdout=self.stdout, stderr=self.stderr)
            except Exception:
                failed.append(task)
                event("maintenance_run", task=task, outcome="failed", level=logging.ERROR,
                      duration_ms=round((monotonic() - start) * 1000, 2))
            else:
                event("maintenance_run", task=task, outcome="ok",
                      duration_ms=round((monotonic() - start) * 1000, 2))
        if failed:
            raise CommandError("Maintenance failed for " + ", ".join(failed))

    def _clear_auth_budgets(self):
        expired = AuthThrottleBucket.objects.filter(expires_at__lte=timezone.now())
        while keys := list(expired.order_by("pk").values_list("pk", flat=True)[:RETENTION_BATCH_SIZE]):
            # The request may have reset a bucket after the candidate query.
            expired.filter(pk__in=keys).delete()
