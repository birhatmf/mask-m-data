from __future__ import annotations

from pathlib import Path
import re

import pymupdf
import zxingcpp

from .core import (
    FIELD_LABEL,
    Finding,
    MaskPolicy,
    MaskingError,
    detect,
    distinctive_value,
    find_leftover_matches,
    label_kind,
    labelled_value,
    normalize,
    repeat_findings,
    report,
)
from .layout import Rect, TextBox, group_by_row, group_rectangles, reconstruct_visual_rows, spatial_kv_findings
from . import ocr

__all__ = ["MaskingError", "mask_pdf", "detect_spatial_document"]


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


def _overlaps_native(rect: Rect, native_rects: list[Rect]) -> bool:
    x0, y0, x1, y1 = rect
    area = max(1e-6, (x1 - x0) * (y1 - y0))
    for nx0, ny0, nx1, ny1 in native_rects:
        ix0, iy0 = max(x0, nx0), max(y0, ny0)
        ix1, iy1 = min(x1, nx1), min(y1, ny1)
        if ix1 > ix0 and iy1 > iy0 and ((ix1 - ix0) * (iy1 - iy0)) / area > 0.5:
            return True
    return False


def _text_layer_quality(page: pymupdf.Page, raw: dict, chars: list[dict]) -> str:
    """Metin katmanının temiz dijital metin mi yoksa bozuk tarayıcı OCR'ı mı olduğunu saptar.

    Dönen değerler:
    - `"empty"`: hiç karakter yok
    - `"sandwich_bad"`: tam sayfa tarama görüntüsü + görünmez veya bozuk gömülü metin katmanı
    - `"clean"`: güvenilir dijital metin katmanı
    """
    if not chars:
        return "empty"
    if not page.get_images(full=True):
        return "clean"

    has_full_scan = _has_large_image(page, min_ratio=0.45)
    if not has_full_scan:
        return "clean"

    total = len(chars)
    garbled = sum(
        1
        for ch in chars
        if ch["c"] == "\ufffd" or (ord(ch["c"]) < 32 and ch["c"] not in "\t\n\r")
    )
    if total > 0 and (garbled / total) > 0.04:
        return "sandwich_bad"

    # PDF içerik akışında görünmez metin (`3 Tr`) tarayıcı OCR katmanının (sandwich PDF) imzasıdır.
    # Görünmez katmanda çok az veya düşük kaliteli metin varsa kendi OCR motorumuzu çalıştırırız.
    invisible_layer = False
    try:
        stream = page.read_contents()
        if b" 3 Tr" in stream or b"\n3 Tr" in stream:
            invisible_layer = True
    except Exception:  # noqa: BLE001
        invisible_layer = False

    if invisible_layer:
        # Gömülü tarayıcı OCR'ı genellikle bozuk/eksiktir; kendi yüksek-recall OCR'ımızı tercih et.
        return "sandwich_bad"

    # Tam sayfa görüntü üzerinde çok az dağınık/kırık karakter varsa tarama kalıntısıdır
    non_space = [ch["c"] for ch in chars if not ch["c"].isspace()]
    if non_space:
        alnum = sum(1 for c in non_space if c.isalnum())
        if len(non_space) >= 12 and (alnum / len(non_space)) < 0.45:
            return "sandwich_bad"
    return "clean"


