"""python -m unittest discover -s tests     Yalnızca yapay kimlikler kullanılır."""
import io
import os
import plistlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["MASKDATA_HOME"] = tempfile.mkdtemp()

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from maskdata import clip, detect, engine, english, fake, kayit, labels, layout, ner, ocr, rules, sagtik, server, settings
from maskdata.hotkey import Hotkey
from maskdata.model import Doc, MaskError, Span, fold

NOTE = """Hasta Adı Soyadı: Ayşe Yılmaz
T.C. Kimlik No: 10000000146
TANI
J18.9 - PNÖMONİ, TANIMLANMAMIŞ
Hastanın eşi Miraçhan Kızılırmak ile görüşüldü. Ayşe Hanım'a Parol 500 mg verildi.
Konsültasyon Uzm. Dr. Rojda Uçkun tarafından yapıldı."""
HAS_NER = ner.model_dir() is not None


def masked(text, **opt):
    return detect.replace(text, detect.detect(Doc(text), detect.Options(**opt)).spans)


def scan(lines, angle=0, size=(1240, 1754)):
    im = Image.new("RGB", size, "white")
    d, font = ImageDraw.Draw(im), ImageFont.load_default(34)
    for i, line in enumerate(lines):
        d.text((110, 140 + i * 74), line, fill="black", font=font)
    return im.rotate(angle, expand=True, fillcolor="white", resample=Image.BICUBIC)


class Rules(unittest.TestCase):
    def test_fold_keeps_length(self):
        for s in ("İSTANBUL ığüşöç", "Č Í ß ŉ", NOTE):
            self.assertEqual(len(fold(s)), len(s))

    def test_checksums(self):
        self.assertTrue(rules.valid_tckn("10000000146"))
        self.assertFalse(rules.valid_tckn("10000000145"))
        self.assertTrue(rules.valid_iban("TR33 0006 1005 1978 6457 8413 26"))

    def test_capital_title_is_seen(self):
        for t in ("Dr. Rojda Uçkun geldi", "Uzm. Dr. Rojda Uçkun geldi", "Prof. Dr. ROJDA UÇKUN"):
            s = [x for x in rules.find(t) if x.kind == "PERSON"]
            self.assertEqual(t[s[0].start:s[0].end].lower().replace("i̇", "i")[:5], "rojda")

    def test_columns(self):
        t = "Adı Soyadı\tTCKN\tTanı\nBahriye Ünal\t10000000146\tAstım\nKoray Soylu\t10000000146\tMigren"
        got = {t[s.start:s.end] for s in labels.find(Doc(t))}
        self.assertTrue({"Bahriye Ünal", "Koray Soylu"} <= got)
        self.assertFalse({"Astım", "Migren"} & got)


@unittest.skipUnless(HAS_NER, "NER modeli yok")
class Pipeline(unittest.TestCase):
    def test_context_survives(self):
        out = masked(NOTE)
        for hidden in ("Ayşe", "Yılmaz", "Miraçhan", "Kızılırmak", "Rojda", "Uçkun", "10000000146"):
            self.assertNotIn(hidden, out)
        for kept in ("PNÖMONİ", "Parol 500 mg", "Hanım'a", "[Hasta 1]", "[Hasta Yakını 1]", "[Doktor 1]"):
            self.assertIn(kept, out)

    def test_same_person_same_label(self):
        self.assertEqual(masked(NOTE).count("[Hasta 1]"), 2)

    def test_address_not_cut_by_person_name(self):
        out = masked("Fevzi Çakmak Mah. Menekşe Sok. No: 61 Daire: 11 Seyhan/Adana adresinde yaşıyor.")
        self.assertEqual(out, "[Adres 1] adresinde yaşıyor.")

    def test_wrapped_name(self):
        t = "Hastanın durumu ayrıntılı biçimde değerlendirildi ve sonrasında eşi Miraçhan\nKızılırmak ile görüşüldü."
        self.assertNotIn("Kızılırmak", masked(t))

    def test_lists(self):
        self.assertIn("[Özel", masked("Proje Zümrüt başladı", always=["Zümrüt"]))
        self.assertIn("Rojda Uçkun", masked("Dr. Rojda Uçkun geldi", keep=["Rojda Uçkun"]))

    def test_clip_roundtrip(self):
        got = clip.mask(NOTE)
        self.assertEqual(clip.restore(got["text"], got["id"])["text"].count("Kızılırmak"), 1)
        clip.forget()
        with self.assertRaises(MaskError):
            clip.restore("[Hasta 1]", got["id"])


