from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

import pymupdf
import zxingcpp

from .core import FIELD_LABEL, Finding, detect, labelled_value, normalize, repeat_findings, report


class MaskingError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class TextBox:
    start: int
    end: int
    page: int
    rect: pymupdf.Rect
    row: int


def _extract(doc: pymupdf.Document) -> tuple[str, list[TextBox]]:
    parts: list[str] = []
    offset = 0
    boxes: list[TextBox] = []
    for page_number, page in enumerate(doc):
        raw = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        chars = [char for block in raw["blocks"] if block["type"] == 0 for line in block["lines"] for span in line["spans"] for char in span["chars"]]
        if not chars and page.get_images(full=True):
            raise MaskingError(
                f"{page_number + 1}. sayfa görüntü tabanlı; OCR maskeleme henüz desteklenmiyor."
            )

        # PDF stream/block order need not be reading order. Rebuild visual rows.
        rows: list[list[dict]] = []
        for char in sorted(chars, key=lambda item: (item["origin"][1], item["bbox"][0])):
            if not rows or abs(char["origin"][1] - rows[-1][0]["origin"][1]) > 2:
                rows.append([])
            rows[-1].append(char)
        for row_number, row in enumerate(rows):
            previous = None
            for char in sorted(row, key=lambda item: item["bbox"][0]):
                rect = pymupdf.Rect(char["bbox"])
                value = char["c"]
                if previous is not None and not value.isspace() and not parts[-1].isspace():
                    gap = rect.x0 - previous.x1
                    separator = "\t" if gap > rect.height * 1.5 else " " if gap > max(0.8, rect.height * 0.12) else ""
                    parts.append(separator)
                    offset += len(separator)
                parts.append(value)
                boxes.append(TextBox(offset, offset + len(value), page_number, rect, row_number))
                offset += len(value)
                previous = rect
            parts.append("\n")
            offset += 1
        parts.append("\n")
        offset += 1
    return "".join(parts), boxes


def _table_findings(text: str, boxes: list[TextBox]) -> list[Finding]:
    """Handle a header row followed by values in matching columns."""
    rows: dict[tuple[int, int], list[TextBox]] = defaultdict(list)
    for box in boxes:
        rows[box.page, box.row].append(box)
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
        if below[0].rect.y0 - current[0].rect.y0 > current[0].rect.height * 3:
            continue
        for index, label in enumerate(labels):
            if label.lastgroup == "KEEP":
                continue
            left = next(box.rect.x0 for box in current if box.end > start + label.start()) - 3
            right = next((box.rect.x0 - 3 for box in current if index + 1 < len(labels) and box.end > start + labels[index + 1].start()), float("inf"))
            values = [box for box in below if left <= (box.rect.x0 + box.rect.x1) / 2 < right]
            if values:
                found = labelled_value(label.lastgroup, text, values[0].start, values[-1].end)
                if found:
                    findings.append(found)
    return findings


def _rectangles(finding: Finding, boxes: list[TextBox]) -> list[tuple[int, pymupdf.Rect]]:
    grouped: dict[tuple[int, int], list[pymupdf.Rect]] = defaultdict(list)
    for box in boxes:
        if finding.start < box.end and box.start < finding.end:
            grouped[box.page, box.row].append(box.rect)
    return [
        (
            page,
            pymupdf.Rect(
                min(rect.x0 for rect in rects),
                min(rect.y0 + rect.height * 0.15 for rect in rects),
                max(rect.x1 for rect in rects),
                max(rect.y1 - rect.height * 0.15 for rect in rects),
            ),
        )
        for (page, _row), rects in grouped.items()
    ]


def _barcode_rectangles(page: pymupdf.Page) -> list[pymupdf.Rect]:
    # Read only positions: barcode payloads are never logged or followed as URLs.
    scale = min(3, 3500 / max(page.rect.width, page.rect.height))
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False)
    image = memoryview(pixels.samples).cast("B", shape=(pixels.height, pixels.width))
    rectangles = []
    for code in zxingcpp.read_barcodes(image, return_errors=True):
        position = code.position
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
        findings = repeat_findings(text, detect(text) + _table_findings(text, boxes))
        redacted_regions = []
        for finding in findings:
            rectangles = _rectangles(finding, boxes)
            if not rectangles:
                raise MaskingError("Bulunan kişisel verinin sayfadaki konumu doğrulanamadı.")
            for page_number, rectangle in rectangles:
                document[page_number].add_redact_annot(rectangle, fill=(0, 0, 0))
                redacted_regions.append((page_number, rectangle))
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
        remaining_codes = any(_barcode_rectangles(page) for page in document)
        remaining_regions = any(document[number].get_textbox(rectangle).strip() for number, rectangle in redacted_regions)
    # Age/sex can legitimately recur in reference ranges. Check their actual regions,
    # not every occurrence of a low-entropy value such as "34" elsewhere in the report.
    repeatable_kinds = {"PERSON", "TCKN", "PATIENT_ID", "IDENTIFIER", "EMAIL", "PHONE"}
    remaining_values = any(re.search(r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(item.value).split()) + r"(?!\w)", normalize(output_text), re.IGNORECASE) for item in findings if item.kind in repeatable_kinds)
    if remaining_values or remaining_codes or remaining_regions:
        output.unlink(missing_ok=True)
        raise MaskingError("Çıktı doğrulaması başarısız oldu; güvenli olmayan çıktı silindi.")
    result = report("pdf", source, output, findings)
    if barcode_count:
        result["counts"]["BARCODE"] = barcode_count
        result["redacted"] += barcode_count
    return result
