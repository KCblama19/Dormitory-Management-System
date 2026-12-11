from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from apps.profiles.bulk_import.tabular import ImportFileError, read_import_rows


class ProfileImportFileTests(TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.columns = {"student_id", "first_name"}

    def test_csv_keeps_identifiers_and_names_and_handles_over_one_thousand_rows(self) -> None:
        path = self.folder / "students.csv"
        rows = [f"{number:06d},Élodie" for number in range(1, 1201)]
        path.write_text(
            "student_id,first_name\n" + "\n".join(rows), encoding="utf-8-sig"
        )

        result = read_import_rows(path, columns=self.columns, required=self.columns)

        self.assertEqual(len(result), 1200)
        self.assertEqual(result[0].values, {"student_id": "000001", "first_name": "Élodie"})
        self.assertEqual(result[-1].number, 1201)

    def test_csv_rejects_duplicate_column_names(self) -> None:
        path = self.folder / "students.csv"
        path.write_text("student_id,student_id,first_name\n000001,2,Élodie\n", encoding="utf-8")

        with self.assertRaisesRegex(ImportFileError, "unique"):
            read_import_rows(path, columns=self.columns, required=self.columns)

    def test_csv_rejects_missing_required_headers(self) -> None:
        path = self.folder / "students.csv"
        path.write_text("student_id\n000001\n", encoding="utf-8")

        with self.assertRaisesRegex(ImportFileError, "first_name"):
            read_import_rows(path, columns=self.columns, required=self.columns)

    def test_csv_reports_an_extra_cell_without_losing_subsequent_rows(self) -> None:
        path = self.folder / "students.csv"
        path.write_text(
            "student_id,first_name\n000001,Élodie,extra\n000002,Amara\n", encoding="utf-8"
        )

        bad_row, good_row = read_import_rows(path, columns=self.columns, required=self.columns)

        self.assertEqual(bad_row.number, 2)
        self.assertTrue(bad_row.error)
        self.assertEqual(good_row.values["student_id"], "000002")

    @skipUnless(find_spec("openpyxl"), "Excel support requires openpyxl.")
    def test_xlsx_selects_a_named_sheet_and_reports_formulas(self) -> None:
        from openpyxl import Workbook

        path = self.folder / "students.xlsx"
        workbook = Workbook()
        workbook.active.title = "Notes"
        worksheet = workbook.create_sheet("Students")
        worksheet.append(["student_id", "first_name", "notes"])
        worksheet.append(["001", "Amara", "=1+1"])
        worksheet.append(["002", "=1+1", ""])
        workbook.save(path)
        workbook.close()

        first, second = read_import_rows(
            path, columns=self.columns, required=self.columns, sheet="Students"
        )

        self.assertEqual(first.values, {"student_id": "001", "first_name": "Amara"})
        self.assertEqual(second.number, 3)
        self.assertIn("formulas", second.error)

    @skipUnless(find_spec("openpyxl"), "Excel support requires openpyxl.")
    def test_xlsx_reads_over_one_thousand_rows(self) -> None:
        from openpyxl import Workbook

        path = self.folder / "students.xlsx"
        workbook = Workbook(write_only=True)
        worksheet = workbook.create_sheet("Students")
        worksheet.append(["student_id", "first_name"])
        for number in range(1, 1201):
            worksheet.append([f"{number:06d}", "Amara"])
        workbook.save(path)
        workbook.close()

        result = read_import_rows(path, columns=self.columns, required=self.columns)

        self.assertEqual(len(result), 1200)
        self.assertEqual(result[0].values["student_id"], "000001")
        self.assertEqual(result[-1].values["student_id"], "001200")

    @skipUnless(
        find_spec("openpyxl"),
        "Excel support requires openpyxl.",
    )
    def test_xlsx_rejects_numeric_institutional_identifiers(self):
        from openpyxl import Workbook

        path = self.folder / "numeric-identifiers.xlsx"

        workbook = Workbook()

        worksheet = workbook.active

        worksheet.append([
            "student_id",
            "first_name",
        ])

        worksheet.append([
            12345,
            "Numeric identifier",
        ])

        worksheet.append([
            "0000012345",
            "Text identifier",
        ])

        workbook.save(path)
        workbook.close()

        first, second = read_import_rows(
            path,
            columns=self.columns,
            required=self.columns,
        )

        self.assertIn(
            "stored as text",
            first.error,
        )

        self.assertFalse(second.error)

        self.assertEqual(
            second.values["student_id"],
            "0000012345",
        )

    def test_malformed_row_preserves_identifiable_source_data(self):
        path = self.folder / "malformed-rows.csv"

        path.write_text(
            "student_id,first_name\n"
            "000001,Amara,unexpected\n"
            "000002,Daniel\n",
            encoding="utf-8",
        )

        first, second = read_import_rows(
            path,
            columns=self.columns,
            required=self.columns,
        )

        self.assertTrue(first.error)

        self.assertEqual(
            first.values["student_id"],
            "000001",
        )

        self.assertEqual(
            first.number,
            2,
        )

        self.assertFalse(second.error)

    @skipUnless(
        find_spec("openpyxl"),
        "Excel support requires openpyxl.",
    )
    def test_formula_error_preserves_valid_identifier(self):
        from openpyxl import Workbook

        path = self.folder / "formula-error.xlsx"

        workbook = Workbook()

        worksheet = workbook.active

        worksheet.append([
            "student_id",
            "first_name",
        ])

        worksheet.append([
            "000001",
            "=1+1",
        ])

        workbook.save(path)
        workbook.close()

        result = read_import_rows(
            path,
            columns=self.columns,
            required=self.columns,
        )[0]

        self.assertIn(
            "formulas",
            result.error,
        )

        self.assertEqual(
            result.values["student_id"],
            "000001",
        )

        self.assertIsNone(
            result.values["first_name"],
        )
        