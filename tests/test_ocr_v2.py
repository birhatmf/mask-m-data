"""OCR v2, ön-işleme (kaşe/çizgi/Sauvola/yön), Sandwich PDF ve taranmış pad redaksiyon testleri."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

from mask_data import ocr
from mask_data.image import mask_image
from mask_data.layout import TextBox, group_rectangles, reconstruct_visual_rows
from mask_data.pdf import mask_pdf
from mask_data.preprocess import (
    detect_coarse_rotation,
    preprocess_v2,
    remove_colored_stamps,
    remove_table_lines,
    sauvola_binarize,
)


def _font(size: int = 34):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size=size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


class PreprocessUnitTests(unittest.TestCase):
    def test_colored_stamp_is_faded_while_black_text_remains_dark(self) -> None:
        img = Image.new("RGB", (500, 160), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((30, 55), "T.C.: 10000000146", fill=(15, 15, 15), font=_font(32))
        # Mavi kaşe dikdörtgeni (siyah metnin bir kısmının üstünde olmayan ve üstünde olan pikseller)
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rectangle((20, 40, 460, 120), fill=(30, 70, 225, 110))
        stamped = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

        cleaned = remove_colored_stamps(stamped)
        arr = np.asarray(cleaned, dtype=np.uint8)
        # Arka plan (kaşeli ama yazısız bölge) parlak kalmalı (>190), siyah harfler koyu (<120)
        self.assertGreater(float(np.percentile(arr[42:52, 30:440], 50)), 185.0)
        self.assertLess(int(arr[55:100, 30:400].min()), 115)

    def test_table_lines_removed_without_erasing_text(self) -> None:
        img = Image.new("L", (600, 220), 255)
        draw = ImageDraw.Draw(img)
        # Yatay ve dikey tablo çizgileri
        draw.line([(20, 40), (580, 40)], fill=20, width=2)
        draw.line([(20, 120), (580, 120)], fill=20, width=2)
        draw.line([(200, 20), (200, 200)], fill=20, width=2)
        draw.text((40, 60), "TCKN", fill=10, font=_font(28))
        draw.text((220, 60), "10000000146", fill=10, font=_font(28))

        cleaned = remove_table_lines(img)
        arr = np.asarray(cleaned, dtype=np.uint8)
        # Boş tablo çizgisi bölgesi temizlenmiş olmalı (parlak)
        self.assertGreater(float(arr[40, 400:550].mean()), 200.0)
        # Metin pikselleri hala koyu olmalı
        self.assertLess(int(arr[60:100, 220:420].min()), 60)

    def test_sauvola_recovers_text_under_heavy_shadow(self) -> None:
        img = Image.new("L", (400, 160), 240)
        draw = ImageDraw.Draw(img)
        draw.text((30, 60), "AYSE YILMAZ", fill=25, font=_font(32))
        arr = np.asarray(img, dtype=np.int16)
        # Sağ yarıyı ağır gölgeye düşür (-110)
        arr[:, 200:] = np.clip(arr[:, 200:] - 110, 0, 255)
        shadowed = Image.fromarray(arr.astype(np.uint8), mode="L")

        binary = sauvola_binarize(shadowed, window=25, k=0.25)
        b_arr = np.asarray(binary, dtype=np.uint8)
        # Gölgeli sağ yarının arka planı beyaz (255), metni siyah (0) olmalı
        self.assertGreater(float(b_arr[10:35, 220:380].mean()), 230.0)
        self.assertEqual(int(b_arr[60:105, 210:340].min()), 0)

    def test_transform_inverts_rotated_expand_rect_accurately(self) -> None:
        img = Image.new("RGB", (800, 500), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((60, 80), "Adı Soyadı: AYŞE ÖRNEK", fill=(0, 0, 0), font=_font(32))
        tilted = img.rotate(6.0, resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
        work, transform = preprocess_v2(tilted, min_max_dim=800, deskew=True, coarse_rotate=False)
        # Merkezdeki bir kutuyu geri çevirince orijinal merkeze oturmalı
        cx, cy = work.width / 2.0, work.height / 2.0
        inv = transform.invert_rect((cx - 20, cy - 10, cx + 20, cy + 10))
        self.assertAlmostEqual((inv[0] + inv[2]) / 2.0, tilted.width / 2.0, delta=3.0)
        self.assertAlmostEqual((inv[1] + inv[3]) / 2.0, tilted.height / 2.0, delta=3.0)

    def test_coarse_rotation_detects_90_degree_page(self) -> None:
        img = Image.new("L", (800, 500), 255)
        draw = ImageDraw.Draw(img)
        for y in range(60, 420, 48):
            draw.text((60, y), "Hasta Adi Soyadi: Ahmet Yilmaz Protokol No: 123456", fill=10, font=_font(24))
        sideways = img.rotate(-90, expand=True)
        self.assertEqual(detect_coarse_rotation(sideways), 90.0)

    def test_reconstruct_visual_rows_merges_detached_label_and_value(self) -> None:
        # Tesseract'ın farklı bloklara böldüğü aynı satırdaki etiket + değer
        raw = [
            ("Adı", (20.0, 50.0, 60.0, 70.0), 0.95, "ocr"),
            ("Soyadı:", (65.0, 50.0, 140.0, 70.0), 0.95, "ocr"),
            ("Tanı:", (20.0, 120.0, 70.0, 140.0), 0.96, "ocr"),
            ("Kontrol", (80.0, 120.0, 160.0, 140.0), 0.96, "ocr"),
            ("AYŞE", (220.0, 52.0, 280.0, 72.0), 0.93, "ocr"),
            ("YILMAZ", (286.0, 52.0, 360.0, 72.0), 0.92, "ocr"),
        ]
        text, boxes = reconstruct_visual_rows(raw)
        lines = text.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("Adı Soyadı:", lines[0])
        self.assertIn("AYŞE YILMAZ", lines[0])
        self.assertEqual(boxes[0].source, "ocr")

    def test_group_rectangles_auto_pads_ocr_and_insets_native(self) -> None:
        from mask_data.core import Finding

        f = Finding(0, 5, "PERSON", "Yilma")
        ocr_box = [TextBox(0, 5, 0, (10.0, 20.0, 50.0, 40.0), 0, 0.9, "ocr")]
        nat_box = [TextBox(0, 5, 0, (10.0, 20.0, 50.0, 40.0), 0, -1.0, "native")]
        _, orect = group_rectangles(f, ocr_box, mode="auto")[0]
        _, nrect = group_rectangles(f, nat_box, mode="auto")[0]
        self.assertLess(orect[1], 20.0)
        self.assertGreater(orect[3], 40.0)
        self.assertGreater(nrect[1], 20.0)
        self.assertLess(nrect[3], 40.0)

    def test_iter_word_entries_handles_flat_and_nested_rapidocr_shapes(self) -> None:
        poly = [[10, 20], [50, 20], [50, 40], [10, 40]]
        flat = (("Hasta", 0.99, poly), ("Adi", 0.95, poly))
        nested = ((("Hasta", 0.99, poly), ("Adi", 0.95, poly)),)
        mixed = [None, ("Tek", 0.88, poly), 0.5]
        self.assertEqual(len(ocr._iter_word_entries(flat)), 2)
        self.assertEqual(len(ocr._iter_word_entries(nested)), 2)
        self.assertEqual(ocr._iter_word_entries(mixed), [("Tek", 0.88, poly)])


@unittest.skipUnless(ocr.available(), "OCR motoru kurulu değil")
class OcrV2IntegrationTests(unittest.TestCase):
    def test_stamped_and_table_gridded_image_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "stamped_table.png"
            out = Path(tmp) / "masked.png"
            img = Image.new("RGB", (1100, 420), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            fnt = _font(36)
            # Koyu tablo çizgileri
            draw.rectangle((40, 40, 1040, 150), outline=(30, 30, 30), width=3)
            draw.line([(420, 40), (420, 150)], fill=(30, 30, 30), width=3)
            draw.text((60, 75), "TC Kimlik No", fill=(10, 10, 10), font=fnt)
            draw.text((450, 75), "10000000146", fill=(10, 10, 10), font=fnt)
            draw.text((60, 210), "E-posta: hasta@example.com", fill=(10, 10, 10), font=fnt)
            draw.text((60, 310), "Tani: Rutin kontrol", fill=(10, 10, 10), font=fnt)
            # Üstüne yarı saydam mavi/kırmızı kaşe bindir
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            od = ImageDraw.Draw(overlay)
            od.ellipse((410, 50, 790, 145), outline=(25, 65, 220, 175), width=6)
            od.rectangle((440, 68, 760, 128), fill=(215, 45, 45, 70))
            stamped = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
            stamped.save(src)

            result = mask_image(src, out)
            self.assertGreaterEqual(result["redacted"], 2)
            self.assertIn("TCKN", result["counts"])
            self.assertIn("EMAIL", result["counts"])

    def test_sandwich_pdf_with_garbled_hidden_text_layer_triggers_ocr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "scan.png"
            src = Path(tmp) / "sandwich.pdf"
            out = Path(tmp) / "masked.pdf"

            img = Image.new("RGB", (1100, 400), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            fnt = _font(38)
            draw.text((50, 70), "T.C. Kimlik No: 10000000146", fill=(0, 0, 0), font=fnt)
            draw.text((50, 160), "E-posta: gizli@example.com", fill=(0, 0, 0), font=fnt)
            draw.text((50, 250), "Tani: Normal", fill=(0, 0, 0), font=fnt)
            img.save(img_path)

            # Tam sayfa tarama görüntüsü + tarayıcının bozuk görünmez metin katmanı (render_mode=3)
            doc = pymupdf.open()
            page = doc.new_page(width=595, height=842)
            page.insert_image(pymupdf.Rect(0, 0, 595, 700), filename=str(img_path))
            page.insert_text((50, 100), "T.C. K1ml1k N0: 1O0O00O014b", render_mode=3)
            page.insert_text((50, 180), "E-p0sta: g1zl1_at_examp1e", render_mode=3)
            doc.save(src)
            doc.close()

            result = mask_pdf(src, out)
            self.assertGreaterEqual(result["redacted"], 2)
            self.assertIn("TCKN", result["counts"])
            self.assertIn("EMAIL", result["counts"])
            self.assertGreater(result.get("ocr_confidence", 0), 0.0)


if __name__ == "__main__":
    unittest.main()
