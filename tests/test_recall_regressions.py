"""Recall artışı, OCR-fuzzy kurallar, Türkçe ekli yayılım, belge hafızası ve anti-cascade testleri."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pymupdf
from docx import Document
from openpyxl import Workbook, load_workbook

from mask_data.core import MaskPolicy, detect, mask_text, valid_tr_iban
from mask_data.docx import mask_docx
from mask_data.pdf import mask_pdf
from mask_data.xlsx import mask_xlsx


class RecallAndPrecisionRegressionTests(unittest.TestCase):
    def test_tr_iban_and_ocr_fuzzy_phone_email_narrative_age(self) -> None:
        # Geçerli TR IBAN (Mod-97 == 1)
        iban = "TR33 0006 1005 1978 6457 8413 26"
        self.assertTrue(valid_tr_iban(iban))
        text = (
            f"Hesap: {iban}\n"
            "İletişim: O532 I23 45 67\n"
            "Mail: ornek @ hastane , com\n"
            "Öykü: 46 yaşındaki kadın hasta baş ağrısı ile başvurdu.\n"
        )
        findings = detect(text, policy=MaskPolicy(use_ner=False))
        kinds = {item.kind for item in findings}
        self.assertIn("IBAN", kinds)
        self.assertIn("PHONE", kinds)
        self.assertIn("EMAIL", kinds)
        self.assertIn("AGE", kinds)
        masked = mask_text(text, findings)
        self.assertNotIn("8413 26", masked)
        self.assertNotIn("O532", masked)
        self.assertNotIn("ornek", masked)
        self.assertNotIn("46 yaşındaki", masked)

    def test_turkish_inflected_suffix_propagation(self) -> None:
        text = (
            "Hasta Adı Soyadı: Nurer Akbilek\n"
            "Epikriz: Nurer Akbilek'e kontrol önerildi. Akbilekin tahlilleri temizdir. Nurer Akbilekten örnek alındı.\n"
        )
        masked = mask_text(text, policy=MaskPolicy(use_ner=False))
        self.assertNotIn("Nurer", masked)
        self.assertNotIn("Akbilek", masked)
        self.assertIn("tahlilleri temizdir", masked)

    def test_greedy_label_and_clinical_boundaries_do_not_cascade(self) -> None:
        text = (
            "Hastanın adı geçen ilaçlara alerjisi yoktur ve genel durumu iyidir.\n"
            "İlaç Adı: Parol 500 mg tablet\n"
            "Lezyon Konumu: Sağ üst lob anterior segment\n"
            "SOLUNUM MERKEZİ DEPRESYONU izlenmedi.\n"
            "Kontrol muayenesinde genel durumu iyidir.\n"
        )
        masked = mask_text(text, policy=MaskPolicy(use_ner=False))
        self.assertIn("ilaçlara alerjisi yoktur", masked)
        self.assertIn("Parol 500 mg", masked)
        self.assertIn("Sağ üst lob anterior segment", masked)
        self.assertIn("SOLUNUM MERKEZİ", masked)
        self.assertIn("genel durumu iyidir", masked)

    def test_docx_document_level_entity_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "epikriz.docx"
            out = Path(tmp) / "masked.docx"
            doc = Document()
            doc.add_paragraph("Hasta Adı Soyadı: Nurer Akbilek")
            doc.add_paragraph("Klinik not: Nurer Akbilek taburcu edildi; Akbilek'in kontrolü planlandı.")
            doc.save(src)

            mask_docx(src, out)
            check = Document(out)
            full_text = "\n".join(p.text for p in check.paragraphs)
            self.assertNotIn("Nurer", full_text)
            self.assertNotIn("Akbilek", full_text)
            self.assertIn("taburcu edildi", full_text)

    def test_xlsx_cross_sheet_entity_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "kayit.xlsx"
            out = Path(tmp) / "masked.xlsx"
            wb = Workbook()
            ws1 = wb.active
            ws1.title = "Kimlik"
            ws1.append(["Adı Soyadı", "Nurer Akbilek"])
            ws2 = wb.create_sheet("Notlar")
            ws2.append(["Açıklama", "Nurer Akbilek kontrole çağrıldı."])
            wb.save(src)
            wb.close()

            mask_xlsx(src, out)
            check = load_workbook(out)
            note = check["Notlar"]["B1"].value
            check.close()
            self.assertNotIn("Nurer", note)
            self.assertNotIn("Akbilek", note)
            self.assertIn("kontrole çağrıldı", note)

    def test_two_column_pdf_multiline_address_not_truncated_by_right_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "two_col.pdf"
            out = Path(tmp) / "masked.pdf"
            doc = pymupdf.open()
            page = doc.new_page(width=595, height=842)
            # Sol sütun: 2 satırlık adres, Sağ sütun: tetkik tarihleri
            page.insert_text((40, 100), "Adres")
            page.insert_text((110, 100), "Atatürk Mah. İnönü Cad.")
            page.insert_text((110, 115), "No: 14 Daire: 5 Kadıköy")
            page.insert_text((360, 100), "Tetkik Tarihi: 12.05.2026")
            page.insert_text((360, 115), "Onay Tarihi: 13.05.2026")
            doc.save(src)
            doc.close()

            mask_pdf(src, out)
            with pymupdf.open(out) as masked:
                out_text = masked[0].get_text()
            self.assertNotIn("Atatürk", out_text)
            self.assertNotIn("Kadıköy", out_text)
            self.assertIn("12.05.2026", out_text)
            self.assertIn("13.05.2026", out_text)

    def test_enabiz_ui_buttons_icd10_and_departments_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "enabiz_table.pdf"
            out = Path(tmp) / "masked.pdf"
            doc = pymupdf.open()
            page = doc.new_page(width=595, height=842)
            font_kwargs: dict[str, object] = {}
            ttf = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
            if ttf.is_file():
                page.insert_font(fontname="trfont", fontfile=str(ttf))
                font_kwargs = {"fontname": "trfont", "fontsize": 10}
            # Başlık satırı (4 sütun + sağda etiketsiz Detay Görüntüle buton sütunu)
            page.insert_text((30, 80), "Tarih", **font_kwargs)
            page.insert_text((110, 80), "Tanı", **font_kwargs)
            page.insert_text((260, 80), "Klinik", **font_kwargs)
            page.insert_text((360, 80), "Hekim", **font_kwargs)
            # Satır 1
            page.insert_text((30, 115), "12.04.2024", **font_kwargs)
            page.insert_text((110, 115), "Z02.1 - İŞE GİRME", **font_kwargs)
            page.insert_text((110, 130), "ÖNCESİ MUAYENE", **font_kwargs)
            page.insert_text((260, 115), "AİLE HEKİMLİĞİ", **font_kwargs)
            page.insert_text((360, 115), "DİLEK KAŞ", **font_kwargs)
            page.insert_text((495, 115), "Detay Görüntüle", **font_kwargs)
            # Satır 2
            page.insert_text((30, 165), "10.02.2023", **font_kwargs)
            page.insert_text((110, 165), "N76 - VAJEN VE", **font_kwargs)
            page.insert_text((110, 180), "VULVANIN DİĞER", **font_kwargs)
            page.insert_text((110, 195), "ENFLAMASYONU", **font_kwargs)
            page.insert_text((260, 165), "ACİL TIP", **font_kwargs)
            page.insert_text((360, 165), "AHMET CELAL GÜL", **font_kwargs)
            page.insert_text((495, 165), "Detay Görüntüle", **font_kwargs)
            doc.save(src)
            doc.close()

            mask_pdf(src, out)
            with pymupdf.open(out) as masked:
                out_text = masked[0].get_text()
            self.assertNotIn("DİLEK KAŞ", out_text)
            self.assertNotIn("AHMET CELAL", out_text)
            self.assertIn("Detay Görüntüle", out_text)
            self.assertIn("ACİL TIP", out_text)
            self.assertIn("İŞE GİRME", out_text)
            self.assertIn("VAJEN VE", out_text)

    def test_address_does_not_bleed_into_sikayet_anamnez_sections(self) -> None:
        text = (
            "HASTANIN ADI SOYADI : ÖRNEK HASTA\n"
            "ADRES- TELEFON : KARŞIYAKAÇİĞLİ\n"
            "ŞİKAYET BAŞLANGIÇ TARİHİ : 17.10.2026\n"
            "ŞİKAYETİ : BURUN TIKANIKLIĞI SON 1 AYDA ARTMIŞ NAZOSTERDEN FAYDA GÖRMÜYOR.\n"
            "FİZİKİ MUAYENE : HER İKİ ALT KONKA HİPERTROFİK\n"
            "Op.Dr. ÖRNEK DOKTOR\n"
        )
        masked = mask_text(text)
        self.assertNotIn("KARŞIYAKAÇİĞLİ", masked)
        self.assertNotIn("ÖRNEK HASTA", masked)
        self.assertNotIn("ÖRNEK DOKTOR", masked)
        self.assertIn("17.10.2026", masked)
        self.assertIn("BURUN TIKANIKLIĞI", masked)
        self.assertIn("FAYDA GÖRMÜYOR", masked)
        self.assertIn("ALT KONKA HİPERTROFİK", masked)

    def test_turkish_id_card_fields_mrz_and_prose_label_guards(self) -> None:
        id_text = (
            "TÜRKİYE CUMHURİYETİ KİMLİK KARTI\n"
            "T.C. Kimlik No / TR Identity No\n"
            "10000000146\n"
            "Soyadı / Surname\n"
            "ÖRNEK\n"
            "Adı / Given Name(s)\n"
            "DENİZ\n"
            "Doğum Tarihi / Date of Birth\n"
            "01.02.1990\n"
            "Seri No / Document No\n"
            "A12B34567\n"
            "Son Geçerlilik / Valid Until\n"
            "15.05.2034\n"
            "I<TURA12B345671<10000000146<<<\n"
            "9002014M3405156TUR<<<<<<<<<<<8\n"
            "ORNEK<<DENIZ<<<<<<<<<<<<<<<<<<\n"
            "Sosyal Güvenlik Kurumu kapsamında bölüm ve programlarında bilgi vermek yükümlülüğü vardır.\n"
        )
        masked = mask_text(id_text)
        for secret in ("10000000146", "ÖRNEK", "DENİZ", "01.02.1990", "A12B34567", "15.05.2034", "ORNEK<<DENIZ", "9002014M3405156TUR"):
            self.assertNotIn(secret, masked)
        self.assertIn("TÜRKİYE CUMHURİYETİ", masked)
        self.assertIn("Sosyal Güvenlik Kurumu", masked)
        self.assertIn("bölüm ve programlarında bilgi vermek", masked)


if __name__ == "__main__":
    unittest.main()
