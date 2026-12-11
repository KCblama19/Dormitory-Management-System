
"""Bounded CSV and XLSX parsing for institutional roster imports."""

import csv
import hashlib
import math
import re

from dataclasses import dataclass, field
from datetime import date, datetime
from io import BytesIO, TextIOWrapper
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml.ElementTree import iterparse
from defusedxml.common import DefusedXmlException

from apps.profiles.bulk_import.limits import (
    DEFAULT_IMPORT_LIMITS,
    ImportLimits,
)


_FORMULA = object()
_CELL_ERROR = object()

_SPREADSHEET_NS = (
    "{http://schemas.openxmlformats.org/"
    "spreadsheetml/2006/main}"
)

# PostgreSQL cannot store null characters in JSON text.
_INVALID_TEXT = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f]"
)

_CELL_REFERENCE = re.compile(
    r"([A-Z]{1,3})([1-9][0-9]{0,6})"
)


class ImportFileError(ValueError):
    """The source file cannot be safely processed."""


@dataclass(frozen=True)
class ImportRow:
    """A mapped source record with any recoverable parsing error."""

    number: int
    values: dict[str, object] = field(repr=False)
    error: str = ""


@dataclass(frozen=True)
class SourceRow:
    """An unmapped source record."""

    number: int
    cells: tuple = field(repr=False)
    error: str = ""


@dataclass(frozen=True)
class ImportSource:
    """A bounded source table awaiting column mapping."""

    filename: str
    file_format: str
    size_bytes: int
    sha256: str
    sheet_name: str | None

    headers: tuple[str, ...] = field(repr=False)
    rows: tuple[SourceRow, ...] = field(repr=False)


def normalize_header(value: str) -> str:
    """Normalize header keys without modifying institutional identifiers."""
    return value.strip().lower()


def _has_value(value) -> bool:
    if value is None:
        return False

    if isinstance(value, str):
        return bool(value.strip())

    return True


def _read_file_bytes(
    path: Path,
    limits: ImportLimits,
) -> bytes:
    """
    Read only a bounded number of bytes.

    Hash and parse the same byte sequence rather than reopening a
    potentially modified file after computing its checksum.
    """
    try:
        with path.open("rb") as source:
            content = source.read(limits.max_file_bytes + 1)

    except OSError as exc:
        raise ImportFileError(
            "The source file could not be opened."
        ) from exc

    if not content:
        raise ImportFileError("The source file is empty.")

    if len(content) > limits.max_file_bytes:
        raise ImportFileError(
            "The source file exceeds the permitted file size."
        )

    return content


def _column_number(letters: str) -> int:
    """Convert an Excel column reference to a one-based index."""
    number = 0

    for letter in letters:
        number = number * 26 + ord(letter) - ord("A") + 1

    return number


def _inspect_xml(
    source,
    limits: ImportLimits,
) -> bool:
    """
    Reject unsafe XML and excessive actual worksheet coordinates.

    Worksheet dimension metadata is not trusted because a workbook
    can declare dimensions that do not match its stored cells.
    """
    stack = []
    is_worksheet = False

    current_row = 0
    current_column = 0

    for event, element in iterparse(
        source,
        events=("start", "end"),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    ):
        if event == "start":
            if not stack:
                is_worksheet = (
                    element.tag == f"{_SPREADSHEET_NS}worksheet"
                )

            stack.append(element)

            if not is_worksheet:
                continue

            if element.tag == f"{_SPREADSHEET_NS}row":
                value = element.get("r")

                if value is None:
                    number = current_row + 1

                elif (
                    not value.isascii()
                    or not value.isdecimal()
                    or len(value) > 7
                ):
                    raise ImportFileError(
                        "The workbook contains an invalid row coordinate."
                    )

                else:
                    number = int(value)

                if (
                    number <= current_row
                    or number > limits.max_scan_rows
                ):
                    raise ImportFileError(
                        "The workbook exceeds the allowed row range "
                        "or contains invalid row ordering."
                    )

                current_row = number
                current_column = 0

            elif element.tag == f"{_SPREADSHEET_NS}c":
                reference = element.get("r")

                if reference is None:
                    column = current_column + 1

                else:
                    match = _CELL_REFERENCE.fullmatch(reference)

                    if not match:
                        raise ImportFileError(
                            "The workbook contains an invalid cell reference."
                        )

                    column = _column_number(match.group(1))

                    if int(match.group(2)) != current_row:
                        raise ImportFileError(
                            "A cell does not match its worksheet row."
                        )

                if (
                    column <= current_column
                    or column > limits.max_columns
                ):
                    raise ImportFileError(
                        "The workbook exceeds the allowed column range "
                        "or contains invalid cell ordering."
                    )

                current_column = column

        else:
            # Release completed elements instead of retaining a
            # complete XML document in memory.
            stack.pop()

            if stack:
                stack[-1].remove(element)

            element.clear()

    return is_worksheet