def _build_native_page_rows(chars: list[dict], page_number: int, text_offset: int) -> tuple[str, list[TextBox], list[Rect]]:
    parts: list[str] = []
    boxes: list[TextBox] = []
    native_rects: list[Rect] = []
    offset = text_offset

    # Karakter yüksekliğine göre dinamik satır toleransı (9pt etiket + 11pt bold değer aynı satırda kalır)
    heights = sorted(max(1.0, ch["bbox"][3] - ch["bbox"][1]) for ch in chars)
    median_h = heights[len(heights) // 2] if heights else 10.0
    row_tol = max(2.2, min(5.5, median_h * 0.35))

    rows: list[list[dict]] = []
    for char in sorted(chars, key=lambda item: (item["origin"][1], item["bbox"][0])):
        if not rows or abs(char["origin"][1] - rows[-1][0]["origin"][1]) > row_tol:
            rows.append([])
        rows[-1].append(char)

    for row_number, row in enumerate(rows):
        previous = None
        for char in sorted(row, key=lambda item: item["bbox"][0]):
            bbox = char["bbox"]
            rect: Rect = (bbox[0], bbox[1], bbox[2], bbox[3])
            value = char["c"]
            if previous is not None and not value.isspace() and (not parts or not parts[-1].isspace()):
                height = max(1.0, bbox[3] - bbox[1])
                gap = bbox[0] - previous[2]
                separator = "\t" if gap > height * 1.5 else " " if gap > max(0.8, height * 0.12) else ""
                if separator:
                    parts.append(separator)
                    offset += len(separator)
            parts.append(value)
            boxes.append(TextBox(offset, offset + len(value), page_number, rect, row_number, -1.0, "native"))
            native_rects.append(rect)
            offset += len(value)
            previous = bbox
        parts.append("\n")
        offset += 1
    return "".join(parts), boxes, native_rects


def _extract(
    doc: pymupdf.Document,
    *,
    allow_ocr: bool = True,
    sandwich_pages: set[int] | None = None,
) -> tuple[str, list[TextBox]]:
    # 1. Aşama (Ana iş parçacığı): PyMuPDF sayfalarını tara, OCR gereken sayfaları önceden render et.
    page_plans: list[dict] = []
    ocr_jobs: list[tuple[int, object, float]] = []  # (page_number, PIL.Image, scale)

    for page_number, page in enumerate(doc):
        raw = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        chars = [
            char
            for block in raw["blocks"]
            if block["type"] == 0
            for line in block["lines"]
            for span in line["spans"]
            for char in span["chars"]
        ]
        quality = _text_layer_quality(page, raw, chars)
        has_images = bool(page.get_images(full=True))

        if allow_ocr and quality in {"empty", "sandwich_bad"} and has_images:
            if not ocr.available():
                if quality == "empty":
                    raise MaskingError(
                        f"{page_number + 1}. sayfa görüntü tabanlı; OCR için [ocr] veya [ai] ekini kurun."
                    )
                page_plans.append({"mode": "native", "chars": chars})
            else:
                if quality == "sandwich_bad" and sandwich_pages is not None:
                    sandwich_pages.add(page_number)
                image, scale = ocr.render_page(page)
                ocr_jobs.append((page_number, image, scale))
                page_plans.append({"mode": "ocr_only"})
        elif not chars:
            page_plans.append({"mode": "empty"})
        elif allow_ocr and has_images and ocr.available() and _has_large_image(page):
            image, scale = ocr.render_page(page)
            ocr_jobs.append((page_number, image, scale))
            page_plans.append({"mode": "hybrid", "chars": chars})
        else:
            page_plans.append({"mode": "native", "chars": chars})

    # 2. Aşama: RapidOCR kendi içinde 4 intra-op ONNX çekirdeğiyle en hızlı sırayla çalışır
    # (aynı oturuma çoklu thread göndermek çekirdek çekişmesi yaratır); çoklu dosya paralelliği batch.py'de yapılır.
    ocr_results: dict[int, tuple[str, list[TextBox]]] = {}
    for pn, img, sc in ocr_jobs:
        raw_txt, raw_boxes = ocr.ocr_boxes(img)
        confs = [b.conf for b in raw_boxes if b.conf >= 0]
        mean_c = (sum(confs) / len(confs)) if confs else 0.0
        if len(raw_boxes) < 4 or mean_c < 0.72:
            hi_txt, hi_boxes = ocr.page_boxes(doc[pn], target_pixels=3200.0)
            hi_c = [b.conf for b in hi_boxes if b.conf >= 0]
            hi_mean = (sum(hi_c) / len(hi_c)) if hi_c else 0.0
            if len(hi_boxes) * (0.4 + 0.6 * hi_mean) > len(raw_boxes) * (0.4 + 0.6 * mean_c) * 1.05:
                ocr_results[pn] = (hi_txt, hi_boxes)
                continue
        ocr_results[pn] = (raw_txt, ocr._map_ocr_boxes_to_page(doc[pn], raw_boxes, sc))

    # 3. Aşama: Sayfaları sırayla birleştir
    parts: list[str] = []
    offset = 0
    boxes: list[TextBox] = []
    for page_number, plan in enumerate(page_plans):
        mode = plan["mode"]
        if mode == "empty":
            parts.append("\n")
            offset += 1
            continue
        if mode == "ocr_only":
            page_text, page_boxes = ocr_results[page_number]
            for box in page_boxes:
                boxes.append(
                    TextBox(box.start + offset, box.end + offset, page_number, box.rect, box.row, box.conf, "ocr")
                )
            parts.append(page_text)
            offset += len(page_text)
            parts.append("\n")
            offset += 1
            continue
        chars = plan["chars"]
        if mode == "hybrid":
            native_text, native_boxes, page_native_rects = _build_native_page_rows(chars, page_number, 0)
            ocr_text, ocr_page_boxes = ocr_results[page_number]
            extra_ocr = [
                (ocr_text[box.start : box.end], box.rect, box.conf, "ocr")
                for box in ocr_page_boxes
                if not _overlaps_native(box.rect, page_native_rects) and ocr_text[box.start : box.end].strip()
            ]
            if not extra_ocr:
                for box in native_boxes:
                    boxes.append(
                        TextBox(box.start + offset, box.end + offset, page_number, box.rect, box.row, box.conf, "native")
                    )
                parts.append(native_text)
                offset += len(native_text)
            else:
                native_word_items: list[tuple[str, Rect, float, str]] = []
                by_row = group_by_row(native_boxes)
                for (_pg, _rw), rboxes in sorted(by_row.items()):
                    word_buf: list[TextBox] = []
                    for bx in rboxes:
                        ch = native_text[bx.start : bx.end]
                        if ch.isspace():
                            if word_buf:
                                wtxt = native_text[word_buf[0].start : word_buf[-1].end]
                                wrect = (
                                    min(b.rect[0] for b in word_buf),
                                    min(b.rect[1] for b in word_buf),
                                    max(b.rect[2] for b in word_buf),
                                    max(b.rect[3] for b in word_buf),
                                )
                                native_word_items.append((wtxt, wrect, -1.0, "native"))
                                word_buf = []
                        else:
                            if word_buf and bx.start > word_buf[-1].end:
                                wtxt = native_text[word_buf[0].start : word_buf[-1].end]
                                wrect = (
                                    min(b.rect[0] for b in word_buf),
                                    min(b.rect[1] for b in word_buf),
                                    max(b.rect[2] for b in word_buf),
                                    max(b.rect[3] for b in word_buf),
                                )
                                native_word_items.append((wtxt, wrect, -1.0, "native"))
                                word_buf = []
                            word_buf.append(bx)
                    if word_buf:
                        wtxt = native_text[word_buf[0].start : word_buf[-1].end]
                        wrect = (
                            min(b.rect[0] for b in word_buf),
                            min(b.rect[1] for b in word_buf),
                            max(b.rect[2] for b in word_buf),
                            max(b.rect[3] for b in word_buf),
                        )
                        native_word_items.append((wtxt, wrect, -1.0, "native"))

                fused_text, fused_boxes = reconstruct_visual_rows(
                    native_word_items + extra_ocr,
                    page_number=page_number,
                    row_offset=0,
                    text_offset=offset,
                )
                parts.append(fused_text)
                boxes.extend(fused_boxes)
                offset += len(fused_text)
                parts.append("\n")
                offset += 1
        else:
            native_text, native_boxes, _ = _build_native_page_rows(chars, page_number, offset)
            parts.append(native_text)
            boxes.extend(native_boxes)
            offset += len(native_text)

        parts.append("\n")
        offset += 1
    return "".join(parts), boxes


def detect_spatial_document(
    text: str,
    boxes: list[TextBox],
    policy: MaskPolicy | None = None,
) -> list[Finding]:
    """PDF, görüntü ve editör için tek ortak uzamsal + metin tespit hattı."""
    active_policy = policy or MaskPolicy()
    raw = (
        detect(text, policy=active_policy)
        + _table_findings(text, boxes)
        + _column_findings(text, boxes)
        + _time_attached_names(text)
        + spatial_kv_findings(text, boxes)
    )
    findings = repeat_findings(text, raw)
    if active_policy.exclude_kinds:
        findings = [item for item in findings if item.kind not in active_policy.exclude_kinds]
    if active_policy.allowlist:
        allowed_folded = [normalize(term).casefold() for term in active_policy.allowlist if term.strip()]
        findings = [
            item
            for item in findings
            if not any(
                allow in normalize(item.value).casefold() or normalize(item.value).casefold() in allow
                for allow in allowed_folded
            )
        ]
    if active_policy.min_confidence > 0:
        findings = [item for item in findings if item.confidence >= active_policy.min_confidence]
    return findings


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
            right = next(
                (
                    box.rect[0] - 3
                    for box in current
                    if index + 1 < len(labels) and box.end > start + labels[index + 1].start()
                ),
                float("inf"),
            )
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
NAME_AFTER_TIME = re.compile(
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
        (text[int(x0_start) : int(x1_end)], x0, x1, int(x0_start), int(x1_end))
        for x0, x1, x0_start, x1_end in merged
    ]


def _column_findings(text: str, boxes: list[TextBox]) -> list[Finding]:
    """Redact whole table columns whose header names an identifying field."""
    grouped: dict[int, list[list[TextBox]]] = {}
    for (page, _row), cells in group_by_row(boxes).items():
        grouped.setdefault(page, []).append(cells)
    findings: list[Finding] = []
    for page_rows in grouped.values():
        page_rows.sort(key=lambda cells: min(box.rect[1] for box in cells))
        for index, cells in enumerate(page_rows):
            header = _merge_cells(text, cells)
            if len(header) < 3 or any(
                ":" in chunk or len(chunk) > 24 or any(char.isdigit() for char in chunk)
                for chunk, *_rest in header
            ):
                continue
            # Son sütun için sonsuz genişlik (+inf) vermek sağdaki etiketsiz "Detay Görüntüle"
            # gibi arayüz buton sütunlarını yutar; sütun genişliğini başlık aralıklarına göre sınırla.
            header_steps = [
                header[i + 1][1] - header[i][1]
                for i in range(len(header) - 1)
                if header[i + 1][1] > header[i][1]
            ]
            default_last_width = max(110.0, min(190.0, (sum(header_steps) / len(header_steps)) * 1.05)) if header_steps else 150.0
            columns: list[tuple[str, float, float]] = [
                (
                    kind,
                    header[position][1],
                    header[position + 1][1]
                    if position + 1 < len(header)
                    else header[position][1] + default_last_width,
                )
                for position, (chunk, *_rest) in enumerate(header)
                if (kind := label_kind(chunk)) in COLUMN_KINDS
            ]
            if not columns:
                continue

            previous_top = min(box.rect[1] for box in cells)
            region: list[list[tuple[str, float, float, int, int]]] = []
            for below in page_rows[index + 1 :]:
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
        Finding(match.start(1), match.end(1), "PERSON", text[match.start(1) : match.end(1)])
        for match in NAME_AFTER_TIME.finditer(text)
    ]


