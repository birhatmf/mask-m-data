from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .layout import TextBox

LANG = "tur+eng"


def _tesseract_cmd() -> str | None:
    command = os.environ.get("MASK_DATA_TESSERACT_CMD")
    if command:
        return command
    found = shutil.which("tesseract")
    if found:
        return found
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "tesseract"
        if bundled.exists():
            return str(bundled)
    return None


def available() -> bool:
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return _tesseract_cmd() is not None


def ocr_boxes(image) -> tuple[str, list[TextBox]]:
    import pytesseract
    from pytesseract import Output

    command = _tesseract_cmd()
    if command:
        pytesseract.pytesseract.tesseract_cmd = command
    data = pytesseract.image_to_data(image, lang=LANG, output_type=Output.DICT)

    parts: list[str] = []
    boxes: list[TextBox] = []
    rows: dict[tuple[int, int, int], int] = {}
    offset = 0
    previous_line = None
    for index, word in enumerate(data["text"]):
        if not word.strip():
            continue
        line = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        if previous_line is not None:
            separator = "\n" if line != previous_line else " "
            parts.append(separator)
            offset += len(separator)
        row = rows.setdefault(line, len(rows))
        left, top = data["left"][index], data["top"][index]
        rect = (left, top, left + data["width"][index], top + data["height"][index])
        raw_conf = float(data["conf"][index])
        conf = raw_conf / 100 if raw_conf >= 0 else -1.0
        parts.append(word)
        boxes.append(TextBox(offset, offset + len(word), 0, rect, row, conf))
        offset += len(word)
        previous_line = line
    return "".join(parts), boxes


def render_page(page, target_pixels: float = 3500.0):
    """Sayfayı OCR ölçeğinde gri görüntüye çevirir; (image, scale) döner."""
    import pymupdf
    from PIL import Image

    scale = min(6.0, target_pixels / max(page.rect.width, page.rect.height))
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False)
    return Image.frombytes("L", (pixels.width, pixels.height), pixels.samples), scale


def page_boxes(page, target_pixels: float = 3500.0) -> tuple[str, list[TextBox]]:
    import pymupdf

    image, scale = render_page(page, target_pixels)
    text, boxes = ocr_boxes(image)
    mapped = []
    for box in boxes:
        x0, y0, x1, y1 = box.rect
        corners = [pymupdf.Point(x0 / scale, y0 / scale) * page.derotation_matrix,
                   pymupdf.Point(x1 / scale, y1 / scale) * page.derotation_matrix]
        mapped.append(
            TextBox(
                box.start,
                box.end,
                page.number,
                (min(p.x for p in corners), min(p.y for p in corners), max(p.x for p in corners), max(p.y for p in corners)),
                box.row,
                box.conf,
            )
        )
    return text, mapped