def _inspect_xlsx_archive(
    content: bytes,
    limits: ImportLimits,
) -> set[str]:
    """Check compressed resources before opening the Excel workbook."""
    worksheet_paths = set()

    with ZipFile(BytesIO(content)) as archive:
        members = archive.infolist()

        if len(members) > limits.max_archive_entries:
            raise ImportFileError(
                "The workbook contains too many archive entries."
            )

        names = [member.filename for member in members]

        if len(names) != len(set(names)):
            raise ImportFileError(
                "The workbook contains duplicate archive entries."
            )

        if sum(
            member.file_size for member in members
        ) > limits.max_uncompressed_bytes:
            raise ImportFileError(
                "The decompressed workbook exceeds the permitted size."
            )

        for member in members:
            if member.flag_bits & 0x1:
                raise ImportFileError(
                    "Encrypted workbooks are not supported."
                )

            if member.is_dir():
                continue

            if member.filename.lower().endswith(
                (".xml", ".rels")
            ):
                with archive.open(member) as source:
                    if _inspect_xml(source, limits):
                        worksheet_paths.add(member.filename)

    return worksheet_paths


def _collect_source_rows(
    records,
    limits: ImportLimits,
) -> tuple[tuple[str, ...], tuple[SourceRow, ...]]:
    """Validate headers and retain bounded source records."""
    first = next(records, None)

    if first is None:
        raise ImportFileError("The source file is empty.")

    _, header_cells = first

    if len(header_cells) > limits.max_columns:
        raise ImportFileError(
            "The file contains too many columns."
        )

    headers = []

    for value in header_cells:
        if value is None:
            headers.append("")
            continue

        if (
            not isinstance(value, str)
            or _INVALID_TEXT.search(value)
            or "\n" in value
            or "\r" in value
            or len(value) > limits.max_cell_chars
        ):
            raise ImportFileError(
                "Column headers must contain valid text."
            )

        headers.append(normalize_header(value))

    present = [header for header in headers if header]

    if not present:
        raise ImportFileError(
            "The first row must contain column headers."
        )

    if len(present) != len(set(present)):
        raise ImportFileError(
            "Column names must be unique."
        )

    rows = []

    for number, cells in records:
        if number > limits.max_scan_rows:
            raise ImportFileError(
                "The file exceeds the allowed row range."
            )

        if len(cells) > limits.max_columns:
            raise ImportFileError(
                "The file contains too many columns."
            )

        if not any(_has_value(value) for value in cells):
            continue

        if len(rows) >= limits.max_rows:
            raise ImportFileError(
                "The file exceeds the maximum number of records."
            )

        errors = []

        if any(
            _has_value(value)
            for value in cells[len(headers):]
        ):
            errors.append(
                "Row contains data past the last column header."
            )

        safe_cells = []

        for value in cells:
            if isinstance(value, str):
                value = value.strip()

                if (
                    len(value) > limits.max_cell_chars
                    or _INVALID_TEXT.search(value)
                ):
                    errors.append(
                        "A cell contains excessive or invalid text."
                    )
                    value = None

            safe_cells.append(value)

        rows.append(
            SourceRow(
                number=number,
                cells=tuple(safe_cells),
                error=" ".join(dict.fromkeys(errors)),
            )
        )

    if not rows:
        raise ImportFileError(
            "The file contains a header but no data rows."
        )

    return tuple(headers), tuple(rows)