def _inner(rectangle: pymupdf.Rect, inset: float = 1.0) -> pymupdf.Rect:
    inset = min(inset, (rectangle.x1 - rectangle.x0) / 4)
    return pymupdf.Rect(rectangle.x0 + inset, rectangle.y0, rectangle.x1 - inset, rectangle.y1)


def _barcode_rectangles(page: pymupdf.Page, valid_only: bool = False) -> list[pymupdf.Rect]:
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


def _find_leftover_matches(output_text: str, findings: list[Finding]) -> list[Finding]:
    """Geriye dönük uyumlu sarmalayıcı (`core.find_leftover_matches`)."""
    return find_leftover_matches(output_text, findings)


def _region_not_blackened(page: pymupdf.Page, rectangle: pymupdf.Rect) -> bool:
    """Taranmış/OCR sayfada redaksiyon dikdörtgeninin fiziksel olarak siyah boyandığını piksellerden doğrular."""
    clip = _inner(rectangle) & page.rect
    if clip.is_empty or clip.width < 1.0 or clip.height < 1.0:
        return False
    pix = page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(1.0, 1.0), colorspace=pymupdf.csGRAY, alpha=False)
    samples = pix.samples
    if not samples:
        return False
    # Siyah (0,0,0) redaksiyon dolgusu sonrasında ortalama parlaklık ~0 olmalıdır
    return (sum(samples) / len(samples)) > 20.0


