from __future__ import annotations

import math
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


def _remove_shadows(gray):
    """Düzensiz aydınlatma ve gölgeleri arka plan bölmesiyle temizler."""
    import numpy as np
    from PIL import Image, ImageFilter

    small_w = max(1, gray.width // 4)
    small_h = max(1, gray.height // 4)
    bg_small = gray.resize((small_w, small_h), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=12))
    bg_small_arr = np.asarray(bg_small, dtype=np.float32)
    # Temiz, homojen beyaz sayfalara gereksiz arka plan bölmesi uygulama.
    if float(np.std(bg_small_arr)) < 10.0:
        return gray
    arr = np.asarray(gray, dtype=np.float32)
    bg = bg_small.resize((gray.width, gray.height), Image.Resampling.BILINEAR)
    bg_arr = np.maximum(np.asarray(bg, dtype=np.float32), 1.0)
    normalized = np.clip((arr / bg_arr) * 245.0, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(normalized, mode="L")


def estimate_skew_angle(gray) -> float:
    """Yatay projeksiyon varyansı ile sayfa eğiklik açısını (-12..+12 derece) bulur."""
    import numpy as np
    from PIL import Image

    max_dim = max(gray.width, gray.height)
    if max_dim <= 0:
        return 0.0
    scale = min(1.0, 560.0 / max_dim)
    small = gray.resize((max(1, round(gray.width * scale)), max(1, round(gray.height * scale))), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.uint8)
    # Koyu mürekkep pikselleri = 1, arka plan = 0
    ink = ((arr < 170).astype(np.uint8)) * 255
    active_rows = int((ink.sum(axis=1) > 0).sum())
    if int(ink.sum()) < 255 * 30 or active_rows < max(30, int(small.height * 0.08)):
        return 0.0
    ink_img = Image.fromarray(ink, mode="L")

    def score(angle: float) -> float:
        rotated = ink_img.rotate(angle, resample=Image.Resampling.NEAREST, expand=True, fillcolor=0)
        proj = np.asarray(rotated, dtype=np.float32).sum(axis=1)
        return float(np.sum(proj * proj))

    base_score = score(0.0)
    best_angle = 0.0
    best_score = base_score
    for angle in (-12.0, -10.5, -9.0, -7.5, -6.0, -4.5, -3.0, -1.5, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0, 10.5, 12.0):
        s = score(angle)
        if s > best_score:
            best_score = s
            best_angle = angle

    coarse_angle = best_angle
    for offset in (-1.0, -0.75, -0.5, -0.25, 0.25, 0.5, 0.75, 1.0):
        cand = coarse_angle + offset
        s = score(cand)
        if s > best_score:
            best_score = s
            best_angle = cand

    if best_score <= base_score * 1.15:
        return 0.0
    return 0.0 if abs(best_angle) < 0.75 else best_angle


def _unrotate_rect(
    rect: tuple[float, float, float, float],
    cx: float,
    cy: float,
    angle_deg: float,
) -> tuple[float, float, float, float]:
    if angle_deg == 0.0:
        return rect
    t = math.radians(angle_deg)
    cos_t = math.cos(t)
    sin_t = math.sin(t)
    x0, y0, x1, y1 = rect
    xs: list[float] = []
    ys: list[float] = []
    for rx, ry in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
        dx, dy = rx - cx, ry - cy
        xs.append(cx + dx * cos_t - dy * sin_t)
        ys.append(cy + dx * sin_t + dy * cos_t)
    return (min(xs), min(ys), max(xs), max(ys))


def preprocess_image(image, min_max_dim: int = 1800, target_dim: int = 2400, deskew: bool = True):
    """OCR öncesi gölge temizleme, ölçekleme, kontrast iyileştirme ve eğiklik düzeltme."""
    from PIL import Image, ImageFilter, ImageOps

    gray = image.convert("L") if image.mode != "L" else image
    max_dim = max(gray.width, gray.height)
    scale_factor = 1.0
    if 0 < max_dim < min_max_dim:
        scale_factor = min(3.0, target_dim / max_dim)
        new_size = (max(1, round(gray.width * scale_factor)), max(1, round(gray.height * scale_factor)))
        gray = gray.resize(new_size, Image.Resampling.BICUBIC)
    gray = _remove_shadows(gray)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    if scale_factor > 1.0:
        gray = gray.filter(ImageFilter.UnsharpMask(radius=0.8, percent=70, threshold=5))
    angle = estimate_skew_angle(gray) if deskew else 0.0
    if angle != 0.0:
        gray = gray.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    return gray, scale_factor, angle


def ocr_boxes(image, preprocess: bool = True) -> tuple[str, list[TextBox]]:
    import pytesseract
    from pytesseract import Output

    command = _tesseract_cmd()
    if command:
        pytesseract.pytesseract.tesseract_cmd = command
    if preprocess and hasattr(image, "convert"):
        work_image, up_scale, skew_angle = preprocess_image(image)
        cx, cy = work_image.width / 2.0, work_image.height / 2.0
    else:
        work_image, up_scale, skew_angle = image, 1.0, 0.0
        cx, cy = 0.0, 0.0
    data = pytesseract.image_to_data(work_image, lang=LANG, output_type=Output.DICT)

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
        left, top = float(data["left"][index]), float(data["top"][index])
        width, height = float(data["width"][index]), float(data["height"][index])
        raw_rect = (left, top, left + width, top + height)
        unrot = _unrotate_rect(raw_rect, cx, cy, skew_angle)
        rect = (unrot[0] / up_scale, unrot[1] / up_scale, unrot[2] / up_scale, unrot[3] / up_scale)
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
