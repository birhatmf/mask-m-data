"""Konumlu parçaları görsel satırlara dizer, bulguyu dikdörtgene çevirir."""
from __future__ import annotations

import re
from collections import defaultdict

from .model import Box, Doc, Rect, Span


def _visual_rows(items) -> list[list]:
    rows: list[dict] = []
    for it in sorted(items, key=lambda i: (i[1][1] + i[1][3]) / 2):
        _, (_, y0, _, y1), *_ = it
        h, mid = max(1.0, y1 - y0), (y0 + y1) / 2
        for row in reversed(rows[-3:]):
            if abs(mid - row["mid"]) <= 0.42 * min(h, row["h"]):
                row["items"].append(it)
                row["mid"] += (mid - row["mid"]) / len(row["items"])
                break
        else:
            rows.append({"mid": mid, "h": h, "items": [it]})
    return [sorted(r["items"], key=lambda i: i[1][0]) for r in sorted(rows, key=lambda r: r["mid"])]


def _join(items) -> list[tuple[str, object]]:
    """Satırdaki parçaları aralarındaki boşluğa göre ayırıcılarla dizer."""
    out, prev = [], None
    for it in items:
        text, view = it[0], it[1]
        if prev is not None:
            gap, h = view[0] - prev, max(1.0, view[3] - view[1])
            sep = "\t" if gap > h * 1.5 else " " if gap > h * (0.12 if len(text) == 1 else -1) else ""
            if sep and not text.isspace() and not (out and out[-1][0].isspace() and sep == " "):
                out.append((sep, None))
        out.append((text, it))
        prev = view[2]
    return out


def _tokens(items) -> list[list]:
    """Boşlukla ayrılmış kelimeler (dijital PDF tek tek harf verir)."""
    out: list[list] = []
    for it in items:
        if it[0].isspace():
            out.append([])
        elif out and out[-1] and it[1][0] - out[-1][-1][1][2] < 0.12 * (it[1][3] - it[1][1]):
            out[-1].append(it)
        else:
            out.append([it])
    return [t for t in out if t]


def _header(items) -> list[tuple[float, str]] | None:
    """Satır bir tablo başlığıysa sütunların (sol kenar, ad) listesi."""
    from .labels import column_role

    cells: list[list] = [[]]
    for text, it in _join(items):
        if text == "\t":
            cells.append([])
        elif it is not None or cells[-1]:
            cells[-1].append((text, it))
    named = []
    for c in cells:
        name = re.sub(r"[^\w\s./-]", "", "".join(t for t, _ in c)).strip()
        first = next((i for t, i in c if i is not None and not t.isspace()), None)
        if first is not None and any(ch.isalpha() for ch in name):
            if ":" in "".join(t for t, _ in c) or any(ch.isdigit() for ch in name) or len(name) > 32:
                return None
            named.append((first[1][0], name))
    known = [n for _, n in named if column_role(n)]
    # "Tipi Dozu Doktor Adı" gibi dar aralıklı başlıklar tek hücre sanılabilir: kelime kelime ayır
    if len(named) >= 2 and len(known) * 2 < len(named) + 1:
        return None
    if len(known) < 2 or len(named) < 3:
        return None
    split = []
    for x, name in named:
        if column_role(name) or " " not in name:
            split.append((x, name))
            continue
        toks = [("".join(i[0] for i in t), t[0][1][0]) for t in _tokens(items) if t[0][1][0] >= x - 0.5]
        toks = toks[:len(name.split())]
        i = 0
        while i < len(toks):
            for j in range(min(len(toks), i + 3), i, -1):
                part = " ".join(t for t, _ in toks[i:j])
                if column_role(part) or j == i + 1:
                    split.append((toks[i][1], part))
                    i = j
                    break
    return split


