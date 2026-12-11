from django.core.management.base import BaseCommand

from apps.profiles.bulk_import.retention import cleanup_imports


class Command(BaseCommand):
    help = "Clear expired profile import uploads, row payloads, and credential envelopes."

    def handle(self, **options):
        cleanup_imports()
        self.stdout.write("Expired profile import payloads cleared.")
