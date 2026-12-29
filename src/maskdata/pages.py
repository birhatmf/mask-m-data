"""PDF ve görüntüler: oku, maskele, tek geçişte doğrula."""
from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageSequence

from . import layout, ocr
from .model import Doc, MaskError, Rect, Span, fold

LOW_CONF = 0.75
_FONT = pymupdf.Font("helv")


def _barcodes(img: Image.Image) -> list[Rect]:
    import zxingcpp

    out = []
    for code in zxingcpp.read_barcodes(img.convert("L")):
        if code.valid:
            p = code.position
            xs = [q.x for q in (p.top_left, p.top_right, p.bottom_left, p.bottom_right)]
            ys = [q.y for q in (p.top_left, p.top_right, p.bottom_left, p.bottom_right)]
            out.append((min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3))
    return out


def _stamps(img: Image.Image) -> list[Rect]:
    """Taranmış sayfadaki mavi mürekkep: ıslak imza ve kaşe. Yazısı okunamasa da kapatılabilsin diye bulunur."""
    import cv2
    import numpy as np

    k = 900 / max(img.size)
    small = np.asarray(img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.BOX))
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    ink = ((hsv[..., 0] > 95) & (hsv[..., 0] < 140) & (hsv[..., 1] > 70) & (hsv[..., 2] > 40)).astype(np.uint8)
    if ink.mean() > 0.12:            # sayfanın kendisi mavi: form zemini ya da tablo rengi
        return []
    blob = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    out = []
    for i, (x, y, w, h, _) in enumerate(cv2.connectedComponentsWithStats(blob)[2][1:], 1):
        amount = int(ink[y:y + h, x:x + w].sum())
        vivid = int((ink[y:y + h, x:x + w] & (hsv[y:y + h, x:x + w, 1] > 110) & (hsv[y:y + h, x:x + w, 2] > 90)).sum())      # siyah yazının mavimsi gölgesi değil
        if w > 30 and h > 18 and vivid > 100 and amount < 0.5 * w * h:      # dolu renk alanı (logo, başlık) değil
            out.append(((x - 4) / k, (y - 4) / k, (x + w + 4) / k, (y + h + 4) / k))
    return out


def _render(page, side: float) -> tuple[Image.Image, float]:
    k = min(6.0, side / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples), k


def _note_quality(doc: Doc, page: int, words) -> None:
    if not words:
        doc.warnings.append(f"Sayfa {page + 1}: görüntüde yazı okunamadı. Sayfayı gözle kontrol edin.")
    elif sum(w[3] for w in words) / len(words) < LOW_CONF:
        doc.warnings.append(f"Sayfa {page + 1}: yazı zor okunuyor, kaçan bilgi olabilir.")
    elif sum(w[3] < 0.72 for w in words if len(w[0]) > 2) >= 3:
        doc.warnings.append(f"Sayfa {page + 1}: el yazısı veya kaşe gibi zor okunan yerler var. Bu yerlere gözle bakın.")


def _way(d) -> tuple[int, int]:
    return (1 if d[0] > 0 else -1, 0) if abs(d[0]) >= abs(d[1]) else (0, 1 if d[1] > 0 else -1)


def _along(r, way: tuple[int, int]) -> Rect:
    """Kutuyu yazının okunduğu yöne çevirir."""
    dx, dy = way
    xs = [r[0] * dx + r[1] * dy, r[2] * dx + r[3] * dy]
    ys = [r[1] * dx - r[0] * dy, r[3] * dx - r[2] * dy]
    return min(xs), min(ys), max(xs), max(ys)