def assemble(doc: Doc, items: list[tuple[str, Rect, Rect, float, bool]], page: int, tables=()) -> None:
    """items: (metin, okuma yönündeki kutu, çizim kutusu, güven, ocr mu)
    tables: çizgili tablolar; her biri satır satır hücre kutuları"""
    for table in sorted(tables, key=lambda t: min(c[1] for r in t for c in r)):
        top = min(c[1] for r in table for c in r)
        cells = [(c, []) for r in table for c in r]
        above, rest = [], []
        for it in items:
            x, y = (it[1][0] + it[1][2]) / 2, (it[1][1] + it[1][3]) / 2
            home = [q for q in cells if q[0][0] <= x < q[0][2] and q[0][1] <= y < q[0][3]]
            if home:
                min(home, key=lambda q: (q[0][2] - q[0][0]) * (q[0][3] - q[0][1]))[1].append(it)
            else:
                (above if y < top else rest).append(it)
        if above:
            _flow(doc, above, page)
        _ruled(doc, table, {tuple(c): got for c, got in cells}, page)
        items = rest
    if items or not tables:
        _flow(doc, items, page)


def _ruled(doc: Doc, table, inside, page: int) -> None:
    def text(rows) -> str:
        return " ".join("".join(t for t, _ in _join(r)).strip() for r in rows)

    lines = []
    for row in table:
        cells = [_visual_rows(inside[tuple(c)]) for c in row]
        if any(cells):
            lines.append(cells)
    if not lines:
        return
    from .labels import column_role

    names = [text(c).strip() for c in lines[0]]
    known = sum(column_role(n) is not None for n in names if n)
    head = None
    if len(lines) > 1 and len(names) >= 3 and known >= max(2, 0.4 * sum(map(bool, names))) and not any(ch.isdigit() for n in names for ch in n) and not any(":" in n for n in names):
        head = names
    elif doc.ruled and len(doc.ruled) == len(names) and not any(isinstance(column_role(n), tuple) for n in names if n):
        head = doc.ruled
    doc.ruled = head
    count = max([0] + [b.line + 1 for b in doc.boxes[-600:]])
    for r, cells in enumerate(lines):
        for n, rows in enumerate(cells):
            big = not head and (len(rows) > 6 or sum(bool(re.search(r"[^\W\d_][ \t]*:", "".join(t for t, _ in _join(q)))) for q in rows) > 1)
            start = len(doc.text)
            for q in rows:
                for t, it in _join(q):
                    if it is not None and not t.isspace():
                        doc.boxes.append(Box(len(doc.text), len(doc.text) + len(t), page, count, it[2], it[3], it[4], it[1][0], it[1][2], count))
                    doc.text += t
                count += 1
                doc.text += "\n" if big else " "
            if rows and not big:
                doc.text = doc.text[:-1]
            if head:
                if rows and r:
                    doc.cells.append((start, len(doc.text), head[n] if n < len(head) else ""))
                doc.text += "\n" if r else "\t"
            elif not big and n + 1 < len(cells):
                doc.text += "\t"
        doc.text += "\n"
    doc.text += "\n"


def _flow(doc: Doc, items, page: int) -> None:
    rows = _visual_rows(items)
    row_id = [doc.boxes[-1].row + 1 if doc.boxes else 0]
    line_of = {id(it): n for n, row in enumerate(rows) for it in row}
    base = doc.boxes[-1].line + 1 if doc.boxes else 0
    base = max([base] + [b.line + 1 for b in doc.boxes[-400:]])

    def emit(pieces) -> tuple[int, int]:
        start = pos = len(doc.text)
        parts = []
        for text, it in pieces:
            if it is not None and not text.isspace():
                doc.boxes.append(Box(pos, pos + len(text), page, row_id[0], it[2], it[3], it[4], it[1][0], it[1][2], base + line_of[id(it)]))
            parts.append(text)
            pos += len(text)
        doc.text += "".join(parts) + "\n"
        row_id[0] += 1
        return start, pos

    heads = [_header(r) for r in rows]
    carried = doc.header if doc.header and not any(heads) else None
    cols, table, loose = carried, [], 0

    def flush() -> None:
        if table:
            _table(doc, cols, table, emit)
            table.clear()

    for row, head in zip(rows, heads):
        if head:
            flush()
            cols, loose = head, 0
            emit(_join(row))
            continue
        if cols:
            if _crosses(row, cols):
                loose += 1
                flush()
                emit(_join(row))
                if loose >= 2:
                    cols = None
                continue
            loose = 0
            table.append(row)
            continue
        emit(_join(row))
    flush()
    doc.header = cols
    doc.text += "\n"


