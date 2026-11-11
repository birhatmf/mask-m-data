"""Synthetic fixtures only. Never copy patient data into the test suite."""
from pathlib import Path
import tempfile
import unittest

import pymupdf
import zxingcpp
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from mask_data.core import detect, mask_text
from mask_data.pdf import _barcode_rectangles, _extract, mask_pdf
from mask_data.web import app
from mask_data.xlsx import mask_xlsx


class HospitalFormatsTests(unittest.TestCase):
    def test_label_variants(self):
        groups = {
            "PERSON": (
                ["Adı/Soyadı", "Ad / Soyad", "ADI SOYADI", "Adı, Soyadı", "Hastanın Adı Soyadı", "Hasta Adi-Soyadi", "Hasta Adı", "Anne Adı", "Baba Adı", "Refakatçi Adı", "Hasta Yakını Adı", "Verici Ad Soyad", "Alıcı Adı Soyadı", "Patient Name", "Full Name"],
                "AYŞE ÖRNEK",
            ),
            "BIRTH_DATE": (["Doğum Tarihi", "DOGUM TARIHI", "Doğ.Tar.", "D. Tarihi", "D.T.", "Date of Birth", "DOB"], "01.02.1990"),
            "TCKN": (["T.C. Kimlik No", "TC Kimlik", "T.C.", "TCKN", "Kimlik No", "Hasta T.C. Kimlik No"], "12*******34"),
            "PATIENT_ID": (["Protokol No", "Protokol / Dosya / İşlem No", "Biyopsi/Sitoloji No", "Rapor Numarası", "Erişim Numarası", "Accession Number", "Örnek No", "Numune No", "Hasta Hücre Numune No", "Verici Protokol No", "Takip No", "Barkot No", "Dosya No."], "ABC-123 / 2024"),
            "IDENTIFIER": (["Pasaport No", "Yabancı Kimlik Numarası", "YUPASS No", "SGK Sicil No", "Sigorta No", "Rapor Doğrulama Kodu", "GUID"], "AB123456"),
            "PHONE": (["Cep Telefonu", "Hasta Telefonu", "Ev Telefonu", "Tel", "Telefon No"], "0 (212) 555 12 34"),
        }
        for kind, (labels, value) in groups.items():
            for label in labels:
                for separator in (": ", "\n", " :\n"):
                    with self.subTest(label=label, separator=separator):
                        text = f"{label}{separator}{value}\nTanı: Rutin kontrol\n"
                        self.assertIn((kind, value), [(f.kind, f.value) for f in detect(text)])
                        self.assertNotIn(value, mask_text(text))
                        self.assertIn("Tanı: Rutin kontrol", mask_text(text))

    def test_combined_fields_and_clinical_boundaries(self):
        cases = [
            ("Adı/Soyadı: DENİZ ÖRNEK Cinsiyet: Erkek\nDoğum Tarihi: 1990-02-01\nTarih: 19.05.2024", ["DENİZ ÖRNEK", "Erkek", "1990-02-01"], ["19.05.2024"]),
            ("Hastanın Adı, Soyadı: AY*** ÖR*** Protokol/Dosya/İşlem No: 213 / 909090\nTC Kimlik: 12345678901", ["AY*** ÖR***", "213 / 909090", "12345678901"], ["Protokol/Dosya/İşlem No"]),
            ("Doğum Tarihi / Cinsiyeti / Yaş: 01.02.1990 / KADIN / 34\nRapor Tarihi: 19.05.2024", ["01.02.1990", "KADIN", "34"], ["19.05.2024"]),
            ("Cinsiyet / Doğ.Tar. / Yaş: Kadın / 01.02.1990 / 34", ["Kadın", "01.02.1990"], []),
            ("Adı/Soyadı: Ayşe Örnek Doktor Adı Soyadı: Selim Hekim\nBulgular: Normal", ["Ayşe Örnek", "Selim Hekim"], ["Bulgular: Normal"]),
            ("Adres: Örnek Mahallesi\nTest Sokak No: 12\nKadıköy / İstanbul\nTanı: Kontrol", ["Örnek Mahallesi", "Test Sokak", "Kadıköy"], ["Tanı: Kontrol"]),
            ("Hasta Adı Soyadı: Ayşe Örnek\n\nAyşe Örnek için kontrol önerildi.", ["Ayşe Örnek"], ["için kontrol önerildi."]),
            ("Doğum Tarihi: 1 Şubat 1990\nMuayene Tarihi: 19.05.2024", ["1 Şubat 1990"], ["19.05.2024"]),
            ("Adı/Soyadı：\u00a0AYŞE ÖRNEK\nDoğum Tarihi: 01 / 02 / 1990", ["AYŞE ÖRNEK", "01 / 02 / 1990"], []),
        ]
        for text, secrets, clinical in cases:
            with self.subTest(text=text):
                masked = mask_text(text)
                for value in secrets:
                    self.assertNotIn(value, masked)
                for value in clinical:
                    self.assertIn(value, masked)
        clinical = "Tarih: 19.05.2024\nALT 37.8 U/L 5 - 45\nAlbümin 48,5 g/L 37 - 53\nKan Grubu: A Rh+\nDoktor Adı Soyadı: Selim Hekim\nLaboratuvar Ruhsat No: 502/02"
        masked_clinical = mask_text(clinical)
        for kept in ("Tarih: 19.05.2024", "ALT 37.8 U/L 5 - 45", "Kan Grubu: A Rh+", "Laboratuvar Ruhsat No: 502/02", "Doktor Adı Soyadı: [PROVIDER]"):
            self.assertIn(kept, masked_clinical)
        self.assertNotIn("Selim Hekim", masked_clinical)

    def test_pdf_columns_character_bounds_and_repetition(self):
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "input.pdf", Path(directory) / "output.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            # Deliberately column-major stream order, separate label/value objects.
            page.insert_text((40, 60), "Adi/Soyadi:")
            page.insert_text((40, 85), "Dogum Tarihi:")
            page.insert_text((140, 60), "DENIZ ORNEK")
            page.insert_text((140, 85), "01.02.1990")
            page.insert_text((320, 60), "Cinsiyet:Erkek")
            page.insert_text((320, 85), "Tarih:19.05.2024")
            page.insert_text((40, 130), "Hasta Adi Soyadi")
            page.insert_text((280, 130), "TC Kimlik No")
            page.insert_text((40, 155), "AYSE TEST")
            page.insert_text((280, 155), "12*******34")
            page.insert_text((40, 200), "ALT 37.8 U/L Referans: 5 - 45")
            # Value joined to its label in one PDF word: preserve the label.
            page.insert_text((40, 240), "RaporNo:AB987654")
            page.insert_text((40, 270), "Yas: 34")
            page.insert_text((40, 290), "AST 34 U/L")
            page = doc.new_page()
            page.insert_text((40, 60), "DENIZ ORNEK")
            page.insert_text((40, 85), "AYSE TEST")
            page.insert_text((40, 110), "Bulgular: Normal")
            doc.set_toc([[1, "DENIZ ORNEK", 1]])
            doc.save(source)
            doc.close()
            result = mask_pdf(source, output)
            self.assertGreaterEqual(result["redacted"], 8)
            with pymupdf.open(output) as masked:
                text, _ = _extract(masked)
                for value in ("DENIZ", "ORNEK", "AYSE", "TEST", "12*******34", "01.02.1990", "Erkek", "AB987654"):
                    self.assertNotIn(value, text)
                for value in ("Cinsiyet:", "Tarih:19.05.2024", "RaporNo:", "ALT 37.8", "AST 34 U/L", "Bulgular: Normal"):
                    self.assertIn(value, text)
                self.assertFalse(masked.get_toc())

    def test_qr_and_barcode_removal(self):
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "input.pdf", Path(directory) / "output.pdf"
            doc = pymupdf.open()
            for rotation in (0, 90):
                page = doc.new_page()
                page.insert_text((40, 50), "ALT 37.8 U/L")
                for index, format_ in enumerate((zxingcpp.BarcodeFormat.QRCode, zxingcpp.BarcodeFormat.Code128)):
                    code = zxingcpp.create_barcode("SYNTHETIC-RECORD-123456", format_)
                    image = memoryview(code.to_image(scale=3))
                    height, width = image.shape
                    pixmap = pymupdf.Pixmap(pymupdf.csGRAY, width, height, image.tobytes(), False)
                    y = 100 + index * 170
                    page.insert_image(pymupdf.Rect(40, y, 40 + min(400, width), y + min(130, height)), pixmap=pixmap)
                page.set_rotation(rotation)
            doc.save(source)
            doc.close()
            result = mask_pdf(source, output)
            self.assertEqual(result["counts"]["BARCODE"], 4)
            with pymupdf.open(output) as masked:
                for page in masked:
                    self.assertEqual(_barcode_rectangles(page), [])
                    self.assertIn("ALT 37.8 U/L", page.get_text())

    def test_spreadsheet_shared_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "input.xlsx", Path(directory) / "output.xlsx"
            book = Workbook()
            sheet = book.active
            sheet.append(["Adı/Soyadı", "DENİZ ÖRNEK"])
            sheet.append(["Protokol / Dosya / İşlem No", "AB123 / 2024"])
            sheet.append(["Cinsiyet", "Erkek"])
            sheet.append(["ALT", 37.8])
            book.save(source)
            book.close()
            mask_xlsx(source, output)
            book = load_workbook(output)
            self.assertEqual(book.active.cell(1, 2).value, "[PERSON]")
            self.assertEqual(book.active.cell(2, 2).value, "[LABELLED_VALUE]")
            self.assertEqual(book.active.cell(3, 2).value, "[LABELLED_VALUE]")
            self.assertEqual(book.active["B4"].value, 37.8)
            self.assertEqual(book.active["A4"].value, "ALT")
            book.close()

    def test_upload_uses_hospital_rules(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((40, 50), "Adi/Soyadi: DENIZ ORNEK")
        page.insert_text((40, 75), "Dogum Tarihi: 01.02.1990")
        page.insert_text((40, 100), "ALT 37.8 U/L")
        payload = doc.tobytes()
        doc.close()
        with TestClient(app) as client:
            response = client.post("/mask", files={"file": ("synthetic.pdf", payload, "application/pdf")})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Mask-Redacted"], "2")
        with pymupdf.open(stream=response.content, filetype="pdf") as masked:
            self.assertNotIn("DENIZ", masked[0].get_text())
            self.assertIn("ALT 37.8 U/L", masked[0].get_text())
