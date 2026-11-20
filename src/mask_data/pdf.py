from __future__ import annotations

from pathlib import Path
import re

import pymupdf
import zxingcpp

from .core import (
    FIELD_LABEL,
    Finding,
    MaskingError,
    detect,
    distinctive_value,
    label_kind,
    labelled_value,
    normalize,
    repeat_findings,
    report,
)
from .layout import TextBox, group_by_row, group_rectangles
from . import ocr

__all__ = ["MaskingError", "mask_pdf"]


def _has_large_image(page: pymupdf.Page, min_ratio: float = 0.10) -> bool:
    page_area = page.rect.get_area()
    if page_area <= 0:
        return False
    for info in page.get_image_info(xrefs=False):
        bbox = info.get("bbox")
        if not bbox:
            continue
        rect = pymupdf.Rect(bbox) & page.rect
        if rect.get_area() / page_area >= min_ratio:
            return True
    return False


def _overlaps_native(rect: tuple[float, float, float, float], native_rects: list[tuple[float, float, float, float]]) -> bool:
    x0, y0, x1, y1 = rect
    area = max(1e-6, (x1 - x0) * (y1 - y0))
    for nx0, ny0, nx1, ny1 in native_rects:
        ix0, iy0 = max(x0, nx0), max(y0, ny0)
        ix1, iy1 = min(x1, nx1), min(y1, ny1)
        if ix1 > ix0 and iy1 > iy0 and ((ix1 - ix0) * (iy1 - iy0)) / area > 0.5:
            return True
    return False


def _extract(doc: pymupdf.Document) -> tuple[str, list[TextBox]]:
    parts: list[str] = []
    offset = 0
    boxes: list[TextBox] = []
    for page_number, page in enumerate(doc):
        raw = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        chars = [char for block in raw["blocks"] if block["type"] == 0 for line in block["lines"] for span in line["spans"] for char in span["chars"]]
        if not chars and page.get_images(full=True):
            if not ocr.available():
                raise MaskingError(
                    f"{page_number + 1}. sayfa görüntü tabanlı; OCR için [ocr] ekini kurun."
                )
            page_text, page_boxes = ocr.page_boxes(page)
            for box in page_boxes:
                boxes.append(TextBox(box.start + offset, box.end + offset, page_number, box.rect, box.row, box.conf))
            parts.append(page_text)
            offset += len(page_text)
            parts.append("\n")
            offset += 1
            continue

        page_native_rects: list[tuple[float, float, float, float]] = []
        # PDF stream/block order need not be reading order. Rebuild visual rows.
        rows: list[list[dict]] = []
        for char in sorted(chars, key=lambda item: (item["origin"][1], item["bbox"][0])):
            if not rows or abs(char["origin"][1] - rows[-1][0]["origin"][1]) > 2:
                rows.append([])
            rows[-1].append(char)
        for row_number, row in enumerate(rows):
            previous = None
            for char in sorted(row, key=lambda item: item["bbox"][0]):
                bbox = char["bbox"]
                rect = (bbox[0], bbox[1], bbox[2], bbox[3])
                value = char["c"]
                if previous is not None and not value.isspace() and not parts[-1].isspace():
                    height = bbox[3] - bbox[1]
                    gap = bbox[0] - previous[2]
                    separator = "\t" if gap > height * 1.5 else " " if gap > max(0.8, height * 0.12) else ""
                    parts.append(separator)
                    offset += len(separator)
                parts.append(value)
                boxes.append(TextBox(offset, offset + len(value), page_number, rect, row_number))
                page_native_rects.append(rect)
                offset += len(value)
                previous = bbox
            parts.append("\n")
            offset += 1
        if chars and page.get_images(full=True) and ocr.available() and _has_large_image(page):
            ocr_text, ocr_page_boxes = ocr.page_boxes(page)
            row_base = len(rows)
            prev_row = None
            for box in ocr_page_boxes:
                if _overlaps_native(box.rect, page_native_rects):
                    continue
                word = ocr_text[box.start:box.end]
                if not word:
                    continue
                if prev_row is not None:
                    sep = "\n" if box.row != prev_row else " "
                    parts.append(sep)
                    offset += len(sep)
                parts.append(word)
                boxes.append(TextBox(offset, offset + len(word), page_number, box.rect, row_base + box.row, box.conf))
                offset += len(word)
                prev_row = box.row
            if prev_row is not None:
                parts.append("\n")
                offset += 1
        parts.append("\n")
        offset += 1
    return "".join(parts), boxes


