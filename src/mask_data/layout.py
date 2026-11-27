"""Sayfa geometrisi: görsel satır inşası, sütun bölme (XY-Cut) ve uzamsal etiket-değer eşleştirme."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

Rect = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class TextBox:
    start: int
    end: int
    page: int
    rect: Rect
    row: int
    conf: float = -1.0
    source: str = "native"  # "native" | "ocr"


def group_by_row(boxes: list[TextBox]) -> dict[tuple[int, int], list[TextBox]]:
    rows: dict[tuple[int, int], list[TextBox]] = defaultdict(list)
    for box in boxes:
        rows[box.page, box.row].append(box)
    return rows


def group_rectangles(finding, boxes: list[TextBox], mode: str = "auto") -> list[tuple[int, Rect]]:
    """Bulgunun kapsadığı karakter/kelime kutularını satır bazında dikdörtgenlere toplar.

    - `mode="auto"`: OCR kutuları için dışa doğru genişletme (`pad`), dijital PDF
      metin kutuları için komşu satırı korumak üzere hafif daraltma (`inset`) uygular.
    - `mode="pad"`: Raster/taranmış harf uzantılarını tam örtmek için her yönden genişletir.
    - `mode="inset"`: Dijital metin kutularını dikeyde hafif daraltır.
    """
    grouped: dict[tuple[int, int], list[TextBox]] = defaultdict(list)
    for box in boxes:
        if finding.start < box.end and box.start < finding.end:
            grouped[box.page, box.row].append(box)
    result = []
    for (page, _row), row_boxes in grouped.items():
        rects = [box.rect for box in row_boxes]
        use_pad = mode == "pad" or (
            mode == "auto" and any(box.source == "ocr" or box.conf >= 0 for box in row_boxes)
        )
        if use_pad:
            # Taranmış/OCR metinlerde g, y, ğ, ş, İ kuyruk ve noktalarını tam ört.
            pad_x = max(1.0, min(4.0, min(rect[3] - rect[1] for rect in rects) * 0.12))
            x0 = min(rect[0] for rect in rects) - pad_x
            x1 = max(rect[2] for rect in rects) + pad_x
            y0 = min(rect[1] - (rect[3] - rect[1]) * 0.25 for rect in rects)
            y1 = max(rect[3] + (rect[3] - rect[1]) * 0.25 for rect in rects)
        else:
            x0 = min(rect[0] for rect in rects)
            x1 = max(rect[2] for rect in rects)
            y0 = min(rect[1] + (rect[3] - rect[1]) * 0.15 for rect in rects)
            y1 = max(rect[3] - (rect[3] - rect[1]) * 0.15 for rect in rects)
        result.append((page, (x0, y0, x1, y1)))
    return result


def reconstruct_visual_rows(
    raw_items: list[tuple[str, Rect, float, str]],
    page_number: int = 0,
    row_offset: int = 0,
    text_offset: int = 0,
) -> tuple[str, list[TextBox]]:
    """Ham `(kelime, rect, conf, source)` listesini Y-örtüşmesiyle görsel satırlara dizer.

    OCR motorlarının (Tesseract/RapidOCR) `block_num` varsayımına bağlı kalmadan
    aynı yatay hizadaki etiket ve değeri (ör. `Adı Soyadı:` ve `AYŞE YILMAZ`) tek satırda
    birleştirir; sütunlar arası geniş boşluklarda `\\t` koyar.
    """
    filtered = [(word, rect, conf, src) for word, rect, conf, src in raw_items if word.strip()]
    if not filtered:
        return "", []

    # Y-merkezine göre sırala
    ordered = sorted(filtered, key=lambda item: ((item[1][1] + item[1][3]) / 2.0, item[1][0]))

    visual_rows: list[list[tuple[str, Rect, float, str]]] = []
    row_bounds: list[list[float]] = []  # [y0, y1]
    for item in ordered:
        _, rect, _, _ = item
        y0, y1 = rect[1], rect[3]
        h = max(1.0, y1 - y0)
        yc = (y0 + y1) / 2.0

        placed = False
        # Son 3 satırla dikey örtüşme kontrolü (hafif eğik veya farklı puntolu değerler için)
        for idx in range(len(visual_rows) - 1, max(-1, len(visual_rows) - 4), -1):
            ry0, ry1 = row_bounds[idx]
            rh = max(1.0, ry1 - ry0)
            overlap = min(y1, ry1) - max(y0, ry0)
            overlap_ratio = overlap / max(1.0, min(h, rh))
            center_dist = abs(yc - (ry0 + ry1) / 2.0)
            if overlap_ratio >= 0.42 or center_dist <= max(2.5, min(h, rh) * 0.42):
                visual_rows[idx].append(item)
                row_bounds[idx][0] = min(ry0, y0)
                row_bounds[idx][1] = max(ry1, y1)
                placed = True
                break
        if not placed:
            visual_rows.append([item])
            row_bounds.append([y0, y1])

    # Satırları üstten alta kesin sıraya diz
    paired = sorted(zip(row_bounds, visual_rows), key=lambda pair: (pair[0][0] + pair[0][1]) / 2.0)

    parts: list[str] = []
    boxes: list[TextBox] = []
    offset = text_offset
    for local_row, (_bounds, row_items) in enumerate(paired):
        row_items.sort(key=lambda item: item[1][0])
        if local_row > 0:
            parts.append("\n")
            offset += 1
        prev_rect: Rect | None = None
        for word, rect, conf, src in row_items:
            if prev_rect is not None:
                height = max(1.0, min(rect[3] - rect[1], prev_rect[3] - prev_rect[1]))
                gap = rect[0] - prev_rect[2]
                sep = "\t" if gap > height * 1.8 else " "
                parts.append(sep)
                offset += len(sep)
            parts.append(word)
            boxes.append(TextBox(offset, offset + len(word), page_number, rect, row_offset + local_row, conf, src))
            offset += len(word)
            prev_rect = rect
    return "".join(parts), boxes


def spatial_kv_findings(text: str, boxes: list[TextBox]):
    """Koordinat tabanlı geometrik etiket -> değer eşleştiricisi (Spatial KV Pairing).

    İki sütunlu hastane üstbilgilerinde veya kutucuklu formlarda etiket ile değer
    düz metinde birbirinden kopsa bile (ör. sağ sütun araya girdiğinde veya çok satırlı
    adreslerde) geometrik komşulukla doğru değer kutularını bulur.
    """
    from .core import Finding, label_kind, labelled_value

    if not boxes:
        return []

    by_page: dict[int, list[TextBox]] = defaultdict(list)
    for box in boxes:
        by_page[box.page].append(box)

    findings: list[Finding] = []
    for page_num, page_boxes in by_page.items():
        # Satır bazında hücrelere ayır (geniş X boşlukları hücre sınırıdır)
        rows = defaultdict(list)
        for box in page_boxes:
            rows[box.row].append(box)

        page_cells: list[tuple[int, float, float, float, float, int, int, str]] = []
        # (row, x0, y0, x1, y1, start, end, chunk)
        for row_id, rboxes in sorted(rows.items()):
            ordered = sorted(rboxes, key=lambda b: b.rect[0])
            avg_h = max(4.0, sum(b.rect[3] - b.rect[1] for b in ordered) / len(ordered))
            cell_gap = max(8.0, avg_h * 1.35)
            groups: list[list[TextBox]] = []
            for box in ordered:
                if groups and box.rect[0] - groups[-1][-1].rect[2] < cell_gap:
                    groups[-1].append(box)
                else:
                    groups.append([box])
            for grp in groups:
                x0 = min(b.rect[0] for b in grp)
                y0 = min(b.rect[1] for b in grp)
                x1 = max(b.rect[2] for b in grp)
                y1 = max(b.rect[3] for b in grp)
                s = grp[0].start
                e = grp[-1].end
                chunk = text[s:e]
                page_cells.append((row_id, x0, y0, x1, y1, s, e, chunk))

        # Her hücre bir saf etiketse sağdaki ve/veya hemen altındaki değer hücresini eşle
        for idx, (row_id, x0, y0, x1, y1, _s, _e, chunk) in enumerate(page_cells):
            kind = label_kind(chunk)
            if kind is None:
                continue
            h = max(4.0, y1 - y0)
            yc = (y0 + y1) / 2.0

            # 1) Sağ komşu (aynı yatay bantta en yakın sağ hücre)
            right_candidates = [
                cell
                for j, cell in enumerate(page_cells)
                if j != idx
                and cell[1] >= x1 - 2.0
                and cell[1] - x1 <= max(200.0, h * 18.0)
                and abs(((cell[2] + cell[4]) / 2.0) - yc) <= h * 0.9
            ]
            right_candidates.sort(key=lambda c: c[1])
            matched_right = False
            if right_candidates:
                rc = right_candidates[0]
                rc_text = rc[7]
                is_dept_list = kind == "ADDRESS" and rc_text.count(".") >= 3 and not any(
                    kw in rc_text.casefold() for kw in ("mah", "cad", "sok", "bulv", "blv", "no:", "daire")
                )
                if not is_dept_list and label_kind(rc_text) is None:
                    found = labelled_value(kind, text, rc[5], rc[6])
                    if found:
                        findings.append(
                            Finding(
                                found.start,
                                found.end,
                                found.kind,
                                found.value,
                                confidence=min(0.95, max(0.86, found.confidence)),
                                source="spatial_kv",
                                rule_id=f"spatial_right_{kind.lower()}",
                            )
                        )
                        matched_right = True
                        # Çok satırlı ADRES / KURUM devam satırlarını sol sütun koridoru içinde yakala
                        if kind in {"ADDRESS", "ORGANIZATION"}:
                            cur_y1 = rc[4]
                            col_left = rc[1] - h * 1.5
                            col_right = rc[3] + h * 4.0
                            for _step in range(2):
                                cont = [
                                    cell
                                    for cell in page_cells
                                    if cell[2] > cur_y1 - 2.0
                                    and cell[2] - cur_y1 <= h * 1.4
                                    and cell[1] >= col_left
                                    and cell[1] <= col_right
                                    and label_kind(cell[7]) is None
                                ]
                                cont.sort(key=lambda c: (c[2], c[1]))
                                if not cont:
                                    break
                                nxt = cont[0]
                                # Yeni bir "BAŞLIK :" klinik alanı veya BOUNDARY başlığı adresin devamı değildir
                                nxt_text = nxt[7].strip()
                                if ":" in nxt_text:
                                    head = nxt_text.split(":", 1)[0].strip().casefold()
                                    if head not in {"no", "kat", "daire", "d", "blok", "apt"}:
                                        break
                                nxt_found = labelled_value(kind, text, nxt[5], nxt[6])
                                if not nxt_found:
                                    break
                                findings.append(
                                    Finding(
                                        nxt_found.start,
                                        nxt_found.end,
                                        nxt_found.kind,
                                        nxt_found.value,
                                        confidence=0.84,
                                        source="spatial_kv",
                                        rule_id=f"spatial_cont_{kind.lower()}",
                                    )
                                )
                                cur_y1 = nxt[4]

            # 2) Sağda değer yoksa hemen alttaki hizalı hücre (form kutusu düzeni)
            if not matched_right:
                below_candidates = [
                    cell
                    for j, cell in enumerate(page_cells)
                    if j != idx
                    and cell[2] >= y1 - 2.0
                    and cell[2] - y1 <= h * 2.4
                    and cell[1] >= x0 - h * 1.5
                    and cell[1] <= x1 + h * 1.5
                ]
                below_candidates.sort(key=lambda c: (c[2], abs(c[1] - x0)))
                if below_candidates:
                    bc = below_candidates[0]
                    bc_text = bc[7]
                    # Boş Adres kutusu altındaki "Bilgisayar Müh. Elektrik Müh. Makine Müh." listesini adres sanma
                    if kind == "ADDRESS" and bc_text.count(".") >= 3 and not any(
                        kw in bc_text.casefold() for kw in ("mah", "cad", "sok", "bulv", "blv", "no:", "daire")
                    ):
                        continue
                    if label_kind(bc_text) is None:
                        found = labelled_value(kind, text, bc[5], bc[6])
                        if found:
                            findings.append(
                                Finding(
                                    found.start,
                                    found.end,
                                    found.kind,
                                    found.value,
                                    confidence=0.88,
                                    source="spatial_kv",
                                    rule_id=f"spatial_below_{kind.lower()}",
                                )
                            )
    return findings
