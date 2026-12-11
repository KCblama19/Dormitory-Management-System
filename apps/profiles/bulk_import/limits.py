"""Resource boundaries for institutional roster processing."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ImportLimits:
    """
    Bound file processing independently of the HTTP upload mechanism.

    The same limits apply to the CLI and the future web importer.
    """

    max_file_bytes: int = 10 * 1024 * 1024
    max_uncompressed_bytes: int = 64 * 1024 * 1024
    max_archive_entries: int = 512

    max_rows: int = 5000
    max_scan_rows: int = 10001
    max_columns: int = 128
    max_cell_chars: int = 4096


DEFAULT_IMPORT_LIMITS = ImportLimits()