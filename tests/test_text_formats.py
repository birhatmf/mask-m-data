"""Synthetic fixtures only. Never copy patient data into the test suite."""
from pathlib import Path
import json
import tempfile
import unittest

from mask_data.textdoc import mask_text_file


class TextFormatTests(unittest.TestCase):
    def _mask(self, name: str, content: str):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / name
            output = Path(directory) / f"masked{Path(name).suffix}"
            source.write_text(content, encoding="utf-8")
            result = mask_text_file(source, output)
            return result, output.read_text(encoding="utf-8")

    def test_plain_text_keeps_clinical_content(self):
        text = "Hasta Adı Soyadı: Ayşe Yılmaz\nTanı: Kontrol\nE-posta: ayse@example.com\n"
        result, masked = self._mask("notlar.md", text)
        self.assertGreaterEqual(result["redacted"], 2)
        self.assertNotIn("Ayşe Yılmaz", masked)
        self.assertNotIn("ayse@example.com", masked)
        self.assertIn("Tanı: Kontrol", masked)

    def test_csv_keeps_columns_and_masks_neighbour_label(self):
        text = "Adı Soyadı,E-posta\nAyşe Yılmaz,ayse@example.com\n"
        _result, masked = self._mask("liste.csv", text)
        self.assertNotIn("Ayşe Yılmaz", masked)
        self.assertNotIn("ayse@example.com", masked)
        widths = [len(line.split(",")) for line in masked.strip().splitlines()]
        self.assertEqual(widths, [2, 2])

    def test_json_keeps_structure(self):
        payload = {"Adı Soyadı": "Ayşe Yılmaz", "Tanı": "Kontrol", "TCKN": "10000000146"}
        _result, masked = self._mask("kayit.json", json.dumps(payload, ensure_ascii=False))
        data = json.loads(masked)
        self.assertEqual(data["Tanı"], "Kontrol")
        self.assertNotEqual(data["Adı Soyadı"], "Ayşe Yılmaz")
        self.assertNotEqual(data["TCKN"], "10000000146")


if __name__ == "__main__":
    unittest.main()
