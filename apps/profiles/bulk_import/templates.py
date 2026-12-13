
"""Generate reusable institutional import templates."""

import csv

from io import BytesIO, StringIO

from apps.profiles.bulk_import.schema import (
    normalize_kind,
    template_columns,
)


FIELD_INSTRUCTIONS = {
    "student_id": (
        "Institutional student identifier. "
        "Preserve leading zeroes. Maximum 10 characters."
    ),
    "staff_id": (
        "Institutional staff identifier. "
        "Preserve leading zeroes. Maximum 10 characters."
    ),
    "first_name": "Registered given name.",
    "middle_name": "Optional registered middle name.",
    "last_name": "Registered family name.",
    "date_of_birth": "Use YYYY-MM-DD, for example 2003-04-08.",
    "gender": "Use M, F, Male or Female.",
    "nationality": (
        "Use an ISO two-letter country code, "
        "such as LR or CN, or a recognized country name."
    ),
    "account_email": "Optional valid email address.",
    "admission_status": (
        "PENDING, ACCEPTED, REJECTED or WITHDRAWN."
    ),
    "eligibility_status": (
        "PENDING, ELIGIBLE, INELIGIBLE or SUSPENDED."
    ),
    "academic_year": (
        "Existing academic year name, such as 2026/2027."
    ),
    "program_code": "Existing institutional program code.",
    "year_of_study": (
        "Positive integer. Leave blank when not applicable."
    ),
    "enrollment_start_date": "Use YYYY-MM-DD.",
    "expected_graduation_date": "Use YYYY-MM-DD.",
    "reference_program": "Existing program name or code for basic academic information.",
    "admission_cohort": "Existing academic year name for institutional admission.",
    "reference_year_of_study": "Recorded positive year of study for basic academic information.",
    "reference_expected_graduation_date": "Basic expected graduation in YYYY-MM-DD.",
    "university_code": (
        "Existing university code. "
        "Required when the reference is otherwise ambiguous."
    ),
    "campus_code": "Existing institutional campus code.",
    "campus": "Existing campus name or code. University context scopes the lookup.",
    "building": "Existing building name or code within the resolved campus.",
    "building_id": "Legacy internal building ID. Supply its campus and use one building column.",
    "campus_start_date": "Effective placement start in YYYY-MM-DD. Blank uses the creation default if set.",
    "campus_arrival_date": (
        "Optional actual arrival timestamp. "
        "Enter as text, such as 2026-09-01T09:30:00. "
        "Local timestamps use the campus timezone."
    ),
    "building_code": "Existing institutional building code.",
    "role": "BUILDING_STAFF or BUILDING_MANAGER.",
    "bio": "Optional biography. Maximum 300 characters.",
}


def _csv_template(columns: tuple[str, ...]) -> bytes:
    """Generate a UTF-8 CSV template compatible with Excel."""
    output = StringIO(newline="")

    writer = csv.writer(output)
    writer.writerow(columns)

    return output.getvalue().encode("utf-8-sig")


def _xlsx_template(
    kind: str,
    columns: tuple[str, ...],
) -> bytes:
    """Generate a workbook containing a roster and instructions."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()

    try:
        worksheet = workbook.active

        worksheet.title = (
            "Students"
            if kind == "students"
            else "Staff"
        )

        worksheet.append(list(columns))

        worksheet.freeze_panes = "A2"
        worksheet.row_dimensions[1].height = 25

        for index, name in enumerate(columns, start=1):
            letter = get_column_letter(index)

            dimension = worksheet.column_dimensions[letter]

            dimension.width = max(
                18,
                len(name) + 4,
            )

            # Treat values as text by default so Excel does not
            # automatically remove leading zeroes or reinterpret
            # institutional identifiers as scientific notation.
            dimension.number_format = "@"

            cell = worksheet.cell(
                row=1,
                column=index,
            )

            cell.font = Font(
                bold=True,
                color="FFFFFF",
            )

            cell.fill = PatternFill(
                fill_type="solid",
                fgColor="334155",
            )

            cell.alignment = Alignment(
                vertical="center",
            )

        instructions = workbook.create_sheet(
            "Instructions",
        )

        instructions.append(
            ["Field", "Instructions"],
        )

        for field_name in columns:
            instructions.append([
                field_name,
                FIELD_INSTRUCTIONS[field_name],
            ])

        instructions.append([
            "Important",
            "Enter records in the first worksheet only. "
            "Do not insert titles above the column headers.",
        ])

        instructions.append([
            "Credentials",
            "Do not supply passwords. "
            "The system generates temporary claim credentials.",
        ])

        instructions.append([
            "Formulas",
            "Replace formulas in imported columns "
            "with their calculated values.",
        ])

        instructions.append([
            "Institutional references",
            "Academic years, programs, campuses and buildings "
            "must already exist in the DMS.",
        ])

        instructions.append([
            "Batch defaults",
            "Explicit row values override creation defaults. Default buildings apply "
            "only to their own campus. Batch reference mappings may link alternate names "
            "to existing records. A target check-in date checks readiness only.",
        ])

        instructions.freeze_panes = "A2"

        instructions.column_dimensions["A"].width = 30
        instructions.column_dimensions["B"].width = 95

        for cell in instructions[1]:
            cell.font = Font(
                bold=True,
                color="FFFFFF",
            )

            cell.fill = PatternFill(
                fill_type="solid",
                fgColor="334155",
            )

        for row in instructions.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(
                    vertical="top",
                    wrap_text=True,
                )

        output = BytesIO()

        workbook.save(output)

        return output.getvalue()

    finally:
        workbook.close()


def generate_import_template(
    *,
    kind: str,
    file_format: str = "xlsx",
    advanced: bool = False,
) -> bytes:
    """
    Generate an empty institutional roster template.

    Real institutional records and credentials are never included.
    """
    kind = normalize_kind(kind)
    file_format = file_format.strip().lower()

    columns = template_columns(kind, advanced=advanced)

    if file_format == "csv":
        return _csv_template(columns)

    if file_format == "xlsx":
        return _xlsx_template(
            kind,
            columns,
        )

    raise ValueError(
        "Unsupported import template format."
    )


def template_filename(
    *,
    kind: str,
    file_format: str,
    advanced: bool = False,
) -> str:
    """Return a controlled filename for a template download."""
    kind = normalize_kind(kind)
    file_format = file_format.strip().lower()

    if file_format not in {"csv", "xlsx"}:
        raise ValueError(
            "Unsupported import template format."
        )

    template_columns(kind, advanced=advanced)
    variant = "_advanced" if advanced else ""
    return f"dms_{kind}{variant}_import_template.{file_format}"