def _table_findings(text: str, boxes: list[TextBox]) -> list[Finding]:
    """Handle a header row followed by values in matching columns."""
    rows = group_by_row(boxes)
    findings = []
    for (page, row), current in rows.items():
        start, end = current[0].start, current[-1].end
        content = text[start:end]
        labels = list(FIELD_LABEL.finditer(normalize(content)))
        below = rows.get((page, row + 1), [])
        if len(labels) < 2 or not below:
            continue
        if FIELD_LABEL.sub("", normalize(content)).strip(" \t:：/|-,"):
            continue
        height = current[0].rect[3] - current[0].rect[1]
        if below[0].rect[1] - current[0].rect[1] > height * 3:
            continue
        for index, label in enumerate(labels):
            if label.lastgroup == "KEEP":
                continue
            left = next(box.rect[0] for box in current if box.end > start + label.start()) - 3
            right = next((box.rect[0] - 3 for box in current if index + 1 < len(labels) and box.end > start + labels[index + 1].start()), float("inf"))
            values = [box for box in below if left <= (box.rect[0] + box.rect[2]) / 2 < right]
            if values:
                found = labelled_value(label.lastgroup, text, values[0].start, values[-1].end)
                if found:
                    findings.append(found)
    return findings


COLUMN_KINDS = frozenset(
    {
        "PROVIDER", "PERSON", "PATIENT_ID", "IDENTIFIER", "TCKN", "SSN", "PHONE",
        "EMAIL", "BIRTH_DATE", "BIRTH_PLACE", "DEMOGRAPHIC", "SEX", "AGE",
        "ADDRESS", "ORGANIZATION", "NATIONALITY", "MARITAL_STATUS",
    }
)
CELL_GAP = 8.0
COLUMN_ROW_GAP = 160.0
# An administration record such as "12/08/2026 09:44:20Ali Samed" carries the
# staff name right after the timestamp; keep only the name.
NAME_AFTER_TIME = re.compile(
    # The name is glued to the timestamp ("09:44:20Ali Samed"); a space-separated
    # word after a clock time is ordinary report text, not a name.
    r"(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?"
    r"([A-ZÇĞİÖŞÜ][\wçğıöşü'’.-]*(?:[ ][A-ZÇĞİÖŞÜ][\wçğıöşü'’.-]*){0,3})",
    re.UNICODE,
)


def _merge_cells(text: str, boxes: list[TextBox]) -> list[tuple[str, float, float, int, int]]:
    """Merge a visual row's character boxes into (text, x0, x1, start, end) cells."""
    merged: list[list[float]] = []
    for box in sorted(boxes, key=lambda item: item.rect[0]):
        if merged and box.rect[0] - merged[-1][1] < CELL_GAP:
            merged[-1][1] = box.rect[2]
            merged[-1][3] = box.end
        else:
            merged.append([box.rect[0], box.rect[2], box.start, box.end])
    return [
        (text[int(x0_start):int(x1_end)], x0, x1, int(x0_start), int(x1_end))
        for x0, x1, x0_start, x1_end in merged
    ]


