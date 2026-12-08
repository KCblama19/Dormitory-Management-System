import csv
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import BadZipFile


_FORMULA = object()


class ImportFileError(ValueError):
    """The file cannot be read with the requested import schema."""


@dataclass(frozen=True)
class ImportRow:
    """
    Represent a source spreadsheet record and its parsing outcome.

    Raw institutional data is excluded from the automatic
    representation to reduce accidental personal-data disclosure.
    """

    number: int

    values: dict[str, object] = field(
        repr=False,
    )

    error: str = ""

def _read_rows(
    reader,
    columns: set[str],
    required: set[str],
    *,
    excel: bool,
) -> list[ImportRow]:
    """
    Validate the file schema and collect source records.

    Retain identifiable row data when a recoverable parsing error
    occurs. This allows duplicate detection and accurate reporting
    even when one occurrence contains malformed spreadsheet data.
    """
    headers = next(reader, ())

    headers = [
        str(value or "").strip().lower()
        for value in headers
    ]

    present = [
        header
        for header in headers
        if header
    ]

    if len(present) != len(set(present)):
        raise ImportFileError(
            "Column names must be unique."
        )

    missing = required - set(headers)

    if missing:
        raise ImportFileError(
            f"Missing required columns: "
            f"{', '.join(sorted(missing))}."
        )

    indexes = {
        index: header
        for index, header in enumerate(headers)
        if header in columns
    }

    rows: list[ImportRow] = []

    for number, cells in enumerate(reader, start=2):

        if not any(
            value is not None and str(value).strip()
            for value in cells
        ):
            continue

        values = {}

        for index, header in indexes.items():
            value = (
                cells[index]
                if index < len(cells)
                else None
            )

            values[header] = (
                value.strip()
                if isinstance(value, str)
                else value
            )

        errors = []

        if len(cells) > len(headers) and any(
            value is not None and str(value).strip()
            for value in cells[len(headers):]
        ):
            errors.append(
                "Row contains data past the last column header."
            )

        if excel and any(
            value is _FORMULA
            for value in values.values()
        ):
            errors.append(
                "Replace spreadsheet formulas with their values."
            )

            # Never expose the internal formula marker as source data.
            values = {
                name: None if value is _FORMULA else value
                for name, value in values.items()
            }

        if excel:
            for identity_field in ("student_id", "staff_id"):
                value = values.get(identity_field)

                if (
                    value is not None
                    and not isinstance(value, str)
                ):
                    errors.append(
                        f"{identity_field}: Institutional identifiers "
                        "must be stored as text in Excel. Verify the "
                        "original identifier, including leading zeroes."
                    )

        rows.append(
            ImportRow(
                number=number,
                values=values,
                error=" ".join(errors),
            )
        )

    if not rows:
        raise ImportFileError(
            "The file contains a header but no data rows."
        )

    return rows


def read_import_rows(
    path: Path,
    *,
    columns: set[str],
    required: set[str],
    sheet: str | None = None,
) -> list[ImportRow]:
    """Read CSV or XLSX rows and preserve worksheet row numbers for reporting."""
    extension = path.suffix.lower()
    if extension == ".csv":
        if sheet is not None:
            raise ImportFileError("--sheet applies to .xlsx files.")
        try:
            with path.open(encoding="utf-8-sig", newline="") as source:
                return _read_rows(
                    csv.reader(source, strict=True), columns, required, excel=False
                )
        except (OSError, UnicodeError, csv.Error) as exc:
            raise ImportFileError(f"Could not read the CSV file: {exc}") from exc

    if extension != ".xlsx":
        raise ImportFileError("Use a UTF-8 .csv file or an Excel .xlsx workbook.")

    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError as exc:
        raise ImportFileError("Install openpyxl to import .xlsx files.") from exc

    try:
        workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            if not workbook.worksheets:
                raise ImportFileError("The workbook does not contain a worksheet.")
            if sheet:
                worksheet = next(
                    (item for item in workbook.worksheets if item.title == sheet), None
                )
            else:
                worksheet = workbook.worksheets[0]
            if worksheet is None:
                raise ImportFileError(f"Worksheet '{sheet}' was not found.")
            # Some exports declare a smaller worksheet dimension than the data.
            worksheet.reset_dimensions()
            return _read_rows(
                (
                    tuple(_FORMULA if cell.data_type == "f" else cell.value for cell in row)
                    for row in worksheet.iter_rows()
                ),
                columns,
                required,
                excel=True,
            )
        finally:
            workbook.close()
    except ImportFileError:
        raise
    except (OSError, BadZipFile, InvalidFileException, KeyError, SyntaxError, ValueError) as exc:
        raise ImportFileError(f"Could not read the Excel workbook: {exc}") from exc
