from __future__ import annotations

import re
from pathlib import Path

import zxingcpp

from .core import Finding, MaskingError, detect, distinctive_value, normalize, repeat_findings, report
from .layout import group_rectangles, spatial_kv_findings
from .pdf import _column_findings, _table_findings, _time_attached_names
from . import ocr

SAVE_FORMAT = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".tiff": "TIFF",
    ".tif": "TIFF",
    ".bmp": "BMP",
    ".webp": "WEBP",
}


def _barcode_rectangles(image, valid_only: bool = False) -> list[tuple[float, float, float, float]]:
    rectangles = []
    for code in zxingcpp.read_barcodes(image.convert("L"), return_errors=True):
        if valid_only and not code.valid:
            continue
        position = code.position
        if position is None:
            continue
        xs = [position.top_left.x, position.top_right.x, position.bottom_left.x, position.bottom_right.x]
        ys = [position.top_left.y, position.top_right.y, position.bottom_left.y, position.bottom_right.y]
        rectangles.append((min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2))
    return rectangles


def _find_leftovers(check_text: str, findings: list[Finding]) -> list[Finding]:
    normalized = normalize(check_text)
    leftovers: list[Finding] = []
    seen: set[str] = set()
    for item in findings:
        if not distinctive_value(item):
            continue
        parts = normalize(item.value).split()
        if not parts:
            continue
        key = " ".join(parts).casefold()
        if key in seen:
            continue
        seen.add(key)
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(p) for p in parts) + r"(?!\w)", re.IGNORECASE)
        for m in pattern.finditer(normalized):
            leftovers.append(Finding(m.start(), m.end(), item.kind, check_text[m.start() : m.end()], source="verify_heal"))
    return leftovers


def mask_image(source: Path, output: Path) -> dict[str, object]:
    from PIL import Image, ImageDraw, ImageOps

    if not ocr.available():
        raise MaskingError("Görüntü maskeleme için OCR gerekir; 'pip install -e .[ai]' veya '[ocr]' kurun.")

    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    save_format = SAVE_FORMAT.get(source.suffix.lower())
    if save_format is None:
        raise MaskingError("Desteklenmeyen görüntü biçimi.")
    output.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
    text, boxes = ocr.ocr_boxes(image)
    findings = repeat_findings(
        text,
        detect(text)
        + _table_findings(text, boxes)
        + _column_findings(text, boxes)
        + _time_attached_names(text)
        + spatial_kv_findings(text, boxes),
    )
    draw = ImageDraw.Draw(image)
    for finding in findings:
        for _page, rectangle in group_rectangles(finding, boxes, mode="pad"):
            draw.rectangle(rectangle, fill=(0, 0, 0))
    barcode_count = 0
    for rectangle in _barcode_rectangles(image):
        draw.rectangle(rectangle, fill=(0, 0, 0))
        barcode_count += 1
    image.save(output, format=save_format)

    with Image.open(output) as opened:
        check_image = opened.convert("RGB")
        check_text, check_boxes = ocr.ocr_boxes(check_image)
        remaining_codes = _barcode_rectangles(check_image, valid_only=True)
    leftovers = _find_leftovers(check_text, findings)

    # Self-Healing 2. geçiş: OCR açı/gürültü değişiminden doğan kalan bir değer varsa 1 kez onar
    healed = False
    if leftovers or remaining_codes:
        with Image.open(output) as opened:
            heal_img = opened.convert("RGB")
        heal_draw = ImageDraw.Draw(heal_img)
        for lf in leftovers:
            for _page, rect in group_rectangles(lf, check_boxes, mode="pad"):
                heal_draw.rectangle(rect, fill=(0, 0, 0))
        for rect in remaining_codes:
            heal_draw.rectangle(rect, fill=(0, 0, 0))
            barcode_count += 1
        heal_img.save(output, format=save_format)
        healed = True
        with Image.open(output) as opened:
            check_image = opened.convert("RGB")
            check_text, _ = ocr.ocr_boxes(check_image)
            remaining_codes = _barcode_rectangles(check_image, valid_only=True)
        leftovers = _find_leftovers(check_text, findings)

    remaining_values = bool(leftovers)
    if remaining_codes or remaining_values:
        output.unlink(missing_ok=True)
        failed = ", ".join(
            name
            for name, hit in (("maskelenmemiş değer", remaining_values), ("kalan barkod", remaining_codes))
            if hit
        )
        raise MaskingError(f"Çıktı doğrulaması başarısız ({failed}); güvenli olmayan çıktı silindi.")
    result = report("image", source, output, findings)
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
