from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from mask_data.web import app


class EditorApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def _make_pdf(self) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), "T.C. Kimlik No: 10000000146")
        page.insert_text((72, 110), "E-posta: ayse@example.com")
        page.insert_text((72, 150), "Klinik Not: OzelImzaAlani")
        payload = doc.tobytes()
        doc.close()
        return payload

    def test_inspect_edit_and_apply_pdf(self) -> None:
        pdf_bytes = self._make_pdf()
        res = self.client.post(
            "/api/inspect",
            files={"file": ("rapor.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        session_id = data["session_id"]
        self.assertEqual(data["category"], "pdf")
        self.assertEqual(len(data["pages"]), 1)
        findings = data["findings"]
        kinds = {item["kind"] for item in findings}
        self.assertIn("TCKN", kinds)
        self.assertIn("EMAIL", kinds)
        for item in findings:
            self.assertIn("confidence", item)
            self.assertIn("band", item)
            self.assertTrue(item["rects"])

        page_res = self.client.get(data["pages"][0]["url"])
        self.assertEqual(page_res.status_code, 200)
        self.assertEqual(page_res.headers["content-type"], "image/png")

        # Approve TCKN only, reject EMAIL, and add a manual box over "OzelImzaAlani" (y ~ 135..165 on 842pt)
        approved = [item["id"] for item in findings if item["kind"] == "TCKN"]
        apply_res = self.client.post(
            "/api/apply",
            json={
                "session_id": session_id,
                "approved_ids": approved,
                "manual_boxes": [
                    {
                        "page": 0,
                        "rect": [0.1, 130 / 842, 0.7, 170 / 842],
                        "kind": "SIGNATURE",
                    }
                ],
            },
        )
        self.assertEqual(apply_res.status_code, 200)
        self.assertEqual(apply_res.headers["X-Mask-Review"], "completed")

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.pdf"
            out_path.write_bytes(apply_res.content)
            with pymupdf.open(out_path) as masked:
                text = masked[0].get_text()
            self.assertNotIn("10000000146", text)
            self.assertNotIn("OzelImzaAlani", text)
            # Rejected EMAIL must remain intact
            self.assertIn("ayse@example.com", text)

        # Session must be purged after apply
        after_res = self.client.get(data["pages"][0]["url"])
        self.assertEqual(after_res.status_code, 404)

    def test_cancel_session_deletes_session(self) -> None:
        pdf_bytes = self._make_pdf()
        res = self.client.post(
            "/api/inspect",
            files={"file": ("rapor.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(res.status_code, 200)
        session_id = res.json()["session_id"]

        del_res = self.client.delete(f"/api/session/{session_id}")
        self.assertEqual(del_res.status_code, 200)
        self.assertTrue(del_res.json()["deleted"])

        page_res = self.client.get(f"/api/session/{session_id}/page/0")
        self.assertEqual(page_res.status_code, 404)

    def test_training_consent_store_and_delete(self) -> None:
        import os

        pdf_bytes = self._make_pdf()
        with tempfile.TemporaryDirectory() as consent_dir:
            prev = os.environ.get("MASK_DATA_CONSENT_DIR")
            prev_enabled = os.environ.get("MASK_DATA_TRAINING_CONSENT_ENABLED")
            os.environ["MASK_DATA_CONSENT_DIR"] = consent_dir
            # Rıza saklama varsayılan KAPALIDIR; bu test özelliği bilinçli olarak açar.
            os.environ["MASK_DATA_TRAINING_CONSENT_ENABLED"] = "1"
            try:
                # Without consent: no X-Consent-Id, nothing stored
                res_no = self.client.post(
                    "/mask",
                    files={"file": ("rapor.pdf", pdf_bytes, "application/pdf")},
                    data={"training_consent": "false"},
                )
                self.assertEqual(res_no.status_code, 200)
                self.assertNotIn("x-consent-id", res_no.headers)
                self.assertEqual(list(Path(consent_dir).iterdir()), [])

                # With explicit training consent: X-Consent-Id returned & stored, then deletable
                res_yes = self.client.post(
                    "/mask",
                    files={"file": ("rapor.pdf", pdf_bytes, "application/pdf")},
                    data={"training_consent": "true"},
                )
                self.assertEqual(res_yes.status_code, 200)
                consent_id = res_yes.headers.get("X-Consent-Id")
                self.assertTrue(consent_id)
                stored_dir = Path(consent_dir) / consent_id
                self.assertTrue((stored_dir / "masked.pdf").is_file())
                self.assertTrue((stored_dir / "meta.json").is_file())

                del_res = self.client.delete(f"/api/consent/{consent_id}")
                self.assertEqual(del_res.status_code, 200)
                self.assertTrue(del_res.json()["deleted"])
                self.assertFalse(stored_dir.exists())
            finally:
                if prev is None:
                    os.environ.pop("MASK_DATA_CONSENT_DIR", None)
                else:
                    os.environ["MASK_DATA_CONSENT_DIR"] = prev
                if prev_enabled is None:
                    os.environ.pop("MASK_DATA_TRAINING_CONSENT_ENABLED", None)
                else:
                    os.environ["MASK_DATA_TRAINING_CONSENT_ENABLED"] = prev_enabled

    def test_desktop_downloads_api(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as dl_dir:
            sample = Path(dl_dir) / "mask-data_1.0.0_amd64.deb"
            sample.write_bytes(b"!<arch>\ndebian-binary")
            prev = os.environ.get("MASK_DATA_DOWNLOADS_DIR")
            os.environ["MASK_DATA_DOWNLOADS_DIR"] = dl_dir
            try:
                res = self.client.get("/api/downloads")
                self.assertEqual(res.status_code, 200)
                items = {item["id"]: item for item in res.json()["items"]}
                self.assertTrue(items["debian"]["available"])
                self.assertFalse(items["windows"]["available"])
                self.assertFalse(items["macos"]["available"])

                dl = self.client.get(items["debian"]["download_url"])
                self.assertEqual(dl.status_code, 200)
                self.assertEqual(dl.content, b"!<arch>\ndebian-binary")

                # Path traversal must be rejected
                bad = self.client.get("/downloads/..%2Fsecret.deb")
                self.assertIn(bad.status_code, (400, 404))
            finally:
                if prev is None:
                    os.environ.pop("MASK_DATA_DOWNLOADS_DIR", None)
                else:
                    os.environ["MASK_DATA_DOWNLOADS_DIR"] = prev
