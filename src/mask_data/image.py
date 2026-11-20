from __future__ import annotations

import re
from pathlib import Path

import zxingcpp

from .core import MaskingError, detect, distinctive_value, normalize, repeat_findings, report
from .layout import group_rectangles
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


def mask_image(source: Path, output: Path) -> dict[str, object]:
    from PIL import Image, ImageDraw, ImageOps

    if not ocr.available():
        raise MaskingError("Görüntü maskeleme için OCR gerekir; 'pip install -e .[ocr]' kurun.")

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
    findings = repeat_findings(text, detect(text))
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
        check_text, _ = ocr.ocr_boxes(check_image)
        remaining_codes = _barcode_rectangles(check_image, valid_only=True)
    # OCR noise from the black boxes is expected; only distinctive values must be gone.
    normalized = normalize(check_text)
    remaining_values = any(
        re.search(r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(item.value).split()) + r"(?!\w)", normalized, re.IGNORECASE)
        for item in findings
        if distinctive_value(item)
    )
    if remaining_codes or remaining_values:
        output.unlink(missing_ok=True)
        failed = ", ".join(
            name
            for name, hit in (("maskelenmemiş değer", remaining_values), ("kalan barkod", remaining_codes))
            if hit
        )
        raise MaskingError(f"Çıktı doğrulaması başarısız ({failed}); güvenli olmayan çıktı silindi.")
    result = report("image", source, output, findings)
    if barcode_count:
        result["counts"]["BARCODE"] = barcode_count
        result["redacted"] += barcode_count
    confidence = [box.conf for box in boxes if box.conf >= 0]
    if confidence:
        result["ocr_confidence"] = round(sum(confidence) / len(confidence), 3)
        result["ocr_low_conf"] = sum(1 for value in confidence if value < 0.6)
    return result
