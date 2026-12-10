
"""Generate an institutional profile import template."""

from pathlib import Path

from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from apps.profiles.bulk_import.templates import (
    generate_import_template,
    template_filename,
)


class Command(BaseCommand):
    help = (
        "Generate an empty student or staff "
        "CSV/XLSX import template."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "kind",
            choices=("students", "staff"),
        )

        parser.add_argument(
            "--format",
            choices=("csv", "xlsx"),
            default="xlsx",
        )

        parser.add_argument(
            "--output",
            type=Path,
            help="Destination path for the generated template.",
        )

    def handle(self, *args, **options):
        kind = options["kind"]
        file_format = options["format"]

        output = options["output"]

        if output is None:
            output = Path(
                template_filename(
                    kind=kind,
                    file_format=file_format,
                )
            )

        if output.suffix.lower() != f".{file_format}":
            raise CommandError(
                "The output extension must match the selected format."
            )

        try:
            content = generate_import_template(
                kind=kind,
                file_format=file_format,
            )

            # Exclusive creation prevents accidental overwrites.
            with output.open("xb") as destination:
                destination.write(content)

        except FileExistsError as exc:
            raise CommandError(
                "The destination file already exists."
            ) from exc

        except (OSError, ImportError, ValueError) as exc:
            raise CommandError(
                "The import template could not be generated."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Import template created: {output}"
            )
        )
