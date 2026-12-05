from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from mask_data.core import Finding, detect, distinctive_value, mask_text, valid_tckn
from mask_data.pdf import MaskingError, mask_pdf
from mask_data.web import app
from mask_data.xlsx import mask_xlsx


class DistinctiveValueTests(unittest.TestCase):
    def test_short_low_entropy_tokens_are_not_rescanned(self) -> None:
        self.assertFalse(distinctive_value(Finding(0, 2, "IDENTIFIER", "AŞ")))
        self.assertFalse(distinctive_value(Finding(0, 1, "SEX", "E")))
        self.assertFalse(distinctive_value(Finding(0, 2, "AGE", "34")))
        self.assertFalse(distinctive_value(Finding(0, 3, "PERSON", "Ali")))

    def test_structured_values_are_rescanned(self) -> None:
        self.assertTrue(distinctive_value(Finding(0, 11, "TCKN", "10000000146")))
        self.assertTrue(distinctive_value(Finding(0, 6, "PATIENT_ID", "ABC123")))
        self.assertTrue(distinctive_value(Finding(0, 11, "IDENTIFIER", "HOSP12345")))
        self.assertTrue(distinctive_value(Finding(0, 16, "EMAIL", "ayse@example.com")))
        self.assertTrue(distinctive_value(Finding(0, 11, "PERSON", "Ayşe Yılmaz")))


def _build_table_pdf(page_rows):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    for x, y, text in page_rows:
        page.insert_text((x, y), text)
    payload = document.tobytes()
    document.close()
    return payload


class TableColumnTests(unittest.TestCase):
    def test_every_value_in_a_name_column_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "tablo.pdf"
            output = Path(directory) / "masked.pdf"
            rows = [(50, 100, "Doktor Adi"), (300, 100, "Plan Saati"), (450, 100, "Ilac Adi")]
            for index, (name, hour, drug) in enumerate(
                [("ALI VELI", "09:00", "MAGNEZYUM"), ("AYSE KAYA", "10:00", "SODYUM KLORUR"), ("MEHMET DEMIR", "11:00", "POTASYUM")]
            ):
                y = 120 + index * 20
                rows += [(50, y, name), (300, y, hour), (450, y, drug)]
            source.write_bytes(_build_table_pdf(rows))

            mask_pdf(source, output)

            with pymupdf.open(output) as masked:
                text = "\n".join(page.get_text() for page in masked)
            for name in ("ALI VELI", "AYSE KAYA", "MEHMET DEMIR"):
                self.assertNotIn(name, text)
            for drug in ("MAGNEZYUM", "SODYUM KLORUR", "POTASYUM"):
                self.assertIn(drug, text)

    def test_name_appended_to_a_timestamp_is_redacted(self) -> None:
        payload = _build_table_pdf([(50, 100, "12/08/2026 09:44:20ALI SAMED AYKILIC")])
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "kayit.pdf"
            output = Path(directory) / "masked.pdf"
            source.write_bytes(payload)
            mask_pdf(source, output)
            with pymupdf.open(output) as masked:
                text = "\n".join(page.get_text() for page in masked)
        self.assertNotIn("SAMED", text)
        self.assertNotIn("AYKILIC", text)
        self.assertIn("09:44:20", text)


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
            self.assertEqual(hidden["B1"].value, "[PERSON]")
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

            formats = client.get("/formats").json()
            self.assertIn(".docx", formats["extensions"])
            self.assertIn(".png", formats["extensions"])
            self.assertIn(".md", formats["extensions"])

            response = client.post(
                "/mask",
                files={"file": ("hasta-adi.pdf", payload, "application/pdf")},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["X-Mask-Redacted"], "1")
            self.assertTrue(response.content.startswith(b"%PDF-"))
            self.assertNotIn("hasta-adi", response.headers["content-disposition"])

    def test_dns_rebinding_host_is_blocked(self) -> None:
        import os
        from unittest import mock

        with TestClient(app) as client:
            blocked = client.get("/", headers={"host": "evil.example.com"})
            self.assertEqual(blocked.status_code, 403)
            localhost = client.get("/", headers={"host": "localhost:8765"})
            self.assertEqual(localhost.status_code, 200)

            with mock.patch.dict(os.environ, {"MASK_DATA_ALLOWED_HOSTS": "intranet.local"}):
                allowed = client.get("/", headers={"host": "intranet.local:8765"})
                self.assertEqual(allowed.status_code, 200)


if __name__ == "__main__":
    unittest.main()
