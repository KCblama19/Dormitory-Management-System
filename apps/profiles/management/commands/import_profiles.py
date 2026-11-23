"""Import a university roster without needing the web UI."""

import csv
import os
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.core.exceptions import PermissionDenied
from apps.core.policies import AcademicPolicy
from apps.profiles.bulk_import.service import ROW_FORMS, ProfilesImportService
from apps.profiles.bulk_import.tabular import ImportFileError, read_import_rows


class Command(BaseCommand):
    help = "Provision students or building staff (accounts + profiles) from CSV/XLSX."

    def add_arguments(self, parser):
        parser.add_argument("kind", choices=tuple(ROW_FORMS))
        parser.add_argument("file", type=Path)
        parser.add_argument("--actor", required=True, help="Active global admin username or UUID.")
        parser.add_argument("--sheet", help="Name of an Excel sheet; defaults to the first.")
        parser.add_argument("--dry-run", action="store_true", help="Validate all rows and roll back all writes.")
        parser.add_argument("--report", type=Path, help="New CSV file with row-level results.")
        parser.add_argument(
            "--credentials-out", type=Path,
            help="Required for a real import. New CSV file with one-time claim passwords; handle privately.",
        )

    def handle(self, *args, **options):
        source = options["file"]
        dry_run = options["dry_run"]
        credential_path = options["credentials_out"]
        report_path = options["report"]
        if not dry_run and credential_path is None:
            raise CommandError("Provide --credentials-out to preserve generated claim passwords.")
        if dry_run and credential_path is not None:
            raise CommandError("A dry run does not generate a credentials file.")
        outputs = [p.resolve() for p in (report_path, credential_path) if p is not None]
        if len(set(outputs)) != len(outputs) or source.resolve() in outputs:
            raise CommandError("The input, report, and credential files must have distinct paths.")
        for output in (report_path, credential_path):
            if output is not None and output.exists():
                raise CommandError(f"Refusing to overwrite the existing output: {output}.")

        actor = _get_actor(options["actor"])
        fields = ROW_FORMS[options["kind"]].base_fields
        try:
            rows = read_import_rows(
                source,
                columns=set(fields),
                required={name for name, field in fields.items() if field.required},
                sheet=options["sheet"],
            )
        except ImportFileError as exc:
            raise CommandError(str(exc)) from exc

        # Open output files before writing to the database. POSIX permissions
        # are owner-only; on Windows the containing directory's ACL still matters.
        with ExitStack() as cleanup:
            report_writer = None
            credential_writer = None
            if report_path is not None:
                report_writer = csv.writer(cleanup.enter_context(_open_new_output(report_path)))
                report_writer.writerow(("row", "identifier", "status", "message"))
            if credential_path is not None:
                credential_writer = csv.writer(cleanup.enter_context(_open_new_output(credential_path)))
                credential_writer.writerow(("row", "kind", "identifier", "temporary_password"))

            try:
                results = ProfilesImportService.run(
                    actor=actor, kind=options["kind"], rows=rows, dry_run=dry_run,
                )
            except PermissionDenied as exc:
                raise CommandError(str(exc)) from exc

            for result in results:
                if report_writer:
                    report_writer.writerow((
                        result.row, _csv_safe(result.identifier), result.status,
                        _csv_safe(result.message),
                    ))
                if credential_writer and result.temporary_password:
                    credential_writer.writerow((
                        result.row, options["kind"],
                        _csv_safe(result.identifier), result.temporary_password,
                    ))
                if result.status == "failed":
                    self.stderr.write(f"Row {result.row} ({result.identifier}): {result.message}")

        counts = Counter(result.status for result in results)
        if dry_run:
            self.stdout.write(
                f"Dry run: {counts['would_create']} new, {counts['would_update']} repairs, "
                f"{counts['skipped']} unchanged, {counts['failed']} errors."
            )
        else:
            self.stdout.write(
                f"Imported: {counts['created']} profiles, {counts['updated']} credential repairs, "
                f"{counts['skipped']} unchanged, {counts['failed']} errors."
            )
            self.stdout.write(
                "Credential export contains sensitive one-time passwords. "
                "Store it privately and delete it after secure distribution."
            )
        if counts["failed"]:
            raise CommandError("Some rows failed. Correct them and rerun the import.")


def _get_actor(identifier: str) -> User:
    """Do not trust a supplied username without checking the account role and status."""
    actors = User.objects.filter(
        account_type=User.AccountType.ADMIN,
        accountStatus=User.AccountStatus.ACTIVE,
        is_active=True,
    )
    try:
        user_id = UUID(identifier)
    except ValueError:
        actor = actors.filter(username=identifier).first()
    else:
        actor = actors.filter(pk=user_id).first()
    if actor is None or not AcademicPolicy.is_global_admin(actor):
        raise CommandError("--actor must identify an active global admin.")
    return actor


def _open_new_output(path: Path):
    """Create an exclusive file; 0600 permissions on Unix-like platforms."""
    try:
        descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        return os.fdopen(descriptor, "w", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise CommandError(f"Cannot create output file '{path}': {exc}") from exc


def _csv_safe(value: str) -> str:
    """Avoid spreadsheet formula interpretation when opening a report in Excel."""
    if value and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value
