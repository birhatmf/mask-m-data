"""Faz 0: yapay bozulma ve PII-recall self-check."""

from __future__ import annotations

import unittest

from PIL import Image, ImageDraw

from mask_data.bench import DEGRADATIONS, _pii_recall, degrade


class DegradeTests(unittest.TestCase):
    def test_degradations_preserve_size_and_are_deterministic(self) -> None:
        image = Image.new("L", (240, 120), 255)
        ImageDraw.Draw(image).text((10, 10), "TCKN 10000000146", fill=0)
        for name in DEGRADATIONS:
            with self.subTest(name=name):
                first = degrade(image, name)
                second = degrade(image, name)
                self.assertEqual(first.size, image.size)
                self.assertEqual(list(first.getdata()), list(second.getdata()))

    def test_unknown_degradation_raises(self) -> None:
        with self.assertRaises(ValueError):
            degrade(Image.new("L", (10, 10)), "nope")

    def test_pii_recall_present_and_absent(self) -> None:
        reference = "TC Kimlik No: 10000000146"
        self.assertEqual(_pii_recall(reference, reference), 1.0)
        self.assertEqual(_pii_recall(reference, "TC Kimlik No: 1000"), 0.0)


if __name__ == "__main__":
    unittest.main()
