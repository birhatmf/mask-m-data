from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz
from fastapi.testclient import TestClient

from mask_data import launcher, os_integration, web


class OSIntegrationTests(unittest.TestCase):
    def test_detect_os_info_and_command(self) -> None:
        info = os_integration.detect_os_info()
        self.assertIn(info["platform"], {"linux", "windows", "macos"})
        self.assertTrue(info["label"])
        self.assertTrue(info["context_hint"])

        cmd = os_integration.resolve_launcher_command()
        self.assertTrue(cmd)
        self.assertTrue(Path(cmd[0]).exists())
        # Venv symlink çözümlemesiyle sistem python'una kaçmamalı
        self.assertEqual(Path(cmd[0]).parent, Path(os_integration.sys.executable).absolute().parent)

    def test_linux_context_menu_and_shortcut_lifecycle_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "Desktop").mkdir()

            with mock.patch("mask_data.os_integration.subprocess.run") as run_mock:
                status0 = os_integration.get_integration_status(home=home)
                if status0["os"]["platform"] != "linux":
                    self.skipTest("Linux-specific filesystem lifecycle test")

                self.assertFalse(status0["context_menu_installed"])
                self.assertFalse(status0["shortcut_installed"])

                res_ctx = os_integration.install_context_menu(home=home)
                self.assertTrue(res_ctx["ok"])
                self.assertTrue(res_ctx["installed"])

                paths = os_integration._linux_paths(home)
                self.assertTrue(paths["bin_filter"].is_file())
                self.assertTrue(paths["bin_filter"].stat().st_mode & stat.S_IXUSR)
                self.assertTrue(paths["kde_menu"].is_file())
                self.assertTrue(paths["nautilus_script"].is_file())
                self.assertTrue(paths["nemo_action"].is_file())
                self.assertTrue(paths["icon"].is_file())
                self.assertIn("#FD7B41", paths["icon"].read_text(encoding="utf-8"))

                status1 = os_integration.get_integration_status(home=home)
                self.assertTrue(status1["context_menu_installed"])
                self.assertFalse(status1["shortcut_installed"])

                res_sc = os_integration.install_app_shortcut(home=home)
                self.assertTrue(res_sc["ok"])
                self.assertTrue(paths["app_desktop"].is_file())
                self.assertTrue((home / "Desktop" / "Mask Data.desktop").is_file())
                self.assertIn("Terminal=false", paths["app_desktop"].read_text(encoding="utf-8"))

                status2 = os_integration.get_integration_status(home=home)
                self.assertTrue(status2["context_menu_installed"])
                self.assertTrue(status2["shortcut_installed"])

                res_un_ctx = os_integration.uninstall_context_menu(home=home)
                self.assertTrue(res_un_ctx["ok"])
                self.assertFalse(paths["bin_filter"].exists())
                self.assertFalse(paths["kde_menu"].exists())

                res_un_sc = os_integration.uninstall_app_shortcut(home=home)
                self.assertTrue(res_un_sc["ok"])
                self.assertFalse(paths["app_desktop"].exists())
                self.assertFalse((home / "Desktop" / "Mask Data.desktop").exists())

                status3 = os_integration.get_integration_status(home=home)
                self.assertFalse(status3["context_menu_installed"])
                self.assertFalse(status3["shortcut_installed"])
                self.assertGreaterEqual(run_mock.call_count, 0)

    def test_launcher_context_filter_creates_masked_sibling_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "rapor.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text(
                (72, 90),
                "Hasta: Ayse Yilmaz\nTCKN: 10000000146\nTani: Akut bronsit",
                fontsize=12,
            )
            doc.save(src)
            doc.close()

            with mock.patch("mask_data.launcher._notify") as notify_mock:
                rc = launcher.main(["--context-filter", str(src)])

            self.assertEqual(rc, 0)
            masked = Path(tmp) / "masked-rapor.pdf"
            self.assertTrue(masked.is_file())
            notify_mock.assert_called_once()

            out_doc = fitz.open(masked)
            text = out_doc[0].get_text()
            out_doc.close()
            self.assertNotIn("10000000146", text)
            self.assertIn("Akut bronsit", text)

    def test_web_system_integration_endpoints(self) -> None:
        client = TestClient(web.app)

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "Desktop").mkdir()

            with (
                mock.patch("mask_data.web.get_integration_status", side_effect=lambda: os_integration.get_integration_status(home=home)),
                mock.patch("mask_data.web.install_context_menu", side_effect=lambda: os_integration.install_context_menu(home=home)),
                mock.patch("mask_data.web.uninstall_context_menu", side_effect=lambda: os_integration.uninstall_context_menu(home=home)),
                mock.patch("mask_data.web.install_app_shortcut", side_effect=lambda: os_integration.install_app_shortcut(home=home)),
                mock.patch("mask_data.web.uninstall_app_shortcut", side_effect=lambda: os_integration.uninstall_app_shortcut(home=home)),
                mock.patch("mask_data.os_integration.subprocess.run"),
            ):
                # Home page includes Kurulum & Sağ Tık tab and preserves clinical title
                home_resp = client.get("/")
                self.assertEqual(home_resp.status_code, 200)
                self.assertIn("tab-system", home_resp.text)
                self.assertIn("Klinik belge güvenliği", home_resp.text)

                st = client.get("/api/system/status")
                self.assertEqual(st.status_code, 200)
                data = st.json()
                self.assertIn("os", data)
                self.assertFalse(data["context_menu_installed"])
                self.assertFalse(data["shortcut_installed"])

                # Cross-site POST must be blocked by middleware
                blocked = client.post(
                    "/api/system/context-menu/install",
                    headers={"sec-fetch-site": "cross-site"},
                )
                self.assertEqual(blocked.status_code, 403)

                r1 = client.post("/api/system/context-menu/install")
                self.assertEqual(r1.status_code, 200)
                self.assertTrue(r1.json()["ok"])
                self.assertTrue(r1.json()["status"]["context_menu_installed"])

                r2 = client.post("/api/system/shortcut/install")
                self.assertEqual(r2.status_code, 200)
                self.assertTrue(r2.json()["ok"])
                self.assertTrue(r2.json()["status"]["shortcut_installed"])

                r3 = client.post("/api/system/context-menu/uninstall")
                self.assertEqual(r3.status_code, 200)
                self.assertFalse(r3.json()["status"]["context_menu_installed"])

                r4 = client.post("/api/system/shortcut/uninstall")
                self.assertEqual(r4.status_code, 200)
                self.assertFalse(r4.json()["status"]["shortcut_installed"])

                # Shutdown without registered handle returns safe JSON
                web.register_server_handle(None)
                sh = client.post("/api/system/shutdown")
                self.assertEqual(sh.status_code, 200)
                self.assertFalse(sh.json()["shutting_down"])


if __name__ == "__main__":
    unittest.main()
