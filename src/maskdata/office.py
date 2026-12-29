"""Word, Excel ve düz metin. Hepsi aynı metin tabanlı incelemeden geçer."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

from lxml import etree

from .model import Doc, MaskError, Span

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PARTS = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")


def group(cells: list, spans: list[Span]):
    """İçinde bulgu olan hücreler: (hücre sırası, bulgular). İki liste de konuma göre bir kez gezilir."""
    spans, i = sorted(spans, key=lambda s: s.start), 0
    for n, (start, end, *_) in enumerate(cells):
        while i < len(spans) and spans[i].end <= start:
            i += 1
        j = i
        while j < len(spans) and spans[j].start < end:
            j += 1
        if j > i:
            yield n, spans[i:j]


def _slices(spans: list[Span], start: int, end: int):
    for s in spans:
        a, b = max(s.start, start), min(s.end, end)
        if a < b:
            yield a - start, b - start, s


class Word:
    def __init__(self, path: Path, password: str = ""):
        try:
            with zipfile.ZipFile(path) as z:
                self.files = {i: z.read(i.filename) for i in z.infolist()}
        except zipfile.BadZipFile as exc:
            raise MaskError("Word dosyası açılamadı. Dosya bozuk ya da parola korumalı olabilir.") from exc
        self.trees, self.nodes, parts, pos = {}, [], [], 0
        safe = etree.XMLParser(resolve_entities=False, no_network=True)
        for info, data in self.files.items():
            if not _PARTS.search(info.filename):
                continue
            tree = self.trees[info] = etree.fromstring(data, safe)
            for dead in list(tree.iter(_W + "del", _W + "moveFrom")):       # silinmiş ama dosyada duran metin
                dead.getparent().remove(dead)
            prev_row = None
            for p in tree.iter(_W + "p"):
                cell = next(p.iterancestors(_W + "tc"), None)
                row = cell.getparent() if cell is not None else None
                if parts:
                    parts.append("\t" if row is not None and row is prev_row else "\n")
                    pos += 1
                prev_row = row
                for n in p.iter(_W + "t", _W + "tab", _W + "br"):
                    if next(n.iterancestors(_W + "p")) is not p:
                        continue
                    t = (n.text or "") if n.tag == _W + "t" else "\t" if n.tag == _W + "tab" else "\n"
                    if n.tag == _W + "t":
                        self.nodes.append((pos, pos + len(t), n))
                    elif next(n.iterancestors(), None) is not None and n.getparent().tag == _W + "tabs":
                        continue
                    parts.append(t)
                    pos += len(t)
        self.doc = Doc("".join(parts))
        if any(i.filename.startswith(("word/media/", "word/embeddings/")) for i in self.files):
            self.doc.warnings.append("Belgenin içinde görüntü ya da gömülü dosya var. Bunlar taranmadı, gözle kontrol edin.")

    def save(self, out: Path, spans: list[Span], labels: bool) -> None:
        done: set[int] = set()
        for start, end, node in self.nodes:
            text, new, p = node.text or "", [], 0
            for a, b, s in sorted(_slices(spans, start, end), key=lambda x: x[0]):
                new += [text[p:a], "" if id(s) in done else f"[{s.label}]" if labels else "█" * 6]
                done.add(id(s))
                p = b
            if new:
                node.text = "".join(new) + text[p:]
                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        for tree in self.trees.values():
            for el in tree.iter():
                for key in (_W + "author", _W + "initials"):
                    if key in el.attrib:
                        el.set(key, "")
            for el in tree.iter(_W + "instrText"):
                if "@" in (el.text or ""):
                    el.text = ""
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for info, data in self.files.items():
                name = info.filename
                if info in self.trees:
                    data = etree.tostring(self.trees[info], xml_declaration=True, encoding="UTF-8", standalone=True)
                elif name in ("docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"):
                    root = etree.fromstring(data)
                    for child in list(root):
                        root.remove(child)
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
                elif name.endswith(".rels"):
                    data = re.sub(rb'Target="mailto:[^"]*"', b'Target="about:blank"', data)
                elif name.startswith("docProps/thumbnail"):
                    data = b""
                z.writestr(name, data)


class Sheet:
    def __init__(self, path: Path, password: str = "", dialect=None):
        from openpyxl import load_workbook

        self.path = path
        self.csv = path.suffix.lower() == ".csv"
        warnings = []
        if self.csv:
            raw = decode(path.read_bytes())
            try:
                self.dialect = dialect or csv.Sniffer().sniff(raw[:4000], ";,\t")
                self.dialect.doublequote = True      # örnek satırlarda "" geçmezse Sniffer kapatıyor, tırnaklı değer yazılamıyor
            except csv.Error:
                self.dialect = csv.excel
            self.table = list(csv.reader(io.StringIO(raw), self.dialect))
            rows = [[(r, c, v) for c, v in enumerate(row)] for r, row in enumerate(self.table)]
        else:
            try:
                self.book = load_workbook(path, keep_links=False)
            except Exception as exc:
                raise MaskError("Excel dosyası açılamadı. Dosya bozuk ya da parola korumalı olabilir.") from exc
            with zipfile.ZipFile(path) as z:
                if any(n.startswith(("xl/media/", "xl/charts/")) for n in z.namelist()):
                    warnings.append("Belgedeki görüntü ve grafikler çıktıya aktarılmaz.")
            rows = []
            for ws in self.book.worksheets:
                for row in ws.iter_rows():
                    rows.append([(ws, cell, cell.value) for cell in row])
                rows.append(None)
        clean = []
        for row in rows:
            if row is None:
                clean.append(None)
                continue
            line = []
            for i, (a, b, v) in enumerate(row):
                if hasattr(v, "strftime"):
                    v = v.strftime("%d.%m.%Y")
                v = "" if v is None or str(v).startswith("=") else re.sub(r"[\t\n]", " ", str(v))
                if v.strip():
                    line.append(((a, b), i, v))
            clean.append(line)
        self.doc, self.cells = _sheet_doc(clean)
        self.names = {a: name for a, _, name in self.doc.cells}
        self.doc.warnings = warnings

    def save(self, out: Path, spans: list[Span], labels: bool, fake=None) -> None:
        for i, mine in group(self.cells, spans):
            start, end, (a, b), text = self.cells[i]
            value = masked(text, start, end, mine, labels, fake, self.names.get(start, ""))
            if self.csv:
                self.table[a][b] = value
            else:
                b.value, b.hyperlink = _typed(value, b.value) if fake else value, None
        if self.csv:
            buf = io.StringIO()
            csv.writer(buf, self.dialect).writerows(self.table)
            out.write_text(buf.getvalue(), encoding="utf-8-sig")
            return
        from openpyxl.packaging.core import DocumentProperties

        for ws in self.book.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    cell.comment = None
        self.book.properties = DocumentProperties()
        self.book.save(out)


class OldSheet:
    """Excel 97-2003 (.xls). Biçim korunarak yine .xls yazılır."""

    def __init__(self, path: Path, password: str = ""):
        import xlrd

        try:
            self.book = xlrd.open_workbook(str(path), formatting_info=True)
        except Exception as exc:
            raise MaskError("Excel dosyası açılamadı. Dosya bozuk ya da parola korumalı olabilir.") from exc
        rows = []
        for n, ws in enumerate(self.book.sheets()):
            for r in range(ws.nrows):
                row = []
                for c in range(ws.ncols):
                    cell = ws.cell(r, c)
                    v = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            v = xlrd.xldate_as_datetime(v, self.book.datemode).strftime("%d.%m.%Y")
                        except (ValueError, OverflowError):
                            pass
                    elif cell.ctype == xlrd.XL_CELL_NUMBER and v == int(v):
                        v = int(v)
                    if str(v).strip():
                        row.append(((n, r, c), c, re.sub(r"[\t\n]", " ", str(v))))
                rows.append(row)
            rows.append(None)
        self.doc, self.cells = _sheet_doc(rows)
        self.names = {a: name for a, _, name in self.doc.cells}
        raw = path.read_bytes()
        if any(magic in raw for magic in (b"\x89PNG", b"JFIF", b" EMF", b"\xd7\xcd\xc6\x9a")):
            self.doc.warnings.append("Excel dosyasındaki görüntüler ve barkodlar çıktıya aktarılmadı.")

    def save(self, out: Path, spans: list[Span], labels: bool, fake=None) -> None:
        import xlrd
        from xlutils.copy import copy

        book = copy(self.book)
        for i, mine in group(self.cells, spans):
            start, end, (n, r, c), text = self.cells[i]
            value = masked(text, start, end, mine, labels, fake, self.names.get(start, ""))
            if fake:
                cell = self.book.sheet_by_index(n).cell(r, c)
                value = _typed(value, datetime.min if cell.ctype == xlrd.XL_CELL_DATE else cell.value)
            ws = book.get_sheet(n)
            old = ws._Worksheet__rows.get(r)._Row__cells.get(c)
            ws.write(r, c, value)
            new = ws._Worksheet__rows.get(r)._Row__cells.get(c)
            if old is not None and new is not None:
                new.xf_idx = old.xf_idx          # hücre biçimi kalsın
        book.save(str(out))


def masked(text: str, start: int, end: int, spans: list[Span], labels: bool, fake=None, column: str = "") -> str:
    new, p = [], 0
    for x, y, s in sorted(_slices(spans, start, end), key=lambda q: q[0]):
        new += [text[p:x], fake.value(s.kind, text[x:y], column) if fake else f"[{s.label}]" if labels else "█" * 6]
        p = y
    return "".join(new) + text[p:]


def _typed(value: str, old):
    """Sahte değer, hücrenin eski türünde yazılır: sayı sayı, tarih tarih kalır."""
    if hasattr(old, "strftime"):
        try:
            new = datetime.strptime(value, "%d.%m.%Y")
        except ValueError:
            return value
        return new if isinstance(old, datetime) else new.date()
    return int(value) if isinstance(old, (int, float)) and re.fullmatch(r"[1-9]\d{0,14}", value) else value


def _sheet_doc(rows) -> tuple[Doc, list]:
    """Boş hücreleri atlayarak metin kurar, başlık satırlarından sütunları bulur."""
    from .labels import column_role

    heads = [row for prev, row in zip([None, *rows], rows) if prev is None and row]
    if heads and all(_db_head([v for _, _, v in h]) for h in heads):
        return _db_doc(rows)
    rows = [row or [] for row in rows]
    parts, cells, named, pos, cols = [], [], [], 0, []
    for row in rows:
        roles = [column_role(v) for _, _, v in row]
        if len(row) >= 3 and sum(r is not None for r in roles) >= max(2, len(row) * 0.4) and not any(ch.isdigit() for _, _, v in row for ch in v):
            cols = [(c, v) for _, c, v in row]
            head = True
        else:
            head = False
            if len(row) < 2:
                cols = cols if len(row) == 0 else []
        for i, (ref, c, v) in enumerate(row):
            if i:
                parts.append("\t")
                pos += 1
            cells.append((pos, pos + len(v), ref, v))
            if cols and not head:
                name = next((n for x, n in reversed(cols) if x <= c), "")
                if name:
                    named.append((pos, pos + len(v), name))
            parts.append(v)
            pos += len(v)
        if row:
            parts.append("\n")
            pos += 1
    return Doc("".join(parts), cells=named), cells


def _db_head(names: list[str]) -> bool:
    """İlk satır veritabanı sütun adları mı: ad_soyad, firstName, email"""
    if not names or not all(re.fullmatch(r"[^\W\d]\w*", n) for n in names):
        return False
    from .labels import db_role

    shaped = all(n == n.lower() for n in names) or any("_" in n or re.search(r"[a-zçğıöşü][A-ZÇĞİÖŞÜ]", n) for n in names)
    return shaped and any(db_role("", n) for n in names)


def _db_doc(rows) -> tuple[Doc, list]:
    """Her sayfanın ilk satırı başlıktır; hücre adını kendi sütunundan alır, boş hücre sütunu kaydırmaz."""
    parts, cells, named, pos, cols, heads = [], [], [], 0, None, []
    for row in rows:
        if row is None:
            cols = None
            continue
        head = cols is None and bool(row)
        if head:
            cols = {c: v for _, c, v in row}
            heads.append([v for _, _, v in row])
        for i, (ref, c, v) in enumerate(row):
            if i:
                parts.append("\t")
                pos += 1
            cells.append((pos, pos + len(v), ref, v))
            if not head:
                named.append((pos, pos + len(v), cols.get(c, f"{c + 1}. sütun")))
            parts.append(v)
            pos += len(v)
        if row:
            parts.append("\n")
            pos += 1
    sign = hashlib.sha256(repr(heads).encode()).hexdigest()[:16]
    return Doc("".join(parts), cells=named, database=True, sign=sign), cells


class Plain:
    def __init__(self, path: Path, password: str = ""):
        self.doc = Doc(decode(path.read_bytes()).replace("\r\n", "\n"))

    def save(self, out: Path, spans: list[Span], labels: bool) -> None:
        text, new, p = self.doc.text, [], 0
        for s in sorted(spans, key=lambda s: s.start):
            new += [text[p:s.start], f"[{s.label}]" if labels else "█" * 6]
            p = s.end
        out.write_text("".join(new) + text[p:], encoding="utf-8")


def decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "cp1254"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")
