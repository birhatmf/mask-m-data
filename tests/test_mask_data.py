from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from mask_data.core import detect, mask_text, valid_tckn
from mask_data.pdf import MaskingError, mask_pdf
from mask_data.web import app
from mask_data.xlsx import mask_xlsx


class MaskDataTests(unittest.TestCase):
    def test_rules(self) -> None:
        text = (
            "Hasta Adı Soyadı: Ayşe Yılmaz Doğum Tarihi: 01.02.1990\n"
            "Kabul No: ABC-9081\nT.C.: 10000000146\nE-posta: ayse@example.com\n"
        )
        self.assertTrue(valid_tckn("10000000146"))
        findings = detect(text)
        self.assertEqual(
            {item.kind for item in findings},
            {"PERSON", "BIRTH_DATE", "PATIENT_ID", "TCKN", "EMAIL"},
        )
        masked = mask_text(text, findings)
        for secret in (
            "Ayşe Yılmaz",
            "01.02.1990",
            "ABC-9081",
            "10000000146",
            "ayse@example.com",
        ):
            self.assertNotIn(secret, masked)

    def test_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "report.pdf"
            output = Path(directory) / "masked.pdf"
            document = pymupdf.open()
            page = document.new_page()
            page.insert_text((72, 72), "T.C. Kimlik No: 10000000146")
            page.insert_text((72, 92), "E-posta: ayse@example.com")
            document.set_metadata({"author": "Ayse Yilmaz"})
            document.save(source)
            document.close()

            result = mask_pdf(source, output)
            self.assertEqual(result["redacted"], 2)
            self.assertNotIn(source.name, json.dumps(result))
            with pymupdf.open(output) as masked:
                extracted = "\n".join(page.get_text() for page in masked)
                self.assertNotIn("10000000146", extracted)
                self.assertNotIn("ayse@example.com", extracted)
                self.assertFalse(masked.metadata.get("author"))
            with self.assertRaises(MaskingError):
                mask_pdf(source, source)

    def test_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "report.xlsx"
            output = Path(directory) / "masked.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["Ad Soyad", "Ayşe Yılmaz"])
            sheet.append(["Doğum Tarihi", date(1990, 2, 1)])
            sheet.append(["TCKN", 10000000146])
            sheet.append(["E-posta", "ayse@example.com"])
            sheet.append(["Kabul No", "ABC-9081"])
            sheet.sheet_state = "hidden"
            workbook.create_sheet("Görünür")
            workbook.properties.creator = "Ayşe Yılmaz"
            workbook.save(source)
            workbook.close()

            result = mask_xlsx(source, output)
            self.assertEqual(result["redacted"], 5)
            masked = load_workbook(output, data_only=False)
            hidden = masked.worksheets[0]
            self.assertEqual(hidden["B1"].value, "[LABELLED_VALUE]")
            self.assertEqual(hidden["B2"].value, "[LABELLED_VALUE]")
            self.assertEqual(hidden["B3"].value, "[TCKN]")
            self.assertEqual(hidden["B4"].value, "[EMAIL]")
            self.assertEqual(hidden["B5"].value, "[LABELLED_VALUE]")
            self.assertFalse(masked.properties.creator)
            masked.close()

    def test_web_upload(self) -> None:
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 72), "T.C. Kimlik No: 10000000146")
        payload = document.tobytes()
        document.close()

        with TestClient(app) as client:
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn("Klinik belge güvenliği", home.text)
            self.assertIn("frame-ancestors 'none'", home.headers["Content-Security-Policy"])
            self.assertEqual(home.headers["Cache-Control"], "no-store")

            response = client.post(
                "/mask",
                files={"file": ("hasta-adi.pdf", payload, "application/pdf")},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["X-Mask-Redacted"], "1")
            self.assertTrue(response.content.startswith(b"%PDF-"))
            self.assertNotIn("hasta-adi", response.headers["content-disposition"])


if __name__ == "__main__":
    unittest.main()
