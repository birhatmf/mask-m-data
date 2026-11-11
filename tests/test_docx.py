"""Synthetic fixtures only. Never copy patient data into the test suite."""
from pathlib import Path
import tempfile
import unittest

try:
    from docx import Document
except ImportError:
    Document = None

from mask_data.docx import mask_docx


@unittest.skipUnless(Document is not None, "python-docx kurulu değil")
class DocxTests(unittest.TestCase):
    def test_paragraph_table_and_properties(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "rapor.docx"
            output = Path(directory) / "masked.docx"
            document = Document()
            document.add_paragraph("Adı Soyadı: Ayşe Yılmaz")
            document.add_paragraph("Tanı: Kontrol")
            table = document.add_table(rows=1, cols=2)
            table.rows[0].cells[0].text = "E-posta"
            table.rows[0].cells[1].text = "ayse@example.com"
            document.core_properties.author = "Ayşe Yılmaz"
            document.save(source)

            result = mask_docx(source, output)

            self.assertGreaterEqual(result["redacted"], 2)
            check = Document(output)
            texts = [paragraph.text for paragraph in check.paragraphs]
            self.assertTrue(any("Tanı: Kontrol" in text for text in texts))
            self.assertFalse(any("Ayşe Yılmaz" in text for text in texts))
            self.assertFalse(check.core_properties.author)


if __name__ == "__main__":
    unittest.main()
