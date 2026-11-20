from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pymupdf

from mask_data.core import MaskPolicy, confidence_band, detect
from mask_data import ocr
from mask_data.pdf import mask_pdf


class Faz1DetectorTests(unittest.TestCase):
    def test_confidence_scores_and_bands(self) -> None:
        text = "T.C.: 10000000146\nHasta: Ayşe Yılmaz\nDr. Mehmet Kaya\n"
        findings = detect(text)
        by_kind = {item.kind: item for item in findings}
        self.assertGreaterEqual(by_kind["TCKN"].confidence, 0.90)
        self.assertEqual(confidence_band(by_kind["TCKN"].confidence), "high")
        self.assertGreaterEqual(by_kind["PERSON"].confidence, 0.80)

        strict = detect(text, policy=MaskPolicy(min_confidence=0.90))
        self.assertTrue(all(item.confidence >= 0.90 for item in strict))

    def test_ocr_fuzzy_tckn_repair(self) -> None:
        # 10000000146 with O instead of 0
        text = "Hasta No: 1O000000146\n"
        findings = detect(text)
        tckns = [item for item in findings if item.kind == "TCKN"]
        self.assertEqual(len(tckns), 1)
        self.assertEqual(tckns[0].source, "ocr_fuzzy")
        self.assertEqual(confidence_band(tckns[0].confidence), "medium")

    def test_turkish_suffix_stripping_in_names(self) -> None:
        text = "Hastamız Ahmet'in Demir ile görüşüldü.\n"
        findings = detect(text)
        persons = [item for item in findings if item.kind == "PERSON"]
        self.assertTrue(any("Ahmet'in Demir" in item.value for item in persons))

    def test_unlabelled_tr_address_detected(self) -> None:
        text = "Hasta ikametgahı: Atatürk Mah. Cumhuriyet Cad. No: 12 Kadıköy/İstanbul olarak beyan edildi.\n"
        findings = detect(text)
        self.assertTrue(any(item.kind == "ADDRESS" for item in findings))

    def test_dynamic_mask_all_dates_policy(self) -> None:
        text = "İşlem Tarihi: 14.05.2026\n"
        self.assertEqual(detect(text, policy=MaskPolicy(mask_all_dates=False)), [])
        with_dates = detect(text, policy=MaskPolicy(mask_all_dates=True))
        self.assertTrue(any(item.kind == "DATE" for item in with_dates))

    def test_real_hospital_enabiz_and_insurance_patterns(self) -> None:
        text = (
            "Protokol\nLNI0000000194770\nNumarası\n"
            "İZMİR ÖZEL EKOL KBB\nHASTANESİ\n"
            "Sigorta Şirketi: ALLİANZ SİGORTA A.Ş\n"
            "ADRES- TELEFON : KARŞIYAKAÇİĞLİ\n"
            "Dip.Tesc.No:87852\n"
            "Telefon No: 4443550\n"
            "Sigortalının Adı-Soyadı: SEVİM TOKTAŞ\n"
            "Sağlık Kuruluşu Adı: ÖZEL METROPOL HASTANESİ\n"
        )
        findings = detect(text)
        values = {item.value for item in findings}
        self.assertIn("LNI0000000194770", values)
        self.assertIn("87852", values)
        self.assertIn("4443550", values)
        self.assertIn("KARŞIYAKAÇİĞLİ", values)
        self.assertIn("SEVİM TOKTAŞ", values)
        self.assertTrue(any("EKOL KBB" in v and "HASTANESİ" in v for v in values))
        self.assertTrue(any("ALLİANZ SİGORTA" in v for v in values))
        self.assertTrue(any("METROPOL HASTANESİ" in v for v in values))

    def test_enabiz_hekim_column_with_tall_tani_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "enabiz.pdf"
            out = Path(tmp) / "masked.pdf"
            doc = pymupdf.open()
            page = doc.new_page(width=595, height=842)
            # Header
            page.insert_text((40, 100), "Tarih")
            page.insert_text((140, 100), "Tanı")
            page.insert_text((320, 100), "Klinik")
            page.insert_text((440, 100), "Hekim")
            # Row 1 (tall Tanı)
            page.insert_text((40, 130), "17.06.2020")
            page.insert_text((140, 130), "X40 OPIOID OLMAYAN")
            page.insert_text((140, 145), "ANALJEZIKLER VE")
            page.insert_text((140, 160), "MARUZ KALMA")
            page.insert_text((320, 130), "ACIL TIP")
            page.insert_text((440, 130), "SHAIR SHAH SAFA")
            # Row 2 (> 30pt below row 1 top, at y=210)
            page.insert_text((40, 210), "19.10.2026")
            page.insert_text((140, 210), "J30.2 RINIT")
            page.insert_text((320, 210), "KBB")
            page.insert_text((440, 210), "RAFIGA AHMADOVA")
            doc.save(src)
            doc.close()

            mask_pdf(src, out)
            with pymupdf.open(out) as masked:
                out_text = masked[0].get_text()
            self.assertNotIn("SHAIR SHAH SAFA", out_text)
            self.assertNotIn("RAFIGA AHMADOVA", out_text)
            self.assertIn("ACIL TIP", out_text)


class HybridPdfOcrTests(unittest.TestCase):
    @unittest.skipUnless(ocr.available(), "Tesseract OCR kurulu değil")
    def test_hybrid_pdf_with_native_text_and_large_image_runs_ocr(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            img_path = Path(directory) / "scan.png"
            pdf_path = Path(directory) / "hybrid.pdf"
            out_path = Path(directory) / "masked.pdf"

            image = Image.new("RGB", (800, 400), color=(255, 255, 255))
            draw = ImageDraw.Draw(image)
            draw.text((40, 80), "E-posta: hybrid@example.com", fill=(0, 0, 0), font=ImageFont.load_default(size=32))
            image.save(img_path)

            doc = pymupdf.open()
            page = doc.new_page(width=595, height=842)
            page.insert_text((40, 40), "Sayfa 1")
            page.insert_image(pymupdf.Rect(40, 80, 540, 380), filename=str(img_path))
            doc.save(pdf_path)
            doc.close()

            result = mask_pdf(pdf_path, out_path)
            self.assertGreaterEqual(result["redacted"], 1)
            self.assertIn("EMAIL", result["counts"])

    @unittest.skipUnless(ocr.available(), "Tesseract OCR kurulu değil")
    def test_skewed_and_shadowed_image_is_deskewed_and_redacted(self) -> None:
        from mask_data.image import mask_image

        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / "skewed.png"
            out = Path(directory) / "masked.png"

            image = Image.new("RGB", (900, 400), color=(240, 240, 240))
            draw = ImageDraw.Draw(image)
            font = ImageFont.load_default(size=36)
            draw.text((80, 120), "T.C.: 10000000146", fill=(20, 20, 20), font=font)
            draw.text((80, 190), "E-posta: scan@example.com", fill=(20, 20, 20), font=font)
            tilted = image.rotate(7, resample=Image.Resampling.BICUBIC, fillcolor=(230, 230, 230))
            tilted.save(src)

            angle = ocr.estimate_skew_angle(tilted.convert("L"))
            self.assertLess(abs(abs(angle) - 7.0), 2.5)

            result = mask_image(src, out)
            self.assertGreaterEqual(result["redacted"], 2)
            self.assertIn("TCKN", result["counts"])
            self.assertIn("EMAIL", result["counts"])
