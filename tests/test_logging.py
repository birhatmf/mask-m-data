from __future__ import annotations

import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from fastapi.testclient import TestClient

from mask_data import logging_setup
from mask_data.batch import mask_many
from mask_data.formats import Format
from mask_data.logging_setup import configure_logging, describe
from mask_data.web import app


class DescribeTests(unittest.TestCase):
    def test_describe_keeps_type_and_message(self):
        self.assertEqual(describe(RuntimeError("kasten")), "RuntimeError: kasten")

    def test_describe_falls_back_to_type_when_message_is_empty(self):
        self.assertEqual(describe(RuntimeError()), "RuntimeError")


class LoggingDestinationTests(unittest.TestCase):
    def _reset(self):
        logger = logging.getLogger(logging_setup.ROOT)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        logger.addHandler(logging.NullHandler())
        logging_setup._configured = False

    def test_configure_logging_writes_traceback_to_file(self):
        with tempfile.TemporaryDirectory() as directory:
            log_file = Path(directory) / "nested" / "mask-data.log"
            broken = Path(directory) / "bozuk.pdf"
            broken.write_bytes(b"%PDF-bozuk")
            output = Path(directory) / "sonuc"
            try:
                with mock.patch.dict(os.environ, {"MASK_DATA_LOG_FILE": str(log_file)}):
                    configure_logging(force=True)
                    result = mask_many([broken], output)[0]
                self.assertFalse(result.ok)
                self.assertIn("FileDataError", result.error)
                contents = log_file.read_text(encoding="utf-8")
                self.assertIn("Traceback", contents)
                self.assertIn("FileDataError", contents)
            finally:
                self._reset()


class WebErrorDetailTests(unittest.TestCase):
    def test_unexpected_error_returns_detail_instead_of_generic_500(self):
        document = pymupdf.open()
        document.new_page().insert_text((72, 72), "sabit metin")
        payload = document.tobytes()
        document.close()

        def boom(source, output):
            raise RuntimeError("kasten patladı")

        replacement = Format(".pdf", boom, "application/pdf", "pdf", "rapor", (b"%PDF-",))
        with mock.patch.dict("mask_data.web.FORMATS", {".pdf": replacement}):
            with TestClient(app) as client:
                response = client.post(
                    "/mask",
                    files={"file": ("x.pdf", payload, "application/pdf")},
                    headers={"Sec-Fetch-Site": "same-origin"},
                )

        self.assertEqual(response.status_code, 500)
        self.assertIn("RuntimeError", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
