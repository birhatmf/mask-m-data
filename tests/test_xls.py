"""Excel (.xls / .xlsm) maskeleme testleri."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import xlrd
import xlwt
from openpyxl import Workbook, load_workbook

from mask_data.formats import SUPPORTED_SUFFIXES
from mask_data.xls import mask_xls
from mask_data.xlsx import mask_xlsm


class ExcelMaskingTests(unittest.TestCase):
    def test_formats_include_excel(self) -> None:
        for extension in (".xlsx", ".xlsm", ".xls"):
            self.assertIn(extension, SUPPORTED_SUFFIXES)

    def test_xls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "rapor.xls"
            output = Path(directory) / "masked.xls"
            workbook = xlwt.Workbook()
            sheet = workbook.add_sheet("Rapor")
            rows = [
                ("Hasta Adı Soyadı", "Ayşe Yılmaz"),
                ("TCKN", 10000000146),
                ("E-posta", "ayse@example.com"),
                ("Adres", "Atatürk Mah. Cumhuriyet Cad. No: 12 Kadıköy/İstanbul"),
                ("ALT", 37.8),
            ]
            for row, (label, value) in enumerate(rows):
                sheet.write(row, 0, label)
                sheet.write(row, 1, value)
            hidden = workbook.add_sheet("Gizli")
            hidden.write(0, 0, "Ahmet Yılmaz")
            hidden.visibility = 1
            workbook.save(str(source))

            result = mask_xls(source, output)

            book = xlrd.open_workbook(str(output))
            sheets = {sh.name: sh for sh in book.sheets()}
            report = sheets["Rapor"]
            self.assertEqual(report.cell_value(0, 1), "[PERSON]")
            self.assertEqual(report.cell_value(1, 1), "[TCKN]")
            self.assertEqual(report.cell_value(2, 1), "[EMAIL]")
            self.assertEqual(report.cell_value(3, 1), "[LABELLED_VALUE]")
            self.assertEqual(report.cell_value(4, 0), "ALT")
            self.assertEqual(report.cell_value(4, 1), 37.8)
            self.assertEqual(sheets["Gizli"].cell_value(0, 0), "[PERSON]")
            self.assertEqual(sheets["Gizli"].visibility, 1)
            self.assertGreaterEqual(result["redacted"], 5)

    def test_xlsm(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "rapor.xlsm"
            output = Path(directory) / "masked.xlsm"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["Hasta Adı Soyadı", "Ayşe Yılmaz"])
            sheet.append(["TCKN", 10000000146])
            workbook.save(str(source))
            workbook.close()

            result = mask_xlsm(source, output)

            check = load_workbook(output, keep_vba=True)
            self.assertEqual(check.active["B1"].value, "[PERSON]")
            self.assertEqual(check.active["B2"].value, "[TCKN]")
            check.close()
            self.assertEqual(result["redacted"], 2)


if __name__ == "__main__":
    unittest.main()
