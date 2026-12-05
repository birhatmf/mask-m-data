"""Sunucu (public) modu sertleştirme testleri: uç nokta kapatma ve Host/rate-limit davranışı."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from mask_data import web


class ServerModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(web.app)

    def test_desktop_endpoints_blocked_in_server_mode(self) -> None:
        with mock.patch.dict(os.environ, {"MASK_DATA_SERVER_MODE": "1"}):
            for path in (
                "/api/system/context-menu/install",
                "/api/system/shortcut/install",
                "/api/system/shutdown",
            ):
                with self.subTest(path=path):
                    res = self.client.post(path)
                    self.assertEqual(res.status_code, 403)

    def test_system_status_reports_server_mode_and_no_shutdown(self) -> None:
        with mock.patch.dict(os.environ, {"MASK_DATA_SERVER_MODE": "1"}), mock.patch(
            "mask_data.web.get_integration_status",
            return_value={"os": {"platform": "linux", "label": "Linux", "context_hint": ""}},
        ):
            data = self.client.get("/api/system/status").json()
            self.assertTrue(data["server_mode"])
            self.assertFalse(data["can_shutdown"])
            self.assertFalse(data["desktop_mode"])

    def test_training_consent_ignored_when_disabled(self) -> None:
        import tempfile
        from pathlib import Path

        import pymupdf

        doc = pymupdf.open()
        doc.new_page().insert_text((50, 80), "T.C. Kimlik No: 10000000146")
        payload = doc.tobytes()
        doc.close()

        with tempfile.TemporaryDirectory() as consent_dir, mock.patch.dict(
            os.environ,
            {"MASK_DATA_CONSENT_DIR": consent_dir, "MASK_DATA_SERVER_MODE": "1"},
        ):
            os.environ.pop("MASK_DATA_TRAINING_CONSENT_ENABLED", None)
            res = self.client.post(
                "/mask",
                files={"file": ("rapor.pdf", payload, "application/pdf")},
                data={"training_consent": "true"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("x-consent-id", res.headers)
            self.assertEqual(list(Path(consent_dir).iterdir()), [])

    def test_rate_limit_returns_429_when_enabled(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"MASK_DATA_RATE_LIMIT_PER_MIN": "2", "MASK_DATA_SERVER_MODE": "1"},
        ), mock.patch.object(web, "RATE_LIMIT_PER_MIN", 2):
            web._RATE_BUCKETS.clear()
            codes = [
                self.client.post("/api/system/context-menu/install").status_code
                for _ in range(4)
            ]
            # İlk istekler 403 (server mode), limit sonrası 429; ikisi de 200 dışı
            self.assertIn(429, codes)


if __name__ == "__main__":
    unittest.main()
