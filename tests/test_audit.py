from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz
from fastapi.testclient import TestClient

from mask_data import __version__, audit, web


class AuditTrailTests(unittest.TestCase):
    def test_zero_pii_audit_record_and_web_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "audit.jsonl"
            src_pdf = Path(tmp) / "ahmet-yilmaz-10000000146.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text(
                (72, 90),
                "Hasta: Ahmet Yilmaz\nTCKN: 10000000146\nTani: Hipertansiyon",
                fontsize=12,
            )
            doc.save(src_pdf)
            doc.close()

            with mock.patch.dict(os.environ, {"MASK_DATA_AUDIT_FILE": str(audit_path)}):
                client = TestClient(web.app)

                health = client.get("/health")
                self.assertEqual(health.status_code, 200)
                self.assertEqual(health.json()["version"], __version__)

                with src_pdf.open("rb") as fh:
                    resp = client.post(
                        "/mask",
                        files={"file": ("ahmet-yilmaz-10000000146.pdf", fh, "application/pdf")},
                        data={"preset": "medical"},
                    )
                self.assertEqual(resp.status_code, 200)

                raw_log = audit_path.read_text(encoding="utf-8")
                self.assertNotIn("Ahmet", raw_log)
                self.assertNotIn("Yilmaz", raw_log)
                self.assertNotIn("10000000146", raw_log)
                self.assertNotIn("ahmet-yilmaz", raw_log)
                self.assertIn('"channel":"web_single"', raw_log)
                self.assertIn('"preset":"medical"', raw_log)

                summary = client.get("/api/audit/summary")
                self.assertEqual(summary.status_code, 200)
                sdata = summary.json()
                self.assertEqual(sdata["total_runs"], 1)
                self.assertEqual(sdata["total_files"], 1)
                self.assertGreaterEqual(sdata["total_redacted"], 1)
                self.assertEqual(len(sdata["recent"]), 1)
                self.assertEqual(len(sdata["recent"][0]["input_sha256"]), 64)
                self.assertEqual(len(sdata["recent"][0]["output_sha256"]), 64)

                csv_resp = client.get("/api/audit/export.csv")
                self.assertEqual(csv_resp.status_code, 200)
                self.assertIn("text/csv", csv_resp.headers["content-type"])
                self.assertIn("timestamp,version,channel,preset", csv_resp.text)
                self.assertNotIn("Ahmet", csv_resp.text)
                self.assertNotIn("10000000146", csv_resp.text)

    def test_direct_record_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "audit.jsonl"
            with mock.patch.dict(os.environ, {"MASK_DATA_AUDIT_FILE": str(audit_path)}):
                audit.record_event(
                    channel="context_menu",
                    preset="insurance_auto",
                    extension=".pdf",
                    status="ok",
                    redacted=5,
                    counts={"TCKN": 1, "PLATE": 2, "PERSON": 2},
                    duration_ms=210,
                )
                summary = audit.summarize_audit()
                self.assertEqual(summary["total_runs"], 1)
                self.assertEqual(summary["total_redacted"], 5)
                self.assertEqual(summary["by_channel"]["context_menu"], 1)
                self.assertEqual(summary["by_kind"]["PLATE"], 2)


if __name__ == "__main__":
    unittest.main()