def _csv_records(source, limits):
    """Preserve physical line numbers, including multiline CSV records."""
    reader = csv.reader(source, strict=True)

    while True:
        number = reader.line_num + 1

        try:
            cells = next(reader)

        except StopIteration:
            return

        if reader.line_num > limits.max_scan_rows:
            raise ImportFileError(
                "The CSV exceeds the allowed line range."
            )

        yield number, tuple(cells)


def _read_csv(content, limits):
    with TextIOWrapper(
        BytesIO(content),
        encoding="utf-8-sig",
        newline="",
    ) as source:
        return _collect_source_rows(
            _csv_records(source, limits),
            limits,
        )


def _excel_value(cell):
    """Preserve formula/error information without evaluating formulas."""
    if cell.data_type == "f":
        return _FORMULA

    if cell.data_type == "e":
        return _CELL_ERROR

    return cell.value


def _read_xlsx(content, sheet, limits, *, list_sheets=False):
    from openpyxl import load_workbook

    inspected_paths = _inspect_xlsx_archive(
        content,
        limits,
    )

    workbook = load_workbook(
        BytesIO(content),
        read_only=True,
        data_only=False,
        keep_links=False,
    )

    try:
        if not workbook.worksheets:
            raise ImportFileError(
                "The workbook does not contain a worksheet."
            )

        if list_sheets:
            return tuple(worksheet.title for worksheet in workbook.worksheets)

        if sheet is None:
            worksheet = workbook.worksheets[0]

        else:
            worksheet = next(
                (
                    item
                    for item in workbook.worksheets
                    if item.title == sheet
                ),
                None,
            )

        if worksheet is None:
            raise ImportFileError(
                "The selected worksheet was not found."
            )

        # openpyxl 3.1.5 exposes the underlying worksheet XML path
        # here. Require it to have passed the resource inspection.
        if worksheet._worksheet_path not in inspected_paths:
            raise ImportFileError(
                "The worksheet could not be safely inspected."
            )

        worksheet.reset_dimensions()

        records = (
            (
                number,
                tuple(_excel_value(cell) for cell in cells),
            )
            for number, cells in enumerate(
                worksheet.iter_rows(),
                start=1,
            )
        )

        headers, rows = _collect_source_rows(
            records,
            limits,
        )

        return headers, rows, worksheet.title

    finally:
        workbook.close()


def read_import_source(
    path: Path,
    *,
    sheet: str | None = None,
    limits: ImportLimits = DEFAULT_IMPORT_LIMITS,
) -> ImportSource:
    """
    Read one CSV file or Excel worksheet without imposing DMS headers.

    This function performs no institutional database writes.
    """
    path = Path(path)
    return read_import_content(_read_file_bytes(path, limits), path.name, sheet=sheet, limits=limits)


def read_import_content(
    content, filename, *, sheet=None, limits=DEFAULT_IMPORT_LIMITS, list_sheets=False,
):
    """Use the bounded parser directly for private web uploads."""
    extension = Path(filename).suffix.lower()
    if not content or len(content) > limits.max_file_bytes:
        raise ImportFileError("The source is empty or exceeds the import file size limit.")

    if extension not in {".csv", ".xlsx"}:
        raise ImportFileError(
            "Use a UTF-8 .csv file or an Excel .xlsx workbook."
        )

    if extension == ".csv" and sheet is not None:
        raise ImportFileError(
            "--sheet applies to .xlsx files."
        )

    selected_sheet = None

    try:
        if list_sheets:
            return _read_xlsx(content, None, limits, list_sheets=True) if extension == ".xlsx" else ()
        if extension == ".csv":
            headers, rows = _read_csv(content, limits)

        else:
            headers, rows, selected_sheet = _read_xlsx(
                content,
                sheet,
                limits,
            )

    except ImportFileError:
        raise

    except ImportError as exc:
        raise ImportFileError(
            "Excel processing dependencies are unavailable."
        ) from exc

    except (
        UnicodeError,
        csv.Error,
        OSError,
        BadZipFile,
        ParseError,
        DefusedXmlException,
        KeyError,
        SyntaxError,
        ValueError,
        TypeError,
        RuntimeError,
        OverflowError,
        NotImplementedError,
    ) as exc:
        # Do not return raw exception text: it may contain
        # private source values or filesystem details.
        raise ImportFileError(
            "The source file is malformed or could not be read safely."
        ) from exc

    return ImportSource(
        filename=filename,
        file_format=extension[1:].upper(),
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        sheet_name=selected_sheet,
        headers=headers,
        rows=rows,
    )