def _column_findings(text: str, boxes: list[TextBox]) -> list[Finding]:
    """Redact whole table columns whose header names an identifying field.

    Labels are matched per cell, so a column of drug names under "İlaç Adı" is
    not mistaken for people. Every row below the header is scanned, so a wrapped
    cell (a doctor name broken across several visual lines) is fully covered, and
    a staff name appended to an administration timestamp is picked up too.
    """
    grouped: dict[int, list[list[TextBox]]] = {}
    for (page, _row), cells in group_by_row(boxes).items():
        grouped.setdefault(page, []).append(cells)
    findings: list[Finding] = []
    for page_rows in grouped.values():
        page_rows.sort(key=lambda cells: min(box.rect[1] for box in cells))
        for index, cells in enumerate(page_rows):
            header = _merge_cells(text, cells)
            # A real table header is a grid of short column titles. A "Label: value"
            # row (colon present) or a two-cell row is a form field, not a header.
            if len(header) < 3 or any(
                ":" in chunk or len(chunk) > 24 or any(char.isdigit() for char in chunk)
                for chunk, *_rest in header
            ):
                continue
            columns: list[tuple[str, float, float]] = [
                (
                    kind,
                    header[position][1],
                    header[position + 1][1] if position + 1 < len(header) else float("inf"),
                )
                for position, (chunk, *_rest) in enumerate(header)
                if (kind := label_kind(chunk)) in COLUMN_KINDS
            ]
            if not columns:
                continue

            previous_top = min(box.rect[1] for box in cells)
            region: list[list[tuple[str, float, float, int, int]]] = []
            for below in page_rows[index + 1:]:
                top = min(box.rect[1] for box in below)
                if top - previous_top > COLUMN_ROW_GAP:
                    break
                previous_top = top
                region.append(_merge_cells(text, below))

            for row_cells in region:
                for chunk, x0, x1, start, end in row_cells:
                    match = NAME_AFTER_TIME.search(chunk)
                    if match is None:
                        continue
                    name_start, name_end = start + match.start(1), start + match.end(1)
                    findings.append(Finding(name_start, name_end, "PERSON", text[name_start:name_end]))
                    columns.append(("PERSON", x0, x1))

            for kind, left, right in columns:
                column_cells = [
                    cell
                    for row_cells in region
                    for cell in row_cells
                    if left <= (cell[1] + cell[2]) / 2 < right
                ]
                # A "Label: value" grid repeats field labels down the left column;
                # never treat those labels as the values of a name column.
                if any(label_kind(chunk) is not None for chunk, *_rest in column_cells):
                    continue
                for _chunk, _x0, _x1, start, end in column_cells:
                    found = labelled_value(kind, text, start, end)
                    if found:
                        findings.append(found)
    return findings


def _time_attached_names(text: str) -> list[Finding]:
    """Staff names written directly after a timestamp, e.g. "09:44:20Ali Samed"."""
    return [
        Finding(match.start(1), match.end(1), "PERSON", text[match.start(1):match.end(1)])
        for match in NAME_AFTER_TIME.finditer(text)
    ]


def _inner(rectangle: pymupdf.Rect, inset: float = 1.0) -> pymupdf.Rect:
    """Shrink a redacted region so a glyph merely touching its edge is not counted.

    A neighbouring timestamp digit can end exactly on the region's left edge; the
    text under it is untouched and must not look like a failed redaction.
    """
    inset = min(inset, (rectangle.x1 - rectangle.x0) / 4)
    return pymupdf.Rect(rectangle.x0 + inset, rectangle.y0, rectangle.x1 - inset, rectangle.y1)


def _barcode_rectangles(page: pymupdf.Page, valid_only: bool = False) -> list[pymupdf.Rect]:
    # Read only positions: barcode payloads are never logged or followed as URLs.
    scale = min(3, 3500 / max(page.rect.width, page.rect.height))
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False)
    image = memoryview(pixels.samples).cast("B", shape=(pixels.height, pixels.width))
    rectangles = []
    for code in zxingcpp.read_barcodes(image, return_errors=True):
        if valid_only and not code.valid:
            continue
        position = code.position
        if position is None:
            continue
        points = [position.top_left, position.top_right, position.bottom_left, position.bottom_right]
        rectangle = pymupdf.Rect(
            min(point.x for point in points) / scale - 2,
            min(point.y for point in points) / scale - 2,
            max(point.x for point in points) / scale + 2,
            max(point.y for point in points) / scale + 2,
        ) * page.derotation_matrix
        rectangles.append(rectangle)
    return rectangles