def _crosses(row, cols) -> bool:
    """Normal kelime aralığıyla akan bir yazı sütun sınırını aşıyorsa satır tabloya ait değildir."""
    toks = _tokens(row)
    start = end = None
    for t in toks:
        x0, x1, h = t[0][1][0], t[-1][1][2], t[0][1][3] - t[0][1][1]
        if end is None or x0 - end > 0.45 * h:
            start = x0
        end = x1
        nxt = next((x for x, _ in cols if x > start + 1.2 * h), None)
        if nxt is not None and x1 > nxt + 1.5 * h:
            return True
    return False


def _table(doc: Doc, cols, rows, emit) -> None:
    grid: list[list[list]] = []          # satır x sütun -> kelimeler
    apart: list[dict[int, list]] = []
    # Başlıksız sütun: hücre başlangıçları birbirinden uzak iki kümeye ayrılıyorsa sağdaki ayrı öğedir
    starts: dict[int, list[float]] = defaultdict(list)
    tall = sorted(i[1][3] - i[1][1] for row in rows for i in row)[sum(map(len, rows)) // 2]

    def column(x: float, h: float) -> int:
        return max((i for i, (cx, _) in enumerate(cols) if cx - 1.1 * h <= x), default=0)

    for row in rows:
        ends: dict[int, float] = {}
        for t in _tokens(row):
            n = column(t[0][1][0], t[0][1][3] - t[0][1][1])
            if n not in ends or t[0][1][0] - ends[n] > 1.5 * tall:
                starts[n].append(t[0][1][0])
            ends[n] = t[-1][1][2]
    border: dict[int, float] = {}
    for n, xs in starts.items():
        xs.sort()
        for i in range(2, len(xs) - 1):
            if xs[i] - xs[i - 1] > 4 * tall:
                border[n] = xs[i] - tall
                break
    for row in rows:
        extra, split = defaultdict(list), set()
        line: list[list] = [[] for _ in cols]
        last: dict[int, float] = {}
        for t in _tokens(row):
            x, h = t[0][1][0], t[0][1][3] - t[0][1][1]
            n = column(x, h)
            # Sütunun sağında, başlığı olmayan ayrı bir öğe ("Detay Görüntüle") hücreye karışmasın
            if n in last and x - last[n] > 1.5 * h or n in split or x >= border.get(n, 1e9):
                split.add(n)
                extra[n].append(t)
                continue
            last[n] = t[-1][1][2]
            line[n].append(t)
        grid.append(line)
        apart.append(extra)
    full = sum(sum(bool(c) for c in line) >= 0.6 * len(cols) for line in grid) / len(grid)
    blocks = []
    for n, (_, name) in enumerate(cols):
        prev = None
        for r, line in enumerate(grid):
            if not line[n]:
                continue
            y0 = min(i[1][1] for t in line[n] for i in t)
            y1 = max(i[1][3] for t in line[n] for i in t)
            if prev and full < 0.7 and y0 - prev["y1"] < 0.7 * (y1 - y0):
                prev["words"] += line[n]
                prev["y1"] = y1
            else:
                prev = {"y": y0, "y1": y1, "n": n, "name": name, "words": list(line[n])}
                blocks.append(prev)
    for extra in apart:
        for n, words in extra.items():
            blocks.append({"y": min(i[1][1] for t in words for i in t), "n": n + 0.5, "name": "", "words": words})
    for b in sorted(blocks, key=lambda b: (b["y"], b["n"])):
        pieces = []
        for i, t in enumerate(b["words"]):
            if i:
                pieces.append((" ", None))
            pieces += [(it[0], it) for it in t]
        doc.cells.append((*emit(pieces), b["name"]))


def rects(doc: Doc, span: Span) -> list[tuple[int, Rect, bool]]:
    groups: dict[tuple[int, int], list[Box]] = defaultdict(list)
    for b in doc.boxes:
        if b.start < span.end and span.start < b.end:
            groups[b.page, b.line].append(b)
    out = []
    for (page, _), boxes in groups.items():
        cut = []
        for b in boxes:
            x0, y0, x1, y1 = b.rect
            n = b.end - b.start
            if n > 1 and (span.start > b.start or span.end < b.end) and x1 - x0 > y1 - y0:   # kelimenin bir kısmı
                w = (x1 - x0) / n
                x0, x1 = x0 + w * max(0, span.start - b.start), x1 - w * max(0, b.end - span.end)
            cut.append((x0, y0, x1, y1))
        is_ocr = any(b.ocr for b in boxes)
        h = min(c[3] - c[1] for c in cut)
        px, py = 0.0, -h * 0.08
        if is_ocr:           # okunamayan son harf açıkta kalmasın; dik sayfada satır yönü değişir
            size = min(min(c[2] - c[0], c[3] - c[1]) for c in cut)
            wide = max(c[2] - c[0] for c in cut) >= max(c[3] - c[1] for c in cut)
            px, py = (size * 0.3, size * 0.12) if wide else (size * 0.12, size * 0.3)
        out.append((page, (min(c[0] for c in cut) - px, min(c[1] for c in cut) - py, max(c[2] for c in cut) + px, max(c[3] for c in cut) + py), is_ocr))
    return out


def columns(doc: Doc) -> list[tuple[str, list[tuple[int, int, int]]]]:
    """Yan yana duran bloklar ("Satıcı | Alıcı | Fatura") ana metinde satır satır iç içe geçer ve etiket alt satırdaki
    değerinden kopar. Aynı hizada alt alta duran hücreleri ayrı metin olarak verir: (metin, [(başla, asıl başlangıç, uzunluk)])"""
    cells: list[list] = []                          # başla, bitir, sayfa, sol, üst, alt, satırda yalnız mı
    for b in sorted(doc.boxes, key=lambda b: b.start):
        x0, y0, x1, y1 = b.rect
        if abs(b.x0 - x0) > 1 and not b.ocr or x1 <= x0:      # yan duran yazı
            continue
        gap = doc.text[cells[-1][1]:b.start] if cells else "\n"
        if "\n" not in gap and "\t" not in gap and cells[-1][2] == b.page:
            cells[-1][1], cells[-1][4], cells[-1][5] = b.end, min(cells[-1][4], y0), max(cells[-1][5], y1)
        else:
            alone = "\n" in gap
            if not alone:
                cells[-1][6] = False
            cells.append([b.start, b.end, b.page, x0, y0, y1, alone])
    chains: list[list[list]] = []
    open_: list[list[list]] = []
    for c in sorted(cells, key=lambda c: (c[2], c[4], c[3])):
        h = c[5] - c[4]
        open_ = [q for q in open_ if q[-1][2] == c[2] and c[4] - q[-1][5] < 1.2 * h]
        home = next((q for q in open_ if abs(q[-1][3] - c[3]) < 0.5 * h and c[4] > (q[-1][4] + q[-1][5]) / 2 and h < 1.6 * (q[-1][5] - q[-1][4]) < 2.6 * h), None)
        if home is None:
            home = []
            chains.append(home)
            open_.append(home)
        home.append(c)
    out = []
    for chain in chains:
        if len(chain) < 2 or all(c[6] for c in chain):       # tek sütunlu yer: ana metin zaten doğru
            continue
        text, parts = "", []
        for a, b, *_ in chain:
            parts.append((len(text), a, b - a))
            text += doc.text[a:b] + "\n"
        out.append((text, parts))
    return out