def map_source_rows(
    source: ImportSource,
    *,
    mapping: dict[str, str],
    columns: set[str],
    required: set[str],
) -> list[ImportRow]:
    """
    Map canonical DMS fields to source column names.

    Unknown fields, duplicate mappings and missing required
    columns are rejected before individual records are processed.
    """
    if not required <= columns:
        raise ValueError(
            "Required fields must belong to the allowed schema."
        )

    indexes = {
        header: index
        for index, header in enumerate(source.headers)
        if header
    }

    selected = {}
    used_headers = set()

    for target, header in mapping.items():
        if target not in columns:
            raise ImportFileError(
                "The mapping contains an unsupported DMS field."
            )

        if not isinstance(header, str):
            raise ImportFileError(
                "Mapped column names must be text."
            )

        header = normalize_header(header)

        if header not in indexes:
            raise ImportFileError(
                "A mapped column does not exist in the source file."
            )

        if header in used_headers:
            raise ImportFileError(
                "A source column cannot map to multiple DMS fields."
            )

        selected[target] = indexes[header]
        used_headers.add(header)

    missing = required - set(selected)

    if missing:
        raise ImportFileError(
            "Missing required columns: "
            f"{', '.join(sorted(missing))}."
        )

    rows = []

    text_identifiers = {
        "student_id",
        "staff_id",
        "university_code",
        "campus_code",
        "building_code",
        "program_code",
        "gender",
    }

    for source_row in source.rows:
        errors = [source_row.error] if source_row.error else []
        values = {}

        for target, index in selected.items():
            value = (
                source_row.cells[index]
                if index < len(source_row.cells)
                else None
            )

            if value is _FORMULA:
                errors.append(
                    "Replace spreadsheet formulas with their values."
                )
                value = None

            elif value is _CELL_ERROR:
                errors.append(
                    f"{target}: Correct the spreadsheet cell error."
                )
                value = None

            elif (
                target in text_identifiers
                and value is not None
                and not isinstance(value, str)
            ):
                errors.append(
                    f"{target}: Identifiers must be stored as text "
                    "in Excel. Verify the original value."
                )

            elif (
                target == "campus_arrival_date"
                and isinstance(value, (date, datetime))
            ):
                errors.append(
                    "campus_arrival_date: Enter an ISO timestamp as text."
                )

            elif (
                value is not None
                and not isinstance(
                    value,
                    (str, int, float, bool, date, datetime),
                )
            ):
                errors.append(
                    f"{target}: Unsupported spreadsheet cell value."
                )
                value = None

            elif (
                isinstance(value, float)
                and not math.isfinite(value)
            ):
                errors.append(
                    f"{target}: Invalid numeric value."
                )
                value = None

            values[target] = value

        rows.append(
            ImportRow(
                number=source_row.number,
                values=values,
                error=" ".join(dict.fromkeys(errors)),
            )
        )

    return rows


def read_import_rows(
    path: Path,
    *,
    columns: set[str],
    required: set[str],
    sheet: str | None = None,
    limits: ImportLimits = DEFAULT_IMPORT_LIMITS,
) -> list[ImportRow]:
    """Preserve the existing CLI's exact-header import contract."""
    source = read_import_source(
        path,
        sheet=sheet,
        limits=limits,
    )

    mapping = {
        name: name
        for name in columns
        if name in source.headers
    }

    return map_source_rows(
        source,
        mapping=mapping,
        columns=columns,
        required=required,
    )
