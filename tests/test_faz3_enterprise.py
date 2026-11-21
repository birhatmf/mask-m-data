from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from openpyxl import Workbook, load_workbook

from mask_data.batch import mask_many
from mask_data.core import MaskPolicy, mask_text, report
from mask_data.docx import mask_docx
from mask_data.textdoc import mask_text_file
from mask_data.xlsx import mask_xlsx


class Faz3EnterpriseTests(unittest.TestCase):
    def test_pseudonymization_is_deterministic_and_preserves_linkage(self) -> None:
        policy = MaskPolicy(mode="pseudonymize", pseudonym_salt="hospital-2026")
        text1 = "Hasta: Ayşe Yılmaz\nDoktor: Dr. Mehmet Kaya\n"
        text2 = "Kontrol: Ayşe Yılmaz geldi.\n"
        masked1 = mask_text(text1, policy=policy)
        masked2 = mask_text(text2, policy=policy)

        self.assertNotIn("Ayşe Yılmaz", masked1)
        self.assertNotIn("Mehmet Kaya", masked1)
        # Same person gets identical pseudonym token across documents
        token1 = [line for line in masked1.splitlines() if line.startswith("Hasta:")][0].split(": ")[1]
        token2 = masked2.split(": ")[1].split(" geldi")[0]
        self.assertEqual(token1, token2)
        self.assertTrue(token1.startswith("[PERSON_"))

    def test_report_contains_audit_events_without_raw_pii(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.txt"
            out = Path(tmp) / "b.txt"
            src.write_text("T.C.: 10000000146\n", encoding="utf-8")
            result = mask_text_file(src, out)
            self.assertIn("audit_events", result)
            self.assertEqual(len(result["audit_events"]), 1)
            event = result["audit_events"][0]
            self.assertEqual(event["kind"], "TCKN")
            self.assertIn("confidence", event)
            self.assertIn("band", event)
            self.assertNotIn("10000000146", str(result))

    def test_docx_textbox_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "box.docx"
            out = Path(tmp) / "masked.docx"
            doc = Document()
            txbx_xml = (
                '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '  <w:r>'
                '    <w:pict>'
                '      <v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
                '        <v:textbox>'
                '          <w:txbxContent>'
                '            <w:p><w:r><w:t>E-posta: kutu@example.com</w:t></w:r></w:p>'
                '          </w:txbxContent>'
                '        </v:textbox>'
                '      </v:shape>'
                '    </w:pict>'
                '  </w:r>'
                '</w:p>'
            )
            doc.element.body.append(parse_xml(txbx_xml))
            doc.save(src)

            mask_docx(src, out)
            check = Document(out)
            xml_text = check.element.body.xml
            self.assertNotIn("kutu@example.com", xml_text)
            self.assertIn("[EMAIL]", xml_text)

    def test_xlsx_header_footer_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "hf.xlsx"
            out = Path(tmp) / "masked.xlsx"
            wb = Workbook()
            ws = wb.active
            ws["A1"] = "ALT"
            ws["B1"] = 42
            ws.oddHeader.center.text = "Hasta: Ayşe Yılmaz"
            wb.save(src)
            wb.close()

            mask_xlsx(src, out)
            check = load_workbook(out)
            self.assertNotIn("Ayşe Yılmaz", check.active.oddHeader.center.text)
            self.assertIn("[PERSON]", check.active.oddHeader.center.text)
            check.close()

    def test_html_and_rtf_are_masked_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            html_src = Path(tmp) / "rapor.html"
            html_out = Path(tmp) / "rapor.masked.html"
            html_src.write_text("<p data-id='1'>E-posta: html@example.com</p>", encoding="utf-8")
            mask_text_file(html_src, html_out)
            html_res = html_out.read_text(encoding="utf-8")
            self.assertIn("<p data-id='1'>", html_res)
            self.assertNotIn("html@example.com", html_res)

            rtf_src = Path(tmp) / "rapor.rtf"
            rtf_out = Path(tmp) / "rapor.masked.rtf"
            # \'fe = ş in cp1254 -> Ayşe Yılmaz
            rtf_src.write_text(r"{\rtf1 Hasta: Ay\'fe Y\u305?lmaz\par E-posta: rtf@example.com}", encoding="utf-8")
            mask_text_file(rtf_src, rtf_out)
            rtf_res = rtf_out.read_text(encoding="utf-8")
            self.assertNotIn("rtf@example.com", rtf_res)

    def test_parallel_batch_mask_many(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "r1.txt"
            f2 = Path(tmp) / "r2.txt"
            out_dir = Path(tmp) / "out"
            f1.write_text("E-posta: one@example.com\n", encoding="utf-8")
            f2.write_text("E-posta: two@example.com\n", encoding="utf-8")
            results = mask_many([f1, f2], out_dir, workers=2)
            self.assertEqual(len(results), 2)
            self.assertTrue(all(r.ok for r in results))
            self.assertEqual(sum(r.redacted for r in results), 2)
