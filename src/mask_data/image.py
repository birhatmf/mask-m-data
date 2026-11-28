from __future__ import annotations

from pathlib import Path

import zxingcpp

from .core import MaskPolicy, MaskingError, report
from .layout import group_rectangles
from .pdf import detect_spatial_document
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


def _save_clean_image(image, output: Path, save_format: str) -> None:
    """EXIF, GPS, XMP ve kamera üstverilerini tamamen temizleyerek görüntüyü kaydeder."""
    from PIL import Image

    clean = Image.new("RGB", image.size)
    clean.paste(image)
    save_kwargs: dict[str, object] = {}
    if save_format == "JPEG":
        save_kwargs["quality"] = 92
    clean.save(output, format=save_format, **save_kwargs)


def _rect_not_blackened(image, rect: tuple[float, float, float, float]) -> bool:
    """Kırmızı/siyah redaksiyon kutusunun piksellerde fiziksel olarak karartıldığını doğrular."""
    w, h = image.size
    x0 = max(0, min(w - 1, int(rect[0]) + 1))
    y0 = max(0, min(h - 1, int(rect[1]) + 1))
    x1 = max(x0 + 1, min(w, int(rect[2]) - 1))
    y1 = max(y0 + 1, min(h, int(rect[3]) - 1))
    crop = image.crop((x0, y0, x1, y1)).convert("L")
    pixels = crop.tobytes()
    if not pixels:
        return False
    return (sum(pixels) / len(pixels)) > 20.0


def mask_image(source: Path, output: Path, policy: MaskPolicy | None = None) -> dict[str, object]:
    from PIL import Image, ImageDraw, ImageOps

    if not ocr.available():
        raise MaskingError("Görüntü maskeleme için OCR gerekir; 'pip install -e .[ai]' veya '[ocr]' kurun.")

    active_policy = policy or MaskPolicy()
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
    findings = detect_spatial_document(text, boxes, policy=active_policy)

    draw = ImageDraw.Draw(image)
    redacted_rects: list[tuple[float, float, float, float]] = []
    for finding in findings:
        for _page, rectangle in group_rectangles(finding, boxes, mode="pad"):
            draw.rectangle(rectangle, fill=(0, 0, 0))
            if active_policy.stamp_labels:
                draw.text((rectangle[0] + 3, rectangle[1] + 2), f"[{finding.kind}]", fill=(255, 255, 255))
            redacted_rects.append(rectangle)
    barcode_count = 0
    for rectangle in _barcode_rectangles(image):
        draw.rectangle(rectangle, fill=(0, 0, 0))
        redacted_rects.append(rectangle)
        barcode_count += 1
    _save_clean_image(image, output, save_format)

    # Hızlı fiziksel piksel + barkod doğrulaması (çift tam-OCR yerine)
    with Image.open(output) as opened:
        check_image = opened.convert("RGB")
        remaining_codes = _barcode_rectangles(check_image, valid_only=True) if barcode_count > 0 else []
        unblackened = any(_rect_not_blackened(check_image, rect) for rect in redacted_rects) if not active_policy.stamp_labels else False

    healed = False
    if remaining_codes:
        with Image.open(output) as opened:
            heal_img = opened.convert("RGB")
        heal_draw = ImageDraw.Draw(heal_img)
        for rect in remaining_codes:
            heal_draw.rectangle(rect, fill=(0, 0, 0))
            barcode_count += 1
        _save_clean_image(heal_img, output, save_format)
        healed = True
        with Image.open(output) as opened:
            remaining_codes = _barcode_rectangles(opened.convert("RGB"), valid_only=True)

    if remaining_codes or unblackened:
        output.unlink(missing_ok=True)
        failed = ", ".join(
            name
            for name, hit in (("temizlenmemiş bölge", unblackened), ("kalan barkod", bool(remaining_codes)))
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
