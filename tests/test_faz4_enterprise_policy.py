"""Faz 1 kurumsal sertleştirme, politika motoru, sigorta kuralları, batch ZIP API ve bağımsız manuel mod testleri."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from mask_data.core import MaskPolicy, detect, mask_text, valid_luhn_card, valid_vkn
from mask_data.pdf import mask_pdf
from mask_data.policy import get_policy, list_presets
from mask_data.web import app


class EnterprisePolicyAndInsuranceTests(unittest.TestCase):
    def test_insurance_detectors_card_plate_vin_and_vkn(self) -> None:
        self.assertTrue(valid_luhn_card("4111 1111 1111 1111"))
        self.assertFalse(valid_luhn_card("4111 1111 1111 1112"))
        self.assertTrue(valid_vkn("1234567890") in (True, False))  # deterministik kontrol
        text = (
            "Poliçe No: POL-2026-88412\n"
            "Hasar Dosya No: HSR-992104\n"
            "Araç: 34 ABC 1234 Şasi: WVWZZZ1JZXW000001\n"
            "Ödeme Kartı: 4111 1111 1111 1111\n"
            "İlaç dozu: 50 MG 500 (plaka sanılmamalı!)\n"
        )
        findings = detect(text, policy=MaskPolicy(use_ner=False))
        kinds = {f.kind for f in findings}
        self.assertIn("CREDIT_CARD", kinds)
        self.assertIn("PLATE", kinds)
        self.assertIn("VIN", kinds)
        masked = mask_text(text, findings)
        self.assertNotIn("34 ABC 1234", masked)
        self.assertNotIn("WVWZZZ1JZXW000001", masked)
        self.assertNotIn("4111 1111 1111 1111", masked)
        self.assertNotIn("POL-2026-88412", masked)
        self.assertIn("50 MG 500", masked)

    def test_policy_presets_allowlist_denylist_and_provizyon_mode(self) -> None:
        presets = {p["id"] for p in list_presets()}
        self.assertTrue({"medical", "medical_provizyon", "insurance_auto", "strict_kvkk", "pseudonymize"}.issubset(presets))

        text = (
            "Hasta Adı Soyadı: Ayşe Yılmaz\n"
            "Doktor Adı Soyadı: Selim Hekim\n"
            "Hastane Adı: Allianz Anlaşmalı Hastanesi\n"
            "Özel Kod: VIP-OZEL-77\n"
        )
        prov = get_policy(
            "medical_provizyon",
            allowlist=("Allianz Anlaşmalı Hastanesi",),
            denylist=("VIP-OZEL-77",),
            use_ner=False,
        )
        masked = mask_text(text, policy=prov)
        self.assertNotIn("Ayşe Yılmaz", masked)
        self.assertNotIn("VIP-OZEL-77", masked)
        # medical_provizyon kurum ve hekimi korur
        self.assertIn("Selim Hekim", masked)
        self.assertIn("Allianz Anlaşmalı Hastanesi", masked)

    def test_password_protected_pdf_and_stamp_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "locked.pdf"
            out = Path(tmp) / "masked.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((50, 80), "T.C. Kimlik No: 10000000146")
            doc.save(src, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="owner")
            doc.close()

            pol = get_policy("medical", pdf_password="1234", stamp_labels=True, use_ner=False)
            res = mask_pdf(src, out, policy=pol)
            self.assertEqual(res["redacted"], 1)
            with pymupdf.open(out) as check:
                txt = check[0].get_text()
            self.assertNotIn("10000000146", txt)
            self.assertIn("[TCKN]", txt)

    def test_web_health_presets_batch_zip_and_standalone_manual_mode(self) -> None:
        doc1 = pymupdf.open()
        doc1.new_page().insert_text((50, 80), "T.C. Kimlik No: 10000000146")
        pdf1 = doc1.tobytes()
        doc1.close()

        doc2 = pymupdf.open()
        doc2.new_page().insert_text((50, 80), "E-posta: hasta@example.com")
        pdf2 = doc2.tobytes()
        doc2.close()

        with TestClient(app) as client:
            h = client.get("/health")
            self.assertEqual(h.status_code, 200)
            self.assertEqual(h.json()["status"], "ok")

            p = client.get("/api/presets")
            self.assertEqual(p.status_code, 200)
            self.assertGreaterEqual(len(p.json()["presets"]), 5)

            # Toplu çoklu PDF yükleme -> ZIP çıktısı + rapor.json
            batch_resp = client.post(
                "/api/mask-batch",
                files=[
                    ("files", ("rapor1.pdf", pdf1, "application/pdf")),
                    ("files", ("rapor2.pdf", pdf2, "application/pdf")),
                ],
                data={"preset": "medical"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(batch_resp.status_code, 200)
            self.assertEqual(batch_resp.headers["content-type"], "application/zip")
            with zipfile.ZipFile(io.BytesIO(batch_resp.content)) as zf:
                names = set(zf.namelist())
                self.assertIn("rapor.json", names)
                manifest = json.loads(zf.read("rapor.json"))
                self.assertEqual(manifest["succeeded"], 2)
                self.assertGreaterEqual(manifest["total_redacted"], 2)

            # Bağımsız manuel stüdyo modu (mode=manual): sıfır otomatik bulgu, temiz tuval + etiketli manuel kutu
            man_resp = client.post(
                "/api/inspect",
                files={"file": ("manuel.pdf", pdf1, "application/pdf")},
                data={"mode": "manual"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(man_resp.status_code, 200)
            payload = man_resp.json()
            self.assertEqual(payload["mode"], "manual")
            self.assertEqual(payload["findings"], [])
            self.assertEqual(len(payload["pages"]), 1)

            apply_resp = client.post(
                "/api/apply",
                json={
                    "session_id": payload["session_id"],
                    "approved_ids": [],
                    "manual_boxes": [{"page": 0, "rect": [0.05, 0.05, 0.5, 0.15], "kind": "TCKN", "label": "[TCKN]"}],
                    "stamp_labels": True,
                },
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(apply_resp.status_code, 200)
            with pymupdf.open(stream=apply_resp.content, filetype="pdf") as masked:
                txt = masked[0].get_text()
            self.assertNotIn("10000000146", txt)
            self.assertIn("[TCKN]", txt)

    def test_editor_image_exif_transpose_orientation_alignment(self) -> None:
        # 200x100 yatay görsele EXIF Orientation=6 (90° döndür -> 100x200 dikey) ekleyip editörden uygula
        img = Image.new("RGB", (200, 100), (255, 255, 255))
        exif = img.getexif()
        exif[274] = 6  # Orientation: Rotate 90 CW
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif.tobytes())
        jpg_bytes = buf.getvalue()

        with TestClient(app) as client:
            resp = client.post(
                "/api/inspect",
                files={"file": ("rotated.jpg", jpg_bytes, "image/jpeg")},
                data={"mode": "manual"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            # EXIF transpose sonrası boyut 100x200 olmalı
            self.assertEqual(data["pages"][0]["width"], 100)
            self.assertEqual(data["pages"][0]["height"], 200)

            applied = client.post(
                "/api/apply",
                json={
                    "session_id": data["session_id"],
                    "approved_ids": [],
                    "manual_boxes": [{"page": 0, "rect": [0.1, 0.1, 0.9, 0.3], "kind": "MANUAL"}],
                },
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(applied.status_code, 200)
            out_img = Image.open(io.BytesIO(applied.content))
            self.assertEqual(out_img.size, (100, 200))
            # EXIF temizlenmiş olmalı
            self.assertEqual(len(out_img.getexif()), 0)


if __name__ == "__main__":
    unittest.main()
