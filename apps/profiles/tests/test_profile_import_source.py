
"""Regression tests for bounded roster parsing and column mapping."""

import csv
import hashlib

from dataclasses import replace
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from openpyxl import Workbook, load_workbook

from apps.profiles.bulk_import.limits import (
    DEFAULT_IMPORT_LIMITS,
)

from apps.profiles.bulk_import.schema import (
    allowed_columns,
    suggest_column_mapping,
    template_columns,
)

from apps.profiles.bulk_import.tabular import (
    ImportFileError,
    map_source_rows,
    read_import_source,
    read_import_rows,
)

from apps.profiles.bulk_import.templates import (
    FIELD_INSTRUCTIONS,
    generate_import_template,
    template_filename,
)


class ProfileImportSourceTests(SimpleTestCase):
    """Exercise source-file handling without database writes."""

    def setUp(self):
        directory = TemporaryDirectory()

        self.addCleanup(directory.cleanup)

        self.folder = Path(directory.name)

    def write_csv(self, content):
        path = self.folder / "roster.csv"

        path.write_text(
            content,
            encoding="utf-8",
        )

        return path

    def write_xlsx(self, rows):
        path = self.folder / "roster.xlsx"

        workbook = Workbook()

        try:
            for row in rows:
                workbook.active.append(row)

            workbook.save(path)

        finally:
            workbook.close()

        return path

    def test_source_contains_file_provenance(self):
        path = self.write_csv(
            "Student Number,Given Name\n"
            "000001,Amara\n"
        )

        source = read_import_source(path)

        self.assertEqual(
            source.filename,
            "roster.csv",
        )

        self.assertEqual(
            source.file_format,
            "CSV",
        )

        self.assertEqual(
            source.size_bytes,
            len(path.read_bytes()),
        )

        self.assertEqual(
            source.sha256,
            hashlib.sha256(
                path.read_bytes()
            ).hexdigest(),
        )

        self.assertEqual(
            source.headers,
            ("student number", "given name"),
        )

    def test_file_size_limit(self):
        path = self.write_csv(
            "student_id,first_name\n"
            "000001,Amara\n"
        )

        limits = replace(
            DEFAULT_IMPORT_LIMITS,
            max_file_bytes=10,
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "file size",
        ):
            read_import_source(
                path,
                limits=limits,
            )

    def test_record_limit(self):
        path = self.write_csv(
            "student_id,first_name\n"
            "000001,Amara\n"
            "000002,Daniel\n"
        )

        limits = replace(
            DEFAULT_IMPORT_LIMITS,
            max_rows=1,
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "maximum number of records",
        ):
            read_import_source(
                path,
                limits=limits,
            )

    def test_scan_limit_includes_blank_lines(self):
        path = self.write_csv(
            "student_id\n"
            "\n\n\n"
            "000001\n"
        )

        limits = replace(
            DEFAULT_IMPORT_LIMITS,
            max_scan_rows=3,
        )

        with self.assertRaises(ImportFileError):
            read_import_source(
                path,
                limits=limits,
            )

    def test_column_limit(self):
        path = self.write_csv(
            "student_id,first_name,last_name\n"
            "000001,Amara,Mensah\n"
        )

        limits = replace(
            DEFAULT_IMPORT_LIMITS,
            max_columns=2,
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "too many columns",
        ):
            read_import_source(
                path,
                limits=limits,
            )

    def test_excessive_cell_text_rejects_only_affected_row(self):
        path = self.write_csv(
            "student_id,first_name\n"
            "000001," + ("A" * 100) + "\n"
            "000002,Daniel\n"
        )

        limits = replace(
            DEFAULT_IMPORT_LIMITS,
            max_cell_chars=30,
        )

        columns = {
            "student_id",
            "first_name",
        }

        first, second = read_import_rows(
            path,
            columns=columns,
            required=columns,
            limits=limits,
        )

        self.assertTrue(first.error)
        self.assertFalse(second.error)

        self.assertEqual(
            first.values["student_id"],
            "000001",
        )

    def test_csv_preserves_physical_line_numbers(self):
        path = self.write_csv(
            "student_id,bio\n"
            '000001,"First line\nSecond line"\n'
            "000002,Another student\n"
        )

        source = read_import_source(path)

        self.assertEqual(
            [row.number for row in source.rows],
            [2, 4],
        )

    def test_invalid_utf8_is_rejected(self):
        path = self.folder / "invalid.csv"

        path.write_bytes(
            b"student_id,first_name\n001,\xff\n"
        )

        with self.assertRaises(ImportFileError):
            read_import_source(path)

    def test_non_excel_content_with_xlsx_extension_is_rejected(self):
        path = self.folder / "invalid.xlsx"

        path.write_text(
            "Not an Excel workbook.",
            encoding="utf-8",
        )

        with self.assertRaises(ImportFileError):
            read_import_source(path)

    def test_xlsx_decompressed_size_limit(self):
        path = self.write_xlsx([
            ["student_id"],
            ["000001"],
        ])

        limits = replace(
            DEFAULT_IMPORT_LIMITS,
            max_uncompressed_bytes=100,
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "decompressed",
        ):
            read_import_source(
                path,
                limits=limits,
            )

    def test_xlsx_sparse_row_range_is_rejected(self):
        path = self.folder / "sparse.xlsx"

        workbook = Workbook()

        try:
            worksheet = workbook.active

            worksheet["A1"] = "student_id"
            worksheet["A1000000"] = "000001"

            workbook.save(path)

        finally:
            workbook.close()

        with self.assertRaisesRegex(
            ImportFileError,
            "row range",
        ):
            read_import_source(path)

    def test_xlsx_far_column_is_rejected(self):
        path = self.folder / "wide.xlsx"

        workbook = Workbook()

        try:
            worksheet = workbook.active

            worksheet["A1"] = "student_id"
            worksheet["XFD2"] = "000001"

            workbook.save(path)

        finally:
            workbook.close()

        with self.assertRaisesRegex(
            ImportFileError,
            "column range",
        ):
            read_import_source(path)

    def test_source_representation_excludes_roster_values(self):
        path = self.write_csv(
            "student_id,first_name\n"
            "000001,PrivateStudentName\n"
        )

        source = read_import_source(path)

        self.assertNotIn(
            "PrivateStudentName",
            repr(source),
        )

        self.assertNotIn(
            "PrivateStudentName",
            repr(source.rows[0]),
        )

    def test_aliases_are_suggested_for_existing_rosters(self):
        source = read_import_source(
            self.write_csv(
                "Student Number,Given Name,Family Name,DOB,Sex,Country\n"
                "000001,Amara,Mensah,2003-04-08,Male,Liberia\n"
            )
        )

        mapping = suggest_column_mapping(
            "students",
            source.headers,
        )

        self.assertEqual(
            mapping,
            {
                "student_id": "student number",
                "first_name": "given name",
                "last_name": "family name",
                "date_of_birth": "dob",
                "gender": "sex",
                "nationality": "country",
            },
        )

    def test_ambiguous_header_is_not_selected_automatically(self):
        mapping = suggest_column_mapping(
            "students",
            (
                "student number",
                "registration number",
                "given name",
            ),
        )

        self.assertNotIn(
            "student_id",
            mapping,
        )

        self.assertEqual(
            mapping["first_name"],
            "given name",
        )

    def test_mapping_preserves_leading_zeroes(self):
        source = read_import_source(
            self.write_csv(
                "Student Number,Given Name\n"
                "000001,Amara\n"
            )
        )

        rows = map_source_rows(
            source,
            mapping={
                "student_id": "student number",
                "first_name": "given name",
            },
            columns=allowed_columns("students"),
            required={"student_id", "first_name"},
        )

        self.assertEqual(
            rows[0].values,
            {
                "student_id": "000001",
                "first_name": "Amara",
            },
        )

        self.assertFalse(rows[0].error)

    def test_mapping_cannot_import_protected_fields(self):
        source = read_import_source(
            self.write_csv(
                "Student Number,Password\n"
                "000001,ExamplePassword\n"
            )
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "unsupported DMS field",
        ):
            map_source_rows(
                source,
                mapping={
                    "student_id": "student number",
                    "password": "password",
                },
                columns=allowed_columns("students"),
                required={"student_id"},
            )

    def test_one_source_column_cannot_map_twice(self):
        source = read_import_source(
            self.write_csv(
                "Student Number,Name\n"
                "000001,Amara\n"
            )
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "multiple DMS fields",
        ):
            map_source_rows(
                source,
                mapping={
                    "student_id": "student number",
                    "first_name": "name",
                    "last_name": "name",
                },
                columns=allowed_columns("students"),
                required={"student_id"},
            )

    def test_missing_required_mapping_is_rejected(self):
        source = read_import_source(
            self.write_csv(
                "Name\n"
                "Amara\n"
            )
        )

        with self.assertRaisesRegex(
            ImportFileError,
            "student_id",
        ):
            map_source_rows(
                source,
                mapping={"first_name": "name"},
                columns=allowed_columns("students"),
                required={"student_id"},
            )

    def test_numeric_excel_identifier_is_rejected_after_mapping(self):
        source = read_import_source(
            self.write_xlsx([
                ["Student Number", "Name"],
                [12345, "Amara"],
            ])
        )

        rows = map_source_rows(
            source,
            mapping={
                "student_id": "student number",
                "first_name": "name",
            },
            columns=allowed_columns("students"),
            required={"student_id"},
        )

        self.assertIn(
            "stored as text",
            rows[0].error,
        )


