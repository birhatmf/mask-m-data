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