class Pdf:
    def __init__(self, path: Path, password: str = ""):
        self.pdf = pymupdf.open(path)
        if self.pdf.needs_pass and not self.pdf.authenticate(password):
            raise MaskError("PDF parola korumalı. Doğru parolayı girip yeniden deneyin.")
        self.doc, self.codes, self.hidden = Doc(""), [], set()
        self.sizes = [(p.rect.width, p.rect.height) for p in self.pdf]
        for page in self.pdf:
            self._read(page)

    def _read(self, page) -> None:
        back = page.derotation_matrix
        area = page.rect.get_area() or 1
        cover = max(((pymupdf.Rect(i["bbox"]) & page.cropbox).get_area() / area for i in page.get_image_info()), default=0)
        # Yazı yönüne göre grupla: yan ya da ters duran satırlar kendi yönünde okunur
        groups: dict[tuple[int, int], list] = {}
        for b in page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]:
            for l in b.get("lines", ()):
                way = _way(l["dir"])
                groups.setdefault(way, []).extend(
                    (c["c"], _along(c["bbox"], way), tuple(c["bbox"]), 1.0, False) for s in l["spans"] for c in s["chars"]
                )
        if cover > 0.45 and groups and b"3 Tr" in page.read_contents():     # tarayıcının gizli, kayık metin katmanı
            self.hidden.add(page.number)
            groups = {}
        tables = []
        if (1, 0) in groups and not page.rotation:
            with contextlib.redirect_stdout(io.StringIO()):
                tables = [[[c for c in r.cells if c] for r in t.rows] for t in page.find_tables().tables if t.col_count > 1]
            tables = [t for t in ([r for r in t if r] for t in tables) if t]
        if cover > 0.03:
            img, k = _render(page, 2200)
            native = [pymupdf.Rect(c[2]) for g in groups.values() for c in g]
            main = max(groups, key=lambda w: len(groups[w]), default=None)
            words = []
            if groups:       # metni zaten olan sayfada yalnızca resimlerin içi okunur
                seen, grid = [], []
                for info in page.get_image_info():
                    r = (pymupdf.Rect(info["bbox"]) * page.rotation_matrix) & page.rect
                    if r.get_area() < 0.01 * area:
                        continue
                    x, y = max(0, int(r.x0 * k) - 8), max(0, int(r.y0 * k) - 8)
                    part = img.crop((x, y, min(img.width, int(r.x1 * k) + 8), min(img.height, int(r.y1 * k) + 8)))
                    seen += [(t, v, (b[0] + x, b[1] + y, b[2] + x, b[3] + y), c, o) for t, v, b, c, o in ocr.read(part)]
            else:
                seen, grid = ocr.page(img)
            if not groups:
                tables = [[[tuple(v / k for v in c) for c in r] for r in t] for t in grid]
            for text, view, box, conf, _ in seen:
                rect = pymupdf.Rect([v / k for v in box]) * back
                if any(rect.contains(pymupdf.Point((c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2)) for c in native):
                    continue
                pos = _along(rect, main) if main else tuple(v / k for v in view)
                words.append((text, pos, tuple(rect), conf, True))
            if not groups or len(words) > 5:
                _note_quality(self.doc, page.number, words)
            groups.setdefault(main or (1, 0), []).extend(words)
        for way, items in groups.items():
            layout.assemble(self.doc, items, page.number, tables if way == (1, 0) else ())
        img, k = _render(page, 1700)
        found = [(r, "Barkod") for r in _barcodes(img)] + ([(r, "Kaşe/imza") for r in _stamps(img)] if cover > 0.45 else [])
        self.codes += [(page.number, tuple(pymupdf.Rect([v / k for v in r]) * back), label) for r, label in found]

    def preview(self, n: int) -> bytes:
        img, _ = _render(self.pdf[n], 1500)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    def to_view(self, page: int, r: Rect) -> Rect:
        v, (w, h) = pymupdf.Rect(r) * self.pdf[page].rotation_matrix, self.sizes[page]
        return v.x0 / w, v.y0 / h, v.x1 / w, v.y1 / h

    def from_view(self, page: int, r: Rect) -> Rect:
        w, h = self.sizes[page]
        return tuple(pymupdf.Rect(r[0] * w, r[1] * h, r[2] * w, r[3] * h) * self.pdf[page].derotation_matrix)

    def save(self, out: Path, regions: list[tuple[int, Rect, str]], labels: bool) -> None:
        pdf = pymupdf.open("pdf", self.pdf.tobytes()) if not self.pdf.is_encrypted else self.pdf
        for n in self.hidden:
            pdf[n].add_redact_annot(pdf[n].cropbox, fill=False)
            pdf[n].apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        by_page: dict[int, list] = {}
        for n, r, label in regions:
            by_page.setdefault(n, []).append((pymupdf.Rect(r), label))
        for n, items in by_page.items():
            page = pdf[n]
            for r, _ in items:
                page.add_redact_annot(r, fill=(0, 0, 0))
            page.apply_redactions()
            left = [c for b in page.get_text("rawdict")["blocks"] if b["type"] == 0 for l in b["lines"] for s in l["spans"] for c in s["chars"] if c["c"].isalnum()]
            for c in left:
                x, y = (c["bbox"][0] + c["bbox"][2]) / 2, (c["bbox"][1] + c["bbox"][3]) / 2
                if any(r.x0 < x < r.x1 and r.y0 < y < r.y1 for r, _ in items):
                    raise MaskError(f"Sayfa {n + 1}: kapatılan alanın altında metin kaldı. Çıktı oluşturulmadı.")
            if labels and page.rotation == 0:
                pen = pymupdf.TextWriter(page.rect, color=(1, 1, 1))
                for r, label in items:
                    size = min(r.height * 0.8, 10, (r.width - 2) / max(0.1, _FONT.text_length(label, 1)))
                    if size >= 3.5:
                        w = _FONT.text_length(label, size)
                        pen.append((r.x0 + (r.width - w) / 2, r.y0 + r.height / 2 + size * 0.36), label, font=_FONT, fontsize=size)
                pen.write_text(page)
        for page in pdf:
            for a in list(page.annots() or []):
                page.delete_annot(a)
            for wd in list(page.widgets() or []):
                page.delete_widget(wd)
            for link in page.get_links():
                page.delete_link(link)
        pdf.set_metadata({})
        pdf.set_toc([])
        if pdf.xref_xml_metadata():
            pdf.del_xml_metadata()
        for name in list(pdf.embfile_names()):
            pdf.embfile_del(name)
        pdf.save(out, garbage=4, clean=True, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)


class Picture:
    def __init__(self, path: Path, password: str = ""):
        with Image.open(path) as im:
            self.format = im.format
            self.frames = [ImageOps.exif_transpose(f).convert("RGB") for f in ImageSequence.Iterator(im)]
        self.doc, self.codes = Doc(""), []
        self.sizes = [f.size for f in self.frames]
        self._read()

    def _read(self) -> None:
        for n, f in enumerate(self.frames):
            words, tables = ocr.page(f)
            _note_quality(self.doc, n, words)
            layout.assemble(self.doc, words, n, tables)
            self.codes += [(n, r, "Barkod") for r in _barcodes(f)] + [(n, r, "Kaşe/imza") for r in _stamps(f)]

    def preview(self, n: int) -> bytes:
        im = self.frames[n].copy()
        im.thumbnail((1500, 1500))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()

    def to_view(self, page: int, r: Rect) -> Rect:
        w, h = self.sizes[page]
        return r[0] / w, r[1] / h, r[2] / w, r[3] / h

    def from_view(self, page: int, r: Rect) -> Rect:
        w, h = self.sizes[page]
        return r[0] * w, r[1] * h, r[2] * w, r[3] * h

    def save(self, out: Path, regions: list[tuple[int, Rect, str]], labels: bool) -> None:
        frames = [f.copy() for f in self.frames]
        for n, r, label in regions:
            draw = ImageDraw.Draw(frames[n])
            draw.rectangle(r, fill="black")
            if labels:
                font = ImageFont.load_default(max(8, (r[3] - r[1]) * 0.7))
                w = draw.textlength(label, font=font)
                if w > r[2] - r[0] - 2:
                    font = ImageFont.load_default(max(1, font.size * (r[2] - r[0] - 2) / max(w, 1)))
                if font.size >= 8:
                    draw.text(((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), label, fill="white", font=font, anchor="mm")
        extra = {"save_all": True, "append_images": frames[1:]} if self.format == "TIFF" else {"quality": 92} if self.format == "JPEG" else {}
        frames[0].save(out, format=self.format, **extra)


class BlankPdf(Pdf):
    """Elle stüdyo: metin okunmaz, tarama yapılmaz. Yalnızca kayık gizli metin katmanı bulunur ki çıktıda kalmasın."""

    def _read(self, page) -> None:
        area = page.rect.get_area() or 1
        if any((pymupdf.Rect(i["bbox"]) & page.cropbox).get_area() > 0.45 * area for i in page.get_image_info()) and b"3 Tr" in page.read_contents():
            self.hidden.add(page.number)


class BlankPicture(Picture):
    def _read(self) -> None:
        pass


def leftovers(text: str, values: list[str]) -> bool:
    low = " ".join(fold(text).split())
    return any(v and v in low for v in values)