def _verify_pdf(
    output: Path,
    findings: list[Finding],
    redacted_regions: list[tuple[int, pymupdf.Rect]],
    *,
    check_barcodes: bool = True,
    ocr_pages: set[int] | None = None,
    stamp_labels: bool = False,
):
    ocr_page_set = ocr_pages or set()
    with pymupdf.open(output) as document:
        # Doğrulamada tüm sayfayı tekrar tam OCR'dan geçirmek yerine dijital/gizli metin katmanını
        # hızlıca tararız; OCR sayfalarındaki redaksiyon kutularını ise doğrudan raster piksellerden doğrularız.
        output_text, output_boxes = _extract(document, allow_ocr=False)
        remaining_codes = (
            any(_barcode_rectangles(page, valid_only=True) for page in document)
            if check_barcodes
            else False
        )
        remaining_regions = False
        if not stamp_labels:
            for number, rectangle in redacted_regions:
                tb_text = document[number].get_textbox(_inner(rectangle)).strip()
                # Kenardan taşan tek başına noktalama (ör. gizli OCR katmanındaki ':') veri kaçağı değildir
                if any(ch.isalnum() for ch in tb_text):
                    remaining_regions = True
                    break
                if number in ocr_page_set and _region_not_blackened(document[number], rectangle):
                    remaining_regions = True
                    break
    leftovers = _find_leftover_matches(output_text, findings)
    return leftovers, remaining_codes, remaining_regions, output_boxes