class ProfileImportTemplateTests(SimpleTestCase):
    """Verify generated templates are safe and structurally usable."""

    def test_standard_and_advanced_student_contracts(self):
        standard = (
            "student_id first_name middle_name last_name date_of_birth gender nationality "
            "account_email campus building campus_start_date"
        ).split()
        legacy = (
            "student_id first_name middle_name last_name date_of_birth gender nationality "
            "account_email admission_status eligibility_status academic_year program_code "
            "year_of_study enrollment_start_date expected_graduation_date university_code "
            "campus_code building_id campus_start_date campus_arrival_date bio"
        ).split()
        self.assertEqual(template_columns("students"), tuple(standard))
        advanced = (
            *legacy, "campus", "building", "building_code", "reference_program",
            "admission_cohort", "reference_year_of_study", "reference_expected_graduation_date",
        )
        self.assertEqual(template_columns("students", advanced=True), advanced)
        self.assertEqual(
            suggest_column_mapping("students", standard), {column: column for column in standard},
        )
        self.assertEqual(
            suggest_column_mapping("students", advanced), {column: column for column in advanced},
        )
        for kind, variant, columns in (
            ("students", False, tuple(standard)), ("students", True, advanced),
            ("staff", False, template_columns("staff")),
        ):
            with self.subTest(kind=kind, advanced=variant):
                self.assertTrue(all(FIELD_INSTRUCTIONS.get(column) for column in columns))
                content = generate_import_template(kind=kind, file_format="xlsx", advanced=variant)
                workbook = load_workbook(BytesIO(content))
                try:
                    self.assertEqual(tuple(cell.value for cell in workbook.active[1]), columns)
                    self.assertEqual(workbook.active.column_dimensions["A"].number_format, "@")
                    self.assertEqual(workbook.active.max_row, 1)
                finally:
                    workbook.close()

    def test_csv_template_uses_expected_headers(self):
        for kind in ("students", "staff"):
            with self.subTest(kind=kind):
                content = generate_import_template(
                    kind=kind,
                    file_format="csv",
                )

                rows = list(
                    csv.reader(
                        StringIO(
                            content.decode("utf-8-sig"),
                        )
                    )
                )

                self.assertEqual(
                    rows,
                    [list(template_columns(kind))],
                )

    def test_xlsx_template_preserves_text_identifier_format(self):
        content = generate_import_template(
            kind="students",
            file_format="xlsx",
        )

        workbook = load_workbook(
            BytesIO(content),
        )

        try:
            worksheet = workbook["Students"]

            self.assertEqual(
                worksheet.column_dimensions["A"].number_format,
                "@",
            )

            self.assertEqual(
                worksheet["A1"].value,
                "student_id",
            )

            self.assertEqual(
                worksheet.max_row,
                1,
            )

            self.assertIn(
                "Instructions",
                workbook.sheetnames,
            )

        finally:
            workbook.close()

    def test_template_excludes_password_and_privilege_columns(self):
        for kind in ("students", "staff"):
            columns = template_columns(kind)

            self.assertNotIn(
                "password",
                columns,
            )

            self.assertNotIn(
                "is_superuser",
                columns,
            )

            self.assertNotIn(
                "is_claimed",
                columns,
            )

    def test_template_filename(self):
        self.assertEqual(
            template_filename(
                kind="students",
                file_format="xlsx",
            ),
            "dms_students_import_template.xlsx",
        )

    def test_unsupported_template_format_is_rejected(self):
        with self.assertRaises(ValueError):
            generate_import_template(
                kind="students",
                file_format="exe",
            )
