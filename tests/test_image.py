"""Synthetic fixtures only. Never copy patient data into the test suite."""
from pathlib import Path
import tempfile
import unittest

import pymupdf

from mask_data import ocr
from mask_data.pdf import _extract, mask_pdf

try:
    import pytesseract  # noqa: F401
    HAVE_PYTESSERACT = True
except ImportError:
    HAVE_PYTESSERACT = False


def _render(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1200, 400), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=48)
    except TypeError:
        font = ImageFont.load_default()
    draw.text((40, 60), "Adi Soyadi: DENIZ ORNEK", fill="black", font=font)
    draw.text((40, 160), "E-posta: deniz@example.com", fill="black", font=font)
    draw.text((40, 260), "Tani: Kontrol", fill="black", font=font)
    image.save(path)


class OcrAssemblyTests(unittest.TestCase):
    @unittest.skipUnless(HAVE_PYTESSERACT, "pytesseract kurulu değil")
    def test_ocr_boxes_assembles_text_and_offsets(self):
        import pytesseract

        data = {
            "text": ["Adi", "Soyadi:", "DENIZ", "ORNEK", "", "Tani:", "Kontrol"],
            "block_num": [1, 1, 1, 1, 1, 2, 2],
            "par_num": [1, 1, 1, 1, 1, 1, 1],
            "line_num": [1, 1, 1, 1, 1, 2, 2],
            "left": [10, 60, 10, 70, 0, 10, 60],
            "top": [10, 10, 40, 40, 0, 70, 70],
            "width": [40, 50, 50, 40, 0, 40, 50],
            "height": [12, 12, 12, 12, 0, 12, 12],
            "conf": ["95", "95", "90", "90", "-1", "95", "95"],
        }
        original = pytesseract.image_to_data
        pytesseract.image_to_data = lambda *args, **kwargs: data
        try:
            text, boxes = ocr.ocr_boxes(object())
        finally:
            pytesseract.image_to_data = original

        self.assertEqual(text, "Adi Soyadi: DENIZ ORNEK\nTani: Kontrol")
        self.assertEqual(len(boxes), 6)
        self.assertEqual(text[boxes[2].start:boxes[2].end], "DENIZ")
        self.assertAlmostEqual(boxes[2].conf, 0.9)


@unittest.skipUnless(HAVE_PYTESSERACT and ocr.available(), "Tesseract kurulu değil")
class ImageMaskingTests(unittest.TestCase):
    def test_image_masking_removes_pii(self):
        from mask_data.image import mask_image

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "tarama.png"
            output = Path(directory) / "masked.png"
            _render(source)

            result = mask_image(source, output)

            self.assertTrue(output.exists())
            self.assertGreaterEqual(result["redacted"], 1)

    def test_scanned_pdf_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "page.png"
            source = Path(directory) / "scan.pdf"
            output = Path(directory) / "masked.pdf"
            _render(image_path)
            with pymupdf.open() as document:
                page = document.new_page()
                page.insert_image(page.rect, filename=str(image_path))
                document.save(source)

            result = mask_pdf(source, output)

            self.assertGreaterEqual(result["redacted"], 1)
            self.assertTrue(0 < result.get("ocr_confidence", 0) <= 1)
            with pymupdf.open(output) as masked:
                text, _ = _extract(masked)
            self.assertNotIn("DENIZ", text.upper())


if __name__ == "__main__":
    unittest.main()