class FailClosed(unittest.TestCase):
    def test_no_ner_no_clipboard_change(self):
        board = mock.Mock()
        board.read.return_value = NOTE
        with mock.patch.object(ner, "get", return_value=None):
            self.assertFalse(Hotkey(board, lambda _: None).mask_and_paste())
        board.write.assert_not_called()
        board.paste.assert_not_called()

    def test_no_ner_is_told(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ner, "get", return_value=None):
            p = Path(d) / "a.txt"
            p.write_text(NOTE, encoding="utf-8")
            job = engine.open_file(p)
            self.assertTrue(job.needs_review)
            self.assertIn("Ad tanıma", job.notes[0])

    def test_no_ocr_no_output(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ocr, "get", side_effect=MaskError("yok")):
            p = Path(d) / "a.png"
            scan(["Ayse Yilmaz"]).save(p)
            with self.assertRaises(MaskError):
                engine.open_file(p)

    def test_blank_scan_needs_review(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.png"
            Image.new("RGB", (800, 1100), "white").save(p)
            self.assertTrue(engine.open_file(p).needs_review)


@unittest.skipUnless(HAS_NER, "NER modeli yok")
class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_file(self, path):
        job, out = engine.open_file(path), self.dir / ("out" + path.suffix)
        engine.save(job, out)
        return job, out

    def pdf(self, rotate=0):
        d = pymupdf.open()
        p = d.new_page()
        pen = pymupdf.TextWriter(p.rect)
        for i, line in enumerate(NOTE.split("\n")):
            pen.append((50, 70 + i * 24), line, font=pymupdf.Font("helv"), fontsize=11)
        pen.write_text(p)
        p.set_rotation(rotate)
        d.set_metadata({"author": "Ayşe Yılmaz"})
        path = self.dir / f"r{rotate}.pdf"
        d.save(path)
        return path

    def test_pdf(self):
        for turn in (0, 90, 180, 270):
            with self.subTest(turn=turn):
                _, out = self.run_file(self.pdf(turn))
                with pymupdf.open(out) as d:
                    body = d[0].get_text()
                    self.assertFalse(d.metadata["author"])
                for hidden in ("Yılmaz", "Kızılırmak", "10000000146"):
                    self.assertNotIn(hidden, body)
                self.assertIn("Parol 500 mg", body)

    def test_no_ghost_barcode(self):
        job, _ = self.run_file(self.pdf())
        self.assertEqual(job.codes, [])

    def test_scans(self):
        lines = ["HASTA RAPORU", "Hasta Adi Soyadi: Ayse Yilmaz", "T.C. Kimlik No: 10000000146", "Telefon: 0532 123 45 67", "Tani: J18.9 Pnomoni", "Parol 500 mg verildi"]
        for angle in (0, 6, 90):
            with self.subTest(angle=angle):
                path = self.dir / f"s{angle}.png"
                scan(lines, angle).save(path)
                _, out = self.run_file(path)
                left = "".join(w[0] for w in ocr.read(Image.open(out)))
                for hidden in ("Yilmaz", "10000000146"):
                    self.assertNotIn(hidden, left)
                self.assertIn("Parol", left)

    def test_multipage_tiff(self):
        path = self.dir / "a.tif"
        a, b = scan(["Hasta Adi Soyadi: Ayse Yilmaz"]), scan(["Telefon: 0532 123 45 67"])
        a.save(path, save_all=True, append_images=[b])
        _, out = self.run_file(path)
        self.assertEqual(Image.open(out).n_frames, 2)

    def test_word(self):
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        paras = "".join(f"<w:p><w:r><w:t>{l[:9]}</w:t></w:r><w:r><w:t xml:space='preserve'>{l[9:]}</w:t></w:r></w:p>" for l in NOTE.split("\n"))
        gone = '<w:p><w:del w:author="Ayşe Yılmaz"><w:r><w:delText>Miraçhan</w:delText></w:r></w:del></w:p>'
        path = self.dir / "a.docx"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", f"<w:document {ns}><w:body>{paras}{gone}</w:body></w:document>")
            z.writestr("docProps/core.xml", "<c><creator>Ayşe Yılmaz</creator></c>")
        _, out = self.run_file(path)
        with zipfile.ZipFile(out) as z:
            raw = "".join(z.read(n).decode() for n in z.namelist())
        for hidden in ("Yılmaz", "Miraçhan", "10000000146"):
            self.assertNotIn(hidden, raw)
        self.assertIn("Parol 500 mg", engine.Word(out).doc.text)

    def test_excel_number_cell(self):
        from openpyxl import Workbook, load_workbook
        wb = Workbook()
        wb.active.append(["Adı Soyadı", "TCKN", "Tanı"])
        wb.active.append(["Bahriye Ünal", 10000000146, "Astım"])
        path = self.dir / "a.xlsx"
        wb.save(path)
        _, out = self.run_file(path)
        self.assertEqual([c.value for c in load_workbook(out).active[2]], ["[Hasta 1]", "[T.C. Kimlik No 1]", "Astım"])

    def test_server(self):
        from fastapi.testclient import TestClient
        from maskdata import server
        c = TestClient(server.app)
        self.assertEqual(c.get("/api/state").status_code, 403)
        self.assertEqual(c.get("/", headers={"host": "kotu.site"}).status_code, 403)
        c.get("/")
        head = {"X-Maskdata": server.TOKEN}
        r = c.post("/api/open", files={"file": ("Epikriz.pdf", self.pdf().read_bytes())}, headers=head).json()
        skip = [[s["start"], s["end"]] for s in r["spans"] if s["kind"] == "TCKN"]
        s = c.post(f"/api/save/{r['id']}", json={"skip": skip}, headers=head)
        self.assertIn("Epikriz-maskeli.pdf", s.headers["content-disposition"])
        body = pymupdf.open("pdf", s.content)[0].get_text()
        self.assertIn("10000000146", body)
        self.assertNotIn("Kızılırmak", body)
        self.assertEqual(c.post(f"/api/save/{r['id']}", json={}).status_code, 403)


class ZorDuzenler(unittest.TestCase):
    """Gerçek belgelerde görülen düzenlerin uydurma verili karşılıkları."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_kayan_hucreli_tablo(self):
        pdf = pymupdf.open()
        page = pdf.new_page()
        font = pymupdf.Font()
        w = pymupdf.TextWriter(page.rect)

        def put(x, y, s):
            w.append((x, y), s, font=font, fontsize=9)

        put(30, 40, "Hasta No : 55512345")
        put(300, 40, "Şube Adı: Örnek Hst. Merkez")
        put(30, 55, "Hasta Adı Soyadı : NAZLI ÖRNEKOĞLU")
        for x, s in ((30, "İlaç Adı"), (160, "Tipi"), (200, "Dozu"), (250, "Doktor Adı"), (330, "Plan Saati"), (410, "Uygulama Zamanı")):
            put(x, 90, s)
        for y in (110, 160, 210):
            put(30, y, "IZOTONIK NACl")
            put(30, y + 12, "100 ml PVC")
            put(160, y, "Planlı")
            put(200, y, "4 x 96")
            put(250, y, "Selma Naz")
            put(250, y + 12, "Uydurmaz")
            put(330, y, "11.08.2026")
            put(410, y, "11/08/2026 17:34:28Kerem")
            put(410, y + 12, "Deneme")
        w.write_text(page)
        src, out = self.dir / "t.pdf", self.dir / "o.pdf"
        pdf.save(src)
        job = engine.open_file(src)
        engine.save(job, out)
        with pymupdf.open(out) as done:
            left = done[0].get_text()
        for word in ("55512345", "NAZLI", "ÖRNEKOĞLU", "Selma", "Uydurmaz", "Kerem", "Deneme"):
            self.assertNotIn(word, left)
        for word in ("IZOTONIK NACl", "100 ml PVC", "Planlı", "İlaç Adı", "11.08.2026"):
            self.assertIn(word, left)
        text = job.reader.doc.text
        doctors = {s.label for s in job.found.spans if "Selma" in text[s.start:s.end]}
        self.assertEqual(len(doctors), 1)

    def test_eski_excel(self):
        import xlrd
        import xlwt

        book = xlwt.Workbook()
        ws = book.add_sheet("Fatura")
        bold = xlwt.easyxf("font: bold on")
        ws.write(0, 3, "Hasta No - Adı Soyadı")
        ws.write(0, 9, "55512345 NAZLI ÖRNEKOĞLU", bold)
        for c, h in enumerate(("Tarih", "UBB Kod", "Açıklama", "Adet", "Tutarı")):
            ws.write(2, c, h)
        ws.write(3, 0, "01.08.2026"); ws.write(3, 1, "8690000000017"); ws.write(3, 2, "Set, 18AB-5321234567"); ws.write(3, 3, 1); ws.write(3, 4, 10.5)
        ws.write(4, 0, "02.08.2026"); ws.write(4, 1, "70010"); ws.write(4, 2, "Yatak Ücreti Dr. Selma Uydurmaz Kardiyoloji"); ws.write(4, 3, 1); ws.write(4, 4, 20)
        ws.write(6, 0, "SGK Takip No :")
        ws.write(7, 5, "5X0ABCD")
        src, out = self.dir / "a.xls", self.dir / "o.xls"
        book.save(str(src))
        engine.save(engine.open_file(src), out)
        done = xlrd.open_workbook(str(out), formatting_info=True)
        sh = done.sheet_by_index(0)
        body = " ".join(str(c.value) for r in range(sh.nrows) for c in sh.row(r))
        for word in ("55512345", "NAZLI", "Selma", "Uydurmaz", "5X0ABCD"):
            self.assertNotIn(word, body)
        for word in ("18AB-5321234567", "8690000000017", "Kardiyoloji", "Yatak Ücreti"):
            self.assertIn(word, body)
        self.assertEqual(sh.cell_value(4, 4), 20)
        self.assertTrue(done.font_list[done.xf_list[sh.cell_xf_index(0, 9)].font_index].bold)

    def test_unvandan_sonra_brans(self):
        text = "Konsültasyon Dr. Öğr. Ü. Ali Varol Enfeksiyon Hastalıkları"
        found = detect.detect(Doc(text)).spans
        self.assertEqual([text[s.start:s.end] for s in found if s.kind == "PERSON"], ["Ali Varol"])

    def test_buyuk_harfli_klinik_cumle(self):
        text = "FİZİKİ MUAYENE : HER İKİ ALT KONKA HİPERTROFİK MUKOZA SOLUK\nŞİKAYETİ : BURUN TIKANIKLIĞI ARTMIŞ FAYDA GÖRMÜYOR"
        self.assertEqual([text[s.start:s.end] for s in detect.detect(Doc(text)).spans], [])

    def test_etiket_tablosu_ve_numaralar(self):
        pdf = pymupdf.open()
        page = pdf.new_page()
        w, font = pymupdf.TextWriter(page.rect), pymupdf.Font()
        xs, ys = (40, 130, 280, 370, 520), (60, 90, 120, 150)
        for x in xs:
            page.draw_line((x, ys[0]), (x, ys[-1]))
        for y in ys:
            page.draw_line((xs[0], y), (xs[-1], y))
        for x, y, s in (
            (44, 72, "Hastanın Adı"), (44, 84, "Soyadı"), (134, 78, "NAZLI ÖRNEKOĞLU"), (284, 72, "Protokol"), (284, 84, "Numarası"), (374, 78, "71190001"),
            (44, 108, "Cinsiyeti"), (134, 108, "Kadın"), (284, 108, "Çekim Tarihi"), (374, 108, "01.02.2024"),
            (44, 132, "LOINC Kodu"), (134, 132, "24875-7-Periferal"), (134, 144, "damar"), (284, 132, "Erişim"), (284, 144, "Numarası"), (374, 138, "71190001"),
            (40, 200, "BEZ PARANKİMİ HOMOJEN YAPILI OLUP NODÜL SAPTANMADI."), (40, 230, "Protokol No : Y 230009999"), (40, 245, "Tes. No : 139999"),
            (40, 260, "20200101777000abc12"), (40, 275, "141******99"),
        ):
            w.append((x, y), s, font=font, fontsize=9)
        w.write_text(page)
        src, out = self.dir / "k.pdf", self.dir / "o.pdf"
        pdf.save(src)
        engine.save(engine.open_file(src), out)
        with pymupdf.open(out) as done:
            left = done[0].get_text()
        for word in ("NAZLI", "71190001", "230009999", "139999", "20200101777000", "141******99"):
            self.assertNotIn(word, left)
        for word in ("Cinsiyeti", "Kadın", "LOINC Kodu", "Periferal", "NODÜL SAPTANMADI", "Protokol"):
            self.assertIn(word, left)

    def test_sozlesme(self):
        text = ('1.1 Bir taraftan, ÖRNEK MOBİLYA PAZARLAMA SANAYİ VE\nTİCARET LİMİTED ŞİRKETİ (VKN: 1234567890) "Franchise Veren", diğer taraftan '
                "deneme mahallesi 11 sokak no :8 bursa. Bu franchise alan ve franchise veren taraflar.\nFranchise Alan bedeli öder.\nNazlı Örnekoğlu\nTCKN: 10000000146")
        got = masked(text)
        for word in ("ÖRNEK MOBİLYA", "deneme mahallesi", "Nazlı", "10000000146", "1234567890"):
            self.assertNotIn(word, got)
        for word in ("1.1 Bir taraftan", "Franchise Veren", "Franchise Alan bedeli öder"):
            self.assertIn(word, got)

    def test_mavi_kase_kapanir(self):
        im = scan(["KIRA SOZLESMESI", "Bedel her ay odenir"])
        d = ImageDraw.Draw(im)
        for i in range(9):
            d.line((700, 1300 + i * 22, 1050, 1290 + i * 25), fill=(30, 50, 190), width=6)
        src, out = self.dir / "s.png", self.dir / "o.png"
        im.save(src)
        engine.save(engine.open_file(src), out)
        done = Image.open(out).convert("RGB")
        self.assertEqual(done.getpixel((875, 1311)), (0, 0, 0))
        self.assertIn("Bedel", " ".join(w[0] for w in ocr.read(done)))


class Numaralar(unittest.TestCase):
    def test_etiketi_listede_olmayan_numara(self):
        t = ("Poliçe No: 0001-2345678\nSözleşme numarası : SZ/2024/8891\nAbone No 4455667788\nDosya / Esas No: 2024/1187 E.\n"
             "Müşteri No: M-90871\nŞasi No: WVWZZZ1JZXW000001\nTesisat Nosu: 8812345\nVergi Kimlik Numarası 7739104828")
        out = masked(t)
        for v in ("0001-2345678", "SZ/2024/8891", "4455667788", "2024/1187", "M-90871", "WVWZZZ1JZXW000001", "8812345", "7739104828"):
            self.assertNotIn(v, out)

    def test_kisiye_ait_olmayan_numara_acik_kalir(self):
        t = "Sayfa No: 100\nLot No: AB12345\nDoküman No: HB.FR.0123\nYatak No: 312\nÜrün kodu: MB-90180\nSıra No: 1001\nRapor hazır, no 12"
        self.assertEqual(masked(t), t)

    def test_yan_yana_sutunda_alt_satira_kayan_vergi_no(self):
        doc = pymupdf.open()
        page, pen = doc.new_page(), None
        pen = pymupdf.TextWriter(page.rect)
        cols = {
            48: ["Satıcı", "ÖRNEK MOBİLYA PAZARLAMA", "SANAYİ VE TİCARET LİMİTED", "ŞİRKETİ", "Vergi dairesi / no: Çeşme /", "7739104828"],
            215: ["Alıcı", "Nehir Akarsu", "Hayali market karşısı", "0533 222 33 44"],
            385: ["Fatura", "Akarsu İnşaat", "Vergi dairesi / no: Edremit VD /", "1234567890", "Hayali market karşısı"],
        }
        for x, lines in cols.items():
            for i, line in enumerate(lines):
                pen.append((x, 150 + 12 * i), line, font=pymupdf.Font(), fontsize=9)
        pen.write_text(page)
        path = Path(tempfile.mkdtemp()) / "siparis.pdf"
        doc.save(path)
        job = engine.open_file(path)
        out = path.with_name("cikti.pdf")
        engine.save(job, out)
        text = pymupdf.open(out)[0].get_text()
        for v in ("7739104828", "1234567890", "ÖRNEK MOBİLYA", "ŞİRKETİ"):
            self.assertNotIn(v, text)
        self.assertIn("Vergi dairesi", text)


@mock.patch.dict(os.environ, {"MASKDATA_SESSIZ": "1"})
class Arayuz(unittest.TestCase):
    """Arayüzün kullandığı geri alma ve toplu indirme uçları."""

    def setUp(self):
        from fastapi.testclient import TestClient

        self.c, self.head = TestClient(server.app), {"X-Maskdata": server.TOKEN}
        box = {**server.settings.DEFAULT, "keep": [], "always": [], "show_kinds": []}
        for name, fn in (("load", lambda: {k: list(v) if isinstance(v, list) else v for k, v in box.items()}), ("store", lambda d: box.update(d) or box)):
            p = mock.patch.object(server.settings, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)
        self.box = box

    def open(self, name, text):
        r = self.c.post("/api/open", headers=self.head, files={"file": (name, text.encode())})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_ifade_geri_alinir_hatirlanan_da_silinir(self):
        a = self.open("a.txt", "Telefon 0532 111 22 33\nZümrütova dosyası geldi.\n")
        b = self.c.post(f"/api/term/{a['id']}", headers=self.head, json={"text": "Zümrütova", "remember": True}).json()
        self.assertIn("Zümrütova", [s["text"] for s in b["spans"]])
        self.assertEqual(self.box["always"], ["Zümrütova"])
        u = self.c.post(f"/api/term/{a['id']}/undo", headers=self.head).json()
        self.assertEqual([s["text"] for s in u["spans"]], [s["text"] for s in a["spans"]])
        self.assertEqual(self.box["always"], [])
        self.assertEqual(self.c.post(f"/api/term/{a['id']}/undo", headers=self.head).status_code, 409)

    def test_hepsi_tek_zipte_ayni_adlar_ezilmez(self):
        ids = [self.open("not.txt", f"Telefon 0532 111 22 3{n}\n")["id"] for n in (1, 2)]
        r = self.c.post("/api/save-all", headers=self.head, json=[{"id": i} for i in ids])
        self.assertEqual(r.status_code, 200, r.text)
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            self.assertEqual(sorted(z.namelist()), ["not-maskeli-2.txt", "not-maskeli.txt"])
            for n in z.namelist():
                self.assertNotIn("0532", z.read(n).decode())


class Toplu(unittest.TestCase):
    """Toplu maskeleme: sırayla işlenir, tek zip olur, kayıt indirirken yazılır."""

    def setUp(self):
        from fastapi.testclient import TestClient

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.dict("os.environ", {"MASKDATA_HOME": tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.c, self.head = TestClient(server.app), {"X-Maskdata": server.TOKEN}
        self.bid = self.c.post("/api/batch", headers=self.head).json()["id"]
        self.addCleanup(self.c.delete, f"/api/batch/{self.bid}", headers=self.head)

    def add(self, name, data, path=""):
        return self.c.post(f"/api/batch/{self.bid}/file", headers=self.head, files={"file": (name, data)}, data={"path": path or name})

    def zip(self):
        r = self.c.get(f"/api/batch/{self.bid}/zip", headers=self.head)
        self.assertEqual(r.status_code, 200, r.text)
        return r, zipfile.ZipFile(io.BytesIO(r.content))

    def test_klasor_duzeni_korunur_bozuk_dosya_digerlerini_durdurmaz(self):
        open_jobs = len(server._jobs)
        for path in ("servis/a/not.txt", "servis/b/not.txt", "../../not.txt", "not.txt"):
            self.assertEqual(self.add("not.txt", b"Telefon 0532 111 22 33\n", path).status_code, 200)
        self.assertEqual(self.add("bos.txt", b"").status_code, 422)
        self.assertEqual(len(server._jobs), open_jobs)          # asıl belgeler bellekte beklemez
        self.assertEqual(kayit.all_records(), [])               # indirilmeden kayıt yok
        r, z = self.zip()
        self.assertEqual(sorted(z.namelist()), ["not-maskeli-2.txt", "not-maskeli.txt", "servis/a/not-maskeli.txt", "servis/b/not-maskeli.txt"])
        for n in z.namelist():
            self.assertNotIn("0532", z.read(n).decode())
        self.assertEqual(r.headers["X-Records"], "1,2,3,4")
        self.assertEqual([x["yol"] for x in kayit.all_records()], ["toplu"] * 4)
        self.assertEqual(self.zip()[0].headers["X-Records"], "1,2,3,4")      # yeniden indirmek yeni kayıt açmaz
        self.assertEqual(len(kayit.all_records()), 4)
        self.assertTrue(kayit.check()["ok"])

    def test_incelenen_hali_listedekinin_yerine_gecer(self):
        data = "Telefon 0532 111 22 33\nZümrütova dosyası geldi.\n".encode()
        n = self.add("a.txt", data, "k/a.txt").json()["n"]
        doc = self.c.post("/api/open", headers=self.head, files={"file": ("a.txt", data)}).json()
        self.addCleanup(self.c.delete, f"/api/job/{doc['id']}", headers=self.head)
        self.c.post(f"/api/term/{doc['id']}", headers=self.head, json={"text": "Zümrütova"})
        r = self.c.post(f"/api/batch/{self.bid}/{n}", headers=self.head, json={"id": doc["id"]})
        self.assertEqual(r.status_code, 200, r.text)
        _, z = self.zip()
        self.assertEqual(z.namelist(), ["k/a-maskeli.txt"])
        self.assertNotIn("Zümrütova", z.read("k/a-maskeli.txt").decode())
        self.assertEqual(len(kayit.all_records()), 1)


class Kayit(unittest.TestCase):
    """Maskeleme kaydı: sayılar doğru, kişisel veri yok, sonradan oynanınca görünür."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        p = mock.patch.dict(os.environ, {"MASKDATA_HOME": tmp.name, "MASKDATA_SESSIZ": "1"})
        p.start()
        self.addCleanup(p.stop)

    def client(self):
        from fastapi.testclient import TestClient

        c = TestClient(server.app)
        c.headers["X-Maskdata"] = server.TOKEN
        return c

    def save(self, c, name="Ayşe Yılmaz epikriz.txt", **body):
        job = c.post("/api/open", files={"file": (name, NOTE.encode())}).json()
        return job, c.post(f"/api/save/{job['id']}", json=body)

    def test_kayitta_ve_raporda_kisisel_veri_yok(self):
        c = self.client()
        job, r = self.save(c)
        self.assertEqual(r.headers["X-Records"], "1")
        rec = kayit.get(1)
        self.assertEqual(kayit.places(rec["kapali"]), len(job["spans"]))
        self.assertIn("Hasta", rec["kapali"])
        import hashlib
        self.assertEqual(rec["cikti"], hashlib.sha256(r.content).hexdigest())
        self.assertEqual(rec["kaynak"], hashlib.sha256(NOTE.encode()).hexdigest())
        pdf = c.get("/api/records/1/pdf").content
        with pymupdf.open("pdf", pdf) as d:
            shown = "\n".join(p.get_text() for p in d)
        self.assertIn("Maskeleme raporu", shown)
        from openpyxl import load_workbook
        sheet = load_workbook(io.BytesIO(c.get("/api/records/excel").content))
        cells = "\n".join(str(v) for ws in sheet for row in ws.iter_rows(values_only=True) for v in row)
        raw = (self.home / "kayitlar.jsonl").read_text(encoding="utf-8")
        for where in (raw, shown, cells):
            for s in job["spans"]:
                if len(s["text"]) > 3:
                    self.assertNotIn(s["text"], where)
            self.assertNotIn("epikriz", where)

    def test_acik_birakilanlar_sayilir(self):
        c = self.client()
        job = c.post("/api/open", files={"file": ("a.txt", NOTE.encode())}).json()
        one = next(s for s in job["spans"] if s["kind"] == "TCKN")
        c.post(f"/api/save/{job['id']}", json={"skip": [[one["start"], one["end"]]]})
        rec = kayit.get(1)
        self.assertEqual(rec["acik"], {"T.C. Kimlik No": [1, 1]})
        self.assertNotIn("T.C. Kimlik No", rec["kapali"])

    def test_bakilan_ve_bakilmayan_ayrilir(self):
        text = "Toprak uğradı. Deniz geldi."
        a, b = (Span(0, 6, "PERSON", .3, ""), Span(15, 20, "PERSON", .3, ""))
        src = self.home / "a.txt"
        src.write_text(text, encoding="utf-8")
        job = engine.open_file(src)
        job.found = detect.Found([], [a, b], True)
        kayit.add(job, "belge", src, b"x", looked=["Deniz"])
        rec = kayit.get(1)
        self.assertEqual((rec["bakildi"], rec["bakilmadi"]), (1, 1))

    def test_oynanan_kayit_gorunur(self):
        c = self.client()
        for _ in range(3):
            self.save(c)
        self.assertEqual(kayit.check(), {"ok": True, "at": 4, "count": 3})
        path = self.home / "kayitlar.jsonl"
        good = path.read_text(encoding="utf-8")
        lines = good.splitlines(True)
        path.write_text(lines[0] + lines[1].replace('"model": true', '"model": false').replace('"yol": "belge"', '"yol": "komut"') + lines[2], encoding="utf-8")
        self.assertEqual((kayit.check()["ok"], kayit.check()["at"]), (False, 2))
        path.write_text(lines[0] + lines[2], encoding="utf-8")
        self.assertFalse(kayit.check()["ok"])
        path.write_text(lines[0] + lines[1], encoding="utf-8")      # sondan silme
        self.assertFalse(kayit.check()["ok"])

    def test_yarim_satir_yeni_kaydi_bozmaz(self):
        c = self.client()
        self.save(c)
        with (self.home / "kayitlar.jsonl").open("a") as f:
            f.write('{"no": 2, "za')
        _, r = self.save(c)
        self.assertEqual(r.headers["X-Records"], "2")
        self.assertIsNotNone(kayit.get(2))
        self.assertFalse(kayit.check()["ok"])

    def test_studyoda_yazilan_ad_kayda_girmez(self):
        img = io.BytesIO()
        Image.new("RGB", (400, 300), "white").save(img, "PNG")
        c = self.client()
        job = c.post("/api/studio", files={"file": ("a.png", img.getvalue())}).json()
        boxes = [{"page": 0, "rect": [.1, .1, .5, .2], "label": x} for x in ("Zeynep Örnek", "TCKN")]
        self.assertEqual(c.post(f"/api/studio/save/{job['id']}", json={"boxes": boxes}).status_code, 200)
        self.assertEqual(kayit.get(1)["kapali"], {"Özel": [1, 1], "TCKN": [1, 1]})
        self.assertNotIn("Zeynep", (self.home / "kayitlar.jsonl").read_text(encoding="utf-8"))

    def test_sag_tik_ve_ayarlar(self):
        src = self.home / "=not.txt"
        src.write_text(NOTE, encoding="utf-8")
        server.settings.store({"record_user": "  Kalite  Birimi ", "record_names": True})
        self.assertIn(sagtik.run([src]), (0, 2))
        rec = kayit.get(1)
        self.assertEqual((rec["yol"], rec["kullanici"], rec["dosya"]), ("sagtik", "Kalite Birimi", "=not.txt"))
        from openpyxl import load_workbook
        cell = load_workbook(io.BytesIO(kayit.excel([rec])))["Kayıtlar"]["F2"]
        self.assertEqual((cell.value, cell.data_type), ("=not.txt", "s"))

    def test_kayit_yazilamazsa_belge_yine_iner(self):
        c = self.client()
        with mock.patch.object(kayit, "_sirayla", side_effect=OSError("disk dolu")):
            _, r = self.save(c)
        self.assertEqual((r.status_code, r.headers["X-Records"]), (200, "0"))


class SagTik(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    @unittest.skipUnless(HAS_NER, "model yok")
    def test_ciktiyi_yanina_yazar_ustune_yazmaz(self):
        src = self.dir / "not.txt"
        src.write_text(NOTE, encoding="utf-8")
        (self.dir / "not-maskeli.txt").write_text("eski", encoding="utf-8")
        (self.dir / "not-maskeli-kontrol-edin.txt").write_text("eski", encoding="utf-8")
        self.assertIn(sagtik.run([src]), (0, 2))
        self.assertEqual((self.dir / "not-maskeli.txt").read_text(encoding="utf-8"), "eski")
        self.assertEqual((self.dir / "not-maskeli-kontrol-edin.txt").read_text(encoding="utf-8"), "eski")
        new = [f for f in self.dir.iterdir() if f.stem.endswith("-2")]
        self.assertEqual(len(new), 1)
        self.assertNotIn("10000000146", new[0].read_text(encoding="utf-8"))
        self.assertEqual(src.read_text(encoding="utf-8"), NOTE)

    def test_hata_bos_dosya_birakmaz(self):
        src = self.dir / "bozuk.pdf"
        src.write_bytes(b"pdf degil")
        self.assertEqual(sagtik.run([src]), 1)
        self.assertEqual([f.name for f in self.dir.iterdir()], ["bozuk.pdf"])

    def test_mac_hizli_eylem(self):
        flow = sagtik.mac_workflow(self.dir, python="/Kullanici Adi/.venv/bin/python")
        doc = plistlib.loads((flow / "Contents" / "document.wflow").read_bytes())
        cmd = doc["actions"][0]["action"]["ActionParameters"]["COMMAND_STRING"]
        self.assertTrue(cmd.startswith("'/Kullanici Adi/.venv/bin/python' -m maskdata --sagtik \"$@\""), cmd)
        info = plistlib.loads((flow / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(info["NSServices"][0]["NSMenuItem"]["default"], "Maskingmydata ile filtrele")


class Studyo(unittest.TestCase):
    def _open(self, client, name, data):
        r = client.post("/api/studio", headers={"X-Maskdata": server.TOKEN}, files={"file": (name, data)})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_yalniz_cizilen_kutu_kapanir(self):
        from fastapi.testclient import TestClient

        pdf = pymupdf.open()
        page = pdf.new_page()
        page.insert_text((72, 100), "GIZLI-SATIR 10000000146", fontsize=14)
        page.insert_text((72, 400), "ACIK-SATIR", fontsize=14)
        data = pdf.tobytes()
        c = TestClient(server.app)
        with mock.patch.object(ocr, "page", side_effect=AssertionError("tarama çalışmamalı")), \
             mock.patch.object(detect, "detect", side_effect=AssertionError("tespit çalışmamalı")):
            job = self._open(c, "a.pdf", data)
        h = job["pages"][0]["h"]
        body = {"boxes": [{"page": 0, "rect": [0, 80 / h, 1, 110 / h], "label": "Özel"}], "labels": True}
        r = c.post(f"/api/studio/save/{job['id']}", headers={"X-Maskdata": server.TOKEN}, json=body)
        self.assertEqual(r.status_code, 200, r.text)
        text = pymupdf.open("pdf", r.content)[0].get_text()
        self.assertNotIn("10000000146", text)
        self.assertIn("ACIK-SATIR", text)
        r = c.post(f"/api/studio/save/{job['id']}", headers={"X-Maskdata": server.TOKEN}, json={"boxes": []})
        self.assertEqual(r.status_code, 422)

    def test_goruntu(self):
        from fastapi.testclient import TestClient

        buf = io.BytesIO()
        Image.new("RGB", (400, 300), "white").save(buf, "PNG")
        c = TestClient(server.app)
        job = self._open(c, "a.png", buf.getvalue())
        body = {"boxes": [{"page": 0, "rect": [0.1, 0.1, 0.5, 0.5], "label": ""}], "labels": False}
        r = c.post(f"/api/studio/save/{job['id']}", headers={"X-Maskdata": server.TOKEN}, json=body)
        out = Image.open(io.BytesIO(r.content))
        self.assertEqual((out.getpixel((100, 100)), out.getpixel((300, 200))), ((0, 0, 0), (255, 255, 255)))

    def test_metin_dosyasi_reddedilir(self):
        p = Path(tempfile.mkdtemp()) / "a.txt"
        p.write_text("x", encoding="utf-8")
        with self.assertRaises(MaskError):
            engine.open_manual(p)


class Veritabani(unittest.TestCase):
    """Sahte kopya: hiçbir gerçek değer kalmaz, yapı ve tablolar arası bağlar bozulmaz."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def run_file(self, name, data, **opt):
        path, out = self.dir / name, self.dir / ("out-" + name)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        job = engine.open_file(path, settings.options())
        engine.save(job, out, **opt)
        return job, out.read_text(encoding="utf-8-sig", errors="surrogateescape")

    def test_sutun_adlari(self):
        for name, kind in {"ad_soyad": "PERSON", "musteriAdi": "PERSON", "full_name": "PERSON", "dogum_tarihi": "BIRTH", "cep_telefonu": "PHONE", "customerPhone": "PHONE",
                           "address_line1": "ADDRESS", "PASSWORD_HASH": "SECRET", "national_id": "TCKN", "username": "ID", "ip_address": "IP"}.items():
            self.assertEqual(labels.db_role("", name)[0], kind, name)
        for name in ("id", "musteri_id"):
            self.assertEqual(labels.db_role("", name), "id")
        self.assertEqual(labels.db_role("urunler", "ad"), "notr")
        self.assertEqual(labels.db_role("musteriler", "ad"), ("PERSON", ""))
        self.assertIsNone(labels.db_role("", "ozel_alan"))

    def test_csv_ad_sutunu_sizmaz(self):
        """Eskiden "ad_soyad" tanınmıyor, ad açık kalıyor ve çıktı yine de hazır sayılıyordu."""
        job, out = self.run_file("a.csv", "id,ad_soyad,tckn,ozel_alan\n1,Ayşe Yılmaz,10000000146,\n2,mehmet demir,12345678950,serbest bir metin\n")
        self.assertNotRegex(out, "Ayşe|Yılmaz|mehmet|demir|10000000146|12345678950")
        self.assertEqual(job.found.open_columns, ["ozel_alan"])
        self.assertTrue(job.needs_review)
        self.assertNotIn("serbest bir metin", out)
        self.assertIn("ozel_alan", " ".join(job.notes))
        self.assertNotIn("ozel_alan", " ".join(job.safe_notes))

    def test_sahte_deger_birebir(self):
        f = fake.Faker(b"k" * 32)
        real = [t for n in range(100_000_000, 100_003_000) if rules.valid_tckn(t := self.tckn(n))]
        new = [f.value("TCKN", t) for t in real]
        self.assertEqual(len(set(new)), len(real))
        self.assertTrue(all(map(rules.valid_tckn, new)))
        self.assertEqual(len({f._digits(str(n)) for n in range(100, 1000)}), 900)
        self.assertTrue(all(int(f._digits(str(n))) < 2**31 for n in range(2_000_000_000, 2_000_000_300)))
        self.assertTrue(rules.valid_iban(f.value("IBAN", "TR33 0006 1005 1978 6457 8413 26")))
        self.assertEqual(f.value("PHONE", "05321234567")[1:], "".join(c for c in f.value("PHONE", "+90 532 123 45 67") if c.isdigit())[2:])
        self.assertEqual(f.value("PERSON", "Ayşe Yılmaz", "x.ad_soyad"), f.value("PERSON", "Ayşe", "x.ad") + " " + f.value("PERSON", "Yılmaz", "x.soyad"))
        self.assertNotEqual(f.value("TCKN", real[0]), fake.Faker(b"z" * 32).value("TCKN", real[0]))

    @staticmethod
    def tckn(n):
        d = [int(c) for c in str(n)]
        d.append((7 * sum(d[0:9:2]) - sum(d[1:8:2])) % 10)
        return "".join(map(str, d)) + str(sum(d) % 10)

    def test_sql_yuklenir_ve_baglar_korunur(self):
        import sqlite3

        dump = """-- Ayse'nin dökümü
CREATE TABLE uyeler (id integer PRIMARY KEY, ad_soyad text NOT NULL, tckn char(11) UNIQUE, eposta text, durum text DEFAULT 'aktif');
CREATE TABLE siparis (id integer, uye_tckn char(11) REFERENCES uyeler(tckn), teslim_alan text, tutar numeric);
INSERT INTO uyeler VALUES (1,'Ayşe Yılmaz','10000000146','ayse@ornek.com','aktif'),(2,'Zeynep O''Hara','11111111110',NULL,'pasif');
INSERT INTO siparis (tutar, uye_tckn, teslim_alan, id) VALUES (199.90, 10000000146, 'Ayşe Yılmaz; (evde)', 5);
"""
        job, out = self.run_file("d.sql", dump)
        self.assertNotRegex(out, "Yılmaz|O''Hara|10000000146|11111111110|ayse@")
        db = sqlite3.connect(":memory:")
        db.executescript(out)
        self.assertEqual(db.execute("select count(*) from uyeler u join siparis s on s.uye_tckn = u.tckn").fetchone(), (1,))
        self.assertEqual(db.execute("select id, durum from uyeler order by id").fetchall(), [(1, "aktif"), (2, "pasif")])
        self.assertEqual(db.execute("select id, tutar from siparis").fetchall(), [(5, 199.9)])
        self.assertEqual(out.split("INSERT")[0].split("\n", 1)[1], dump.split("INSERT")[0].split("\n", 1)[1])
        db.close()

    def test_copy_ve_mysql(self):
        settings.decide("uye.notlar", True)
        self.addCleanup(settings.decide, "uye.notlar", None)
        _, out = self.run_file("c.sql", "COPY public.uye (id, ad, notlar, tckn) FROM stdin;\n1\tAyşe\tsatır\\nbaşı\t10000000146\n2\t\\N\t\\N\t\\N\n\\.\nSELECT 1;\n")
        self.assertIn("satır\\nbaşı", out)
        self.assertIn("2\t\\N\t\\N\t\\N\n\\.\nSELECT 1;", out)
        self.assertNotRegex(out, "Ayşe|10000000146")
        _, out = self.run_file("m.sql", "/*!40101 SET NAMES utf8mb4 */;\nINSERT INTO `uye` (`ad`,`tckn`,`yol`) VALUES ('Ay\\'şe (x),','10000000146','C:\\\\'),('Fatma','11111111110',NULL);\n")
        self.assertNotRegex(out, "şe |Fatma|10000000146|11111111110")
        self.assertIn("'C:\\\\'),(", out)
        self.assertTrue(out.startswith("/*!40101 SET NAMES utf8mb4 */;"))

    def test_sql_kapali_hata_verir(self):
        for bad in ("INSERT INTO a VALUES ('Ayşe", "INSERT INTO a VALUES (1, 'x'", "COPY a (b) FROM stdin;\nAyşe\n", "PGDMP..."):
            with self.assertRaises(MaskError):
                self.run_file("b.sql", bad)
        self.assertFalse((self.dir / "out-b.sql").exists())

    def test_excel_turleri_kalir(self):
        from datetime import datetime
        from openpyxl import Workbook, load_workbook
        wb = Workbook()
        wb.active.append(["id", "ad_soyad", "tckn", "dogum_tarihi"])
        wb.active.append([1, "Bahriye Ünal", 10000000146, datetime(1990, 5, 1)])
        path, out = self.dir / "a.xlsx", self.dir / "o.xlsx"
        wb.save(path)
        engine.save(engine.open_file(path), out, fake=True)
        row = [c.value for c in load_workbook(out).active[2]]
        self.assertEqual([type(v) for v in row], [int, str, int, datetime])
        self.assertTrue(rules.valid_tckn(str(row[2])))
        self.assertNotIn(row[3], (None, datetime(1990, 5, 1)))

    def test_sutun_onayi(self):
        dump = "INSERT INTO uye (id, notlar, puan, maas) VALUES (1,'mavi dosya, Ayşe Yılmaz aradı','2024-05-01',45000),(2,'t',NULL,52000);"
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, MASKDATA_HOME=d):
            job, out = self.run_file("o.sql", dump)
            self.assertNotIn("mavi dosya", out)
            self.assertEqual(job.found.open_columns, ["uye.notlar"])
            settings.decide("uye.notlar", True)
            settings.decide("uye.maas", False)
            job, out = self.run_file("o.sql", dump)
            self.assertIn("mavi dosya", out)
            self.assertNotIn("Yılmaz", out)           # açık sütunda da ad kapanır
            self.assertNotRegex(out, "45000|52000")
            self.assertFalse(job.needs_review)
            settings.store({"labels": True})          # başka ayar kaydedilince karar kalır
            self.assertTrue(settings.options().columns["uye.notlar"])
            settings.decide("uye.notlar", None)
            self.assertNotIn("mavi dosya", self.run_file("o.sql", dump)[1])

    def test_csv_onayi_basliga_baglidir(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, MASKDATA_HOME=d):
            job, _ = self.run_file("a.csv", "id,email,notlar\n1,a@b.com,mavi dosya\n")
            settings.decide(next(c["key"] for c in job.found.columns if c["name"] == "notlar"), True)
            self.assertIn("mavi dosya", self.run_file("b.csv", "id,email,notlar\n1,a@b.com,mavi dosya\n")[1])
            self.assertNotIn("mavi dosya", self.run_file("c.csv", "id,tckn,notlar\n1,,mavi dosya\n")[1])

    def test_sunucu_onayi(self):
        from fastapi.testclient import TestClient
        c, head = TestClient(server.app), {"X-Maskdata": server.TOKEN}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, MASKDATA_HOME=d):
            dump = {"file": ("a.sql", b"INSERT INTO uye (id, notlar) VALUES (1,'mavi dosya');")}
            a, b = (c.post("/api/open", files=dump, headers=head).json() for _ in range(2))
            self.assertTrue(a["columns"][0]["waiting"])
            self.assertEqual(c.post(f"/api/column/{a['id']}", json={"key": "yok.boyle", "open": True}, headers=head).status_code, 404)
            c.put("/api/settings", json={"columns": {"uye.notlar": {"acik": True}}}, headers=head)
            self.assertEqual(settings.load()["columns"], {})
            c.post(f"/api/column/{a['id']}", json={"key": "uye.notlar", "open": True}, headers=head)
            for job in (a, b):
                self.assertIn("mavi dosya", c.post(f"/api/save/{job['id']}", json={}, headers=head).text)
            c.post(f"/api/column/{b['id']}", json={"key": "uye.notlar", "open": False}, headers=head)
            for job in (a, b):
                self.assertNotIn("mavi dosya", c.post(f"/api/save/{job['id']}", json={}, headers=head).text)

    def test_yapidan_okunanlar(self):
        """Gerçek bir dökümde görülen düzenler: ENUM, JSON, dizi ve id adını taşımayan bağ sütunu."""
        import json
        dump = """CREATE TYPE public."Asama" AS ENUM ('HAZIR','BITTI');
CREATE TABLE public.urun (id uuid NOT NULL, baslik text, etiketler text[]);
CREATE TABLE public."_Bag" ("A" uuid NOT NULL, ref text, "uretimAsamasi" public."Asama", ek jsonb);
COPY public.urun (id, baslik, etiketler) FROM stdin;
3f2a9c1e-1111-4222-8333-aabbccddeeff	masa ABCD	{mavi,kara}
\\.
COPY public."_Bag" ("A", ref, "uretimAsamasi", ek) FROM stdin;
3f2a9c1e-1111-4222-8333-aabbccddeeff	masa ABCD	HAZIR	{"musteri": {"adi": "Fatma", "yas": 41, "ok": true}, "liste": ["x y", "fatma@ornek.com"]}
\\.
ALTER TABLE ONLY public."_Bag"
    ADD CONSTRAINT a FOREIGN KEY ("A") REFERENCES public.urun(id) ON DELETE CASCADE;
ALTER TABLE ONLY public."_Bag"
    ADD CONSTRAINT b FOREIGN KEY (ref) REFERENCES public.urun(baslik);
"""
        job, out = self.run_file("y.sql", dump)
        self.assertEqual(out.count("3f2a9c1e-1111-4222-8333-aabbccddeeff"), 2)
        self.assertNotRegex(out, "masa ABCD|Fatma|fatma@|x y|mavi")
        first, second = (line.split("\t") for line in out.split("\n") if "\t" in line)
        self.assertEqual(first[1], second[1])
        self.assertEqual(second[2], "HAZIR")
        self.assertRegex(first[2], r"^\{Gizli-\w+\}$")
        ek = json.loads(second[3])
        self.assertEqual((list(ek), list(ek["musteri"]), ek["musteri"]["ok"], type(ek["musteri"]["yas"])), (["musteri", "liste"], ["adi", "yas", "ok"], True, int))
        self.assertEqual({c["key"] for c in job.found.columns if c["name"] == "_Bag.ref"}, {"urun.baslik"})

    def test_bozuk_anahtar_yenilenmez(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, MASKDATA_HOME=d):
            self.assertEqual(fake.key(), fake.key())
            (Path(d) / "sahte.anahtar").write_text("bozuk")
            with self.assertRaises(MaskError):
                fake.key()


HAS_EN = ner.model_dir("ner-en") is not None
LETTER = """Patient Name: Margaret O'Brien
Date of Birth: 03/14/1962    Account #: 48291034
The patient was seen by Dr. Steven Calloway and her husband Brian was informed. Metformin 500 mg was continued for Parkinson disease.
Please send the report to 742 Maple Avenue, Austin, TX 78701 or call (217) 555-0142. SSN: 078-05-1120.
Will you ask Ayşe Yılmaz about the price?"""


@unittest.skipUnless(HAS_NER and HAS_EN, "İngilizce modeli yok")
class Ingilizce(unittest.TestCase):
    def test_dil(self):
        self.assertEqual([english.language(t) for t in (NOTE, LETTER, "John Smith")], ["tr", "en", ""])
        whole, mark = english.areas("Hasta için bir kontrol yapıldı ve taburcu edildi.\nThe patient was discharged and is in good health.")
        self.assertEqual((mark[0], mark[-1]), (0, 2))

    def test_metin(self):
        out = masked(LETTER)
        for hidden in ("Margaret", "Brien", "03/14/1962", "48291034", "Calloway", "Brian", "742", "Austin", "78701", "555-0142", "078-05-1120", "Yılmaz"):
            self.assertNotIn(hidden, out)
        for kept in ("Metformin 500 mg", "Parkinson disease", "Will you ask", "price", "[Patient 1]", "[Doctor 1]", "[Date of Birth 1]"):
            self.assertIn(kept, out)

    def test_turkce_belgede_calismaz(self):
        with mock.patch.object(ner, "english", side_effect=AssertionError("gereksiz")):
            self.assertIn("[Hasta 1]", masked(NOTE))

    def test_model_yoksa_hazir_degil(self):
        with mock.patch.object(ner, "english", return_value=None), tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"
            p.write_text(LETTER, encoding="utf-8")
            job = engine.open_file(p)
            self.assertFalse(job.found.ner_ready)
            self.assertIn("İngilizce modeli", job.notes[0])
            self.assertTrue(detect.detect(Doc(NOTE)).ner_ready)

    def test_tablo_ve_kayit(self):
        with tempfile.TemporaryDirectory() as d:
            for head in ("Full Name,Birth Date,Mobile,Home Address,Position", "full_name,birth_date,mobile,home_address,position"):
                p, out = Path(d) / "a.csv", Path(d) / "o.csv"
                p.write_text(head + "\nTheodore Vance,1980-05-19,+44 20 7946 0958,\"12 High Street, Boise, Idaho 83702\",Driver\nNaomi Banks,04/25/1954,303.555.0142,\"9 N 5th St, Denver, CO 80203\",Accountant\n", encoding="utf-8")
                job = engine.open_file(p)
                engine.save(job, out)
                self.assertNotRegex(out.read_text(encoding="utf-8"), "Vance|Banks|1980|05-19|1954|0958|0142|Boise|Denver|80203")
        self.assertEqual(set(kayit._tally(detect.detect(Doc("Patient Name: Margaret Holloway\nThe patient was seen and is in good health.")).spans)), {"Hasta"})


if __name__ == "__main__":
    unittest.main()