def _strip_hidden_content(doc: pymupdf.Document) -> None:
    doc.set_metadata({})
    doc.set_toc([])
    if doc.xref_xml_metadata():
        doc.del_xml_metadata()
    for name in list(doc.embfile_names()):
        doc.embfile_del(name)
    for page in doc:
        for annotation in list(page.annots() or []):
            page.delete_annot(annotation)
        for widget in list(page.widgets() or []):
            page.delete_widget(widget)
        for link in page.get_links():
            page.delete_link(link)


def mask_pdf(source: Path, output: Path) -> dict[str, object]:
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    with pymupdf.open(source) as document:
        if document.needs_pass:
            raise MaskingError("Parola korumalı PDF dosyaları henüz desteklenmiyor.")
        text, boxes = _extract(document)
        findings = repeat_findings(
            text,
            detect(text)
            + _table_findings(text, boxes)
            + _column_findings(text, boxes)
            + _time_attached_names(text),
        )
        redacted_regions = []
        for finding in findings:
            rectangles = group_rectangles(finding, boxes)
            if not rectangles:
                raise MaskingError(
                    f"Bulunan {finding.kind} alanının sayfadaki konumu doğrulanamadı "
                    "(metin koordinatları eşleşmedi)."
                )
            for page_number, rectangle in rectangles:
                box = pymupdf.Rect(*rectangle)
                document[page_number].add_redact_annot(box, fill=(0, 0, 0))
                redacted_regions.append((page_number, box))
        barcode_count = 0
        for page in document:
            for rectangle in _barcode_rectangles(page):
                page.add_redact_annot(rectangle, fill=(0, 0, 0))
                barcode_count += 1
            page.apply_redactions()
        _strip_hidden_content(document)
        document.save(output, garbage=4, clean=True, deflate=True)

    with pymupdf.open(output) as document:
        output_text, _ = _extract(document)
        remaining_codes = any(_barcode_rectangles(page, valid_only=True) for page in document)
        remaining_regions = any(
            document[number].get_textbox(_inner(rectangle)).strip()
            for number, rectangle in redacted_regions
        )
    # Age/sex, and short/low-entropy identifiers, legitimately recur in reference
    # ranges and free text; only re-scan values distinctive enough that a leftover
    # copy is a real miss. The specific redacted regions are checked separately.
    remaining_values = any(
        re.search(
            r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(item.value).split()) + r"(?!\w)",
            normalize(output_text),
            re.IGNORECASE,
        )
        for item in findings
        if distinctive_value(item)
    )
    if remaining_values or remaining_codes or remaining_regions:
        output.unlink(missing_ok=True)
        failed = ", ".join(
            name
            for name, hit in (
                ("maskelenmemiş değer", remaining_values),
                ("kalan barkod", remaining_codes),
                ("temizlenmemiş bölge", remaining_regions),
            )
            if hit
        )
        raise MaskingError(f"Çıktı doğrulaması başarısız ({failed}); güvenli olmayan çıktı silindi.")
    result = report("pdf", source, output, findings)
    if barcode_count:
        result["counts"]["BARCODE"] = barcode_count
        result["redacted"] += barcode_count
    confidence = [box.conf for box in boxes if box.conf >= 0]
    if confidence:
        result["ocr_confidence"] = round(sum(confidence) / len(confidence), 3)
        result["ocr_low_conf"] = sum(1 for value in confidence if value < 0.6)
    return result