def mask_pdf(source: Path, output: Path, policy: MaskPolicy | None = None) -> dict[str, object]:
    active_policy = policy or MaskPolicy()
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    with pymupdf.open(source) as document:
        if document.needs_pass:
            if not active_policy.pdf_password or not document.authenticate(active_policy.pdf_password):
                raise MaskingError("Parola korumalı PDF açılamadı; doğru PDF parolasını girin.")
        sandwich_pages: set[int] = set()
        text, boxes = _extract(document, sandwich_pages=sandwich_pages)
        findings = detect_spatial_document(text, boxes, policy=active_policy)
        # Bozuk tarayıcı gizli OCR katmanı (sandwich_bad) kayık koordinatlı PII sızdırabileceği için
        # raster görüntüyü koruyarak önce yalnızca bozuk görünmez metin katmanını tamamen temizle.
        for page_number in sorted(sandwich_pages):
            pg = document[page_number]
            pg.add_redact_annot(pg.rect, fill=False)
            pg.apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_NONE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
            )
        redacted_regions = []
        for finding in findings:
            rectangles = group_rectangles(finding, boxes, mode="auto")
            if not rectangles:
                raise MaskingError(
                    f"Bulunan {finding.kind} alanının sayfadaki konumu doğrulanamadı "
                    "(metin koordinatları eşleşmedi)."
                )
            for page_number, rectangle in rectangles:
                box = pymupdf.Rect(*rectangle)
                if active_policy.stamp_labels:
                    document[page_number].add_redact_annot(
                        box,
                        text=f"[{finding.kind}]",
                        text_color=(1, 1, 1),
                        fill=(0, 0, 0),
                        fontsize=7,
                    )
                else:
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

    ocr_pages = {box.page for box in boxes if box.source == "ocr"}
    leftovers, remaining_codes, remaining_regions, out_boxes = _verify_pdf(
        output,
        findings,
        redacted_regions,
        check_barcodes=barcode_count > 0,
        ocr_pages=ocr_pages,
        stamp_labels=active_policy.stamp_labels,
    )

    # Self-Healing 2. geçiş: Doğrulamada kaçak değer/barkod yakalanırsa silip çökmeden önce 1 kez onar
    healed = False
    if leftovers or remaining_codes:
        heal_rects: list[tuple[int, pymupdf.Rect]] = []
        for lf in leftovers:
            for page_number, rect in group_rectangles(lf, out_boxes, mode="pad"):
                heal_rects.append((page_number, pymupdf.Rect(*rect)))
        if heal_rects or remaining_codes:
            tmp_healed = output.with_name(f".{output.name}.heal.pdf")
            try:
                with pymupdf.open(output) as document:
                    for page_number, box in heal_rects:
                        document[page_number].add_redact_annot(box, fill=(0, 0, 0))
                        redacted_regions.append((page_number, box))
                    if remaining_codes:
                        for page in document:
                            for rect in _barcode_rectangles(page, valid_only=True):
                                page.add_redact_annot(rect, fill=(0, 0, 0))
                                barcode_count += 1
                    for page in document:
                        page.apply_redactions()
                    _strip_hidden_content(document)
                    document.save(tmp_healed, garbage=4, clean=True, deflate=True)
                tmp_healed.replace(output)
                healed = True
            finally:
                tmp_healed.unlink(missing_ok=True)
            leftovers, remaining_codes, remaining_regions, _ = _verify_pdf(
                output,
                findings,
                redacted_regions,
                check_barcodes=barcode_count > 0,
                ocr_pages=ocr_pages,
            )

    remaining_values = bool(leftovers)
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
    if healed:
        result["self_healed"] = True
    if barcode_count:
        result["counts"]["BARCODE"] = barcode_count
        result["redacted"] += barcode_count
    confidence = [box.conf for box in boxes if box.conf >= 0]
    if confidence:
        result["ocr_confidence"] = round(sum(confidence) / len(confidence), 3)
        result["ocr_low_conf"] = sum(1 for value in confidence if value < 0.6)
    return result
