from pathlib import Path
import tempfile
import unittest

import pymupdf

from mask_data.batch import mask_many, mask_next_to_sources


class BatchTests(unittest.TestCase):
    def test_context_filter_writes_masked_sibling_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "dosya-ismi.pdf"
            document = pymupdf.open()
            page = document.new_page()
            page.insert_text((40, 50), "Adi/Soyadi: DENIZ ORNEK")
            document.save(source)
            document.close()

            first = mask_next_to_sources([source])[0]
            second = mask_next_to_sources([source])[0]

            self.assertTrue(first.ok)
            self.assertEqual(first.output.name, "masked-dosya-ismi.pdf")
            self.assertEqual(second.output.name, "masked-dosya-ismi-2.pdf")
            self.assertTrue(source.exists())
            with pymupdf.open(first.output) as masked:
                self.assertNotIn("DENIZ ORNEK", "".join(page.get_text() for page in masked))

    def test_multiple_files_continue_after_error_and_hide_source_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = []
            for index in range(2):
                source = root / f"hasta-adi-{index}.pdf"
                document = pymupdf.open()
                page = document.new_page()
                page.insert_text((40, 50), "Adi/Soyadi: DENIZ ORNEK")
                document.save(source)
                document.close()
                sources.append(source)
            broken = root / "bozuk.pdf"
            broken.write_bytes(b"%PDF-bozuk")
            output = root / "sonuclar"
            events = []

            results = mask_many([sources[0], broken, sources[1], sources[0]], output, lambda *event: events.append(event))

            self.assertEqual(len(results), 3)
            self.assertEqual([result.ok for result in results], [True, False, True])
            self.assertEqual(len(list(output.glob("*.pdf"))), 2)
            self.assertEqual([result.output.name for result in results if result.ok], ["maskelenmis-rapor-001.pdf", "maskelenmis-rapor-002.pdf"])
            self.assertTrue(all("hasta-adi" not in result.output.name for result in results if result.ok))
            self.assertEqual(len(events), 6)


if __name__ == "__main__":
    unittest.main()
