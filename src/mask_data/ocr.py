"""Çift motorlu çevrimdışı OCR köprüsü: RapidOCR (PP-OCRv5 Latin ONNX) + ince ayarlı Tesseract.

- `MASK_DATA_OCR_ENGINE`: `auto` (varsayılan) | `rapidocr` | `tesseract`
- Kötü taramalarda `preprocess.preprocess_v2` ile RGB kaşe temizliği, 0/90° yön düzeltme,
  köşe kırpmasız deskew ve tablo çizgisi silme uygular.
- Düşük güven skorunda (< 0.68) Sauvola lokal binarizasyon ile 2. geçiş (ve gerekirse 180°
  ters sayfa kontrolü) çalıştırarak kötü taranmış belgelerde recall'ı maksimize eder.
- Ham kelime kutularını `layout.reconstruct_visual_rows` ile Y/X koordinatlarından görsel
  satırlara yeniden dizer (etiket-değer kopmalarını önler).
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from .layout import Rect, TextBox, reconstruct_visual_rows
from .models import resolve_ocr_model_paths
from .preprocess import ImageTransform, estimate_skew_angle, preprocess_v2, remove_shadows, sauvola_binarize

logger = logging.getLogger(__name__)

LANG = "tur+eng"
TESSERACT_BASE_CONFIG = "--oem 1 --psm 6 -c preserve_interword_spaces=1 -c load_system_dawg=0 -c load_freq_dawg=0"
TESSERACT_SPARSE_CONFIG = "--oem 1 --psm 11 -c preserve_interword_spaces=1 -c load_system_dawg=0 -c load_freq_dawg=0"

_RAPID_LOCK = threading.Lock()
_RAPID_ENGINE: Any = None
_RAPID_INIT_DONE = False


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


def tesseract_available() -> bool:
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return _tesseract_cmd() is not None


def rapidocr_available() -> bool:
    try:
        import rapidocr  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def _preferred_engine() -> str:
    mode = os.environ.get("MASK_DATA_OCR_ENGINE", "auto").strip().lower()
    if mode == "tesseract":
        return "tesseract" if tesseract_available() else ("rapidocr" if rapidocr_available() else "none")
    if mode == "rapidocr":
        return "rapidocr" if rapidocr_available() else ("tesseract" if tesseract_available() else "none")
    # auto: RapidOCR (ONNX derin öğrenme) öncelikli, yoksa Tesseract
    if rapidocr_available():
        return "rapidocr"
    if tesseract_available():
        return "tesseract"
    return "none"


def available() -> bool:
    return _preferred_engine() != "none"


def _get_rapidocr():
    global _RAPID_ENGINE, _RAPID_INIT_DONE
    if _RAPID_INIT_DONE:
        return _RAPID_ENGINE
    with _RAPID_LOCK:
        if _RAPID_INIT_DONE:
            return _RAPID_ENGINE
        _RAPID_INIT_DONE = True
        try:
            from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

            params: dict[str, Any] = {
                "Global.use_cls": True,
                "EngineConfig.onnxruntime.intra_op_num_threads": max(1, min(4, os.cpu_count() or 1)),
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Cls.engine_type": EngineType.ONNXRUNTIME,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
                "Rec.lang_type": LangRec.LATIN,
                # Kötü taranmış, düşük kontrastlı metinleri kaçırmamak için daha hassas eşikler
                "Det.thresh": 0.25,
                "Det.box_thresh": 0.42,
                "Det.unclip_ratio": 1.7,
            }
            local_paths = resolve_ocr_model_paths()
            if local_paths:
                params["Det.model_path"] = str(local_paths["det"])
                params["Rec.model_path"] = str(local_paths["rec"])
                if "cls" in local_paths:
                    params["Cls.model_path"] = str(local_paths["cls"])
                if "keys" in local_paths:
                    params["Rec.rec_keys_path"] = str(local_paths["keys"])
            _RAPID_ENGINE = RapidOCR(params=params)
        except Exception as exc:  # noqa: BLE001
            logger.warning("RapidOCR başlatılamadı (%s); Tesseract yedek motoruna dönülüyor.", exc)
            _RAPID_ENGINE = None
        return _RAPID_ENGINE


def _remove_shadows(gray):
    """Geriye dönük uyumluluk sarmalayıcısı."""
    return remove_shadows(gray)


def preprocess_image(image, min_max_dim: int = 1800, target_dim: int = 2400, deskew: bool = True):
    """Geriye dönük uyumlu ön-işleme API'si; `(gray, scale_factor, angle)` döner."""
    gray, transform = preprocess_v2(
        image,
        min_max_dim=min_max_dim,
        target_dim=target_dim,
        deskew=deskew,
        strip_stamps=True,
        strip_lines=True,
        binarize=False,
        coarse_rotate=False,
    )
    return gray, transform.scale_factor, transform.deskew_angle


def _poly_to_rect(poly) -> Rect:
    if len(poly) == 4 and isinstance(poly[0], (int, float)):
        return (float(poly[0]), float(poly[1]), float(poly[2]), float(poly[3]))
    xs = [float(pt[0]) for pt in poly]
    ys = [float(pt[1]) for pt in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def _iter_word_entries(word_results) -> list[tuple[str, float, Any]]:
    """RapidOCR `word_results` çıktısını düz `(kelime, güven, poly)` üçlülerine açar.

    RapidOCR 3.x farklı sayfa/satır düzenlerinde çıktıyı 2 veya 3 seviye iç içe
    tuple/list olarak döndürebilir; özyinelemeli tarama tüm biçimleri güvenle açar.
    """
    entries: list[tuple[str, float, Any]] = []

    def walk(item: Any) -> None:
        if item is None or isinstance(item, (str, bytes, int, float)):
            return
        if isinstance(item, (tuple, list)):
            if len(item) >= 3 and isinstance(item[0], str) and isinstance(item[1], (int, float)):
                entries.append((item[0], float(item[1]), item[2]))
                return
            for child in item:
                walk(child)

    walk(word_results)
    return entries


def _split_line_proportional(text: str, rect: Rect, conf: float) -> list[tuple[str, Rect, float]]:
    """`word_results` yoksa satırı boşluklardan orantısal X aralıklarına böler."""
    x0, y0, x1, y1 = rect
    total = max(1, len(text))
    width = x1 - x0
    items: list[tuple[str, Rect, float]] = []
    idx = 0
    while idx < len(text):
        while idx < len(text) and text[idx].isspace():
            idx += 1
        if idx >= len(text):
            break
        start = idx
        while idx < len(text) and not text[idx].isspace():
            idx += 1
        word = text[start:idx]
        wx0 = x0 + width * (start / total)
        wx1 = x0 + width * (idx / total)
        items.append((word, (wx0, y0, wx1, y1), conf))
    return items


def _rapidocr_raw_words(work_image) -> list[tuple[str, Rect, float, str]]:
    import numpy as np

    engine = _get_rapidocr()
    if engine is None:
        return []
    rgb = work_image.convert("RGB") if hasattr(work_image, "convert") else work_image
    arr = np.asarray(rgb)
    # RapidOCR OpenCV BGR bekler (gri->RGB'de aynı, renkli görüntüde kanal çevir)
    if arr.ndim == 3 and arr.shape[2] == 3:
        arr = arr[:, :, ::-1].copy()

    result = engine(arr, return_word_box=True)
    if result is None:
        return []

    raw_items: list[tuple[str, Rect, float, str]] = []
    word_results = getattr(result, "word_results", None)
    if word_results:
        for word, score, poly in _iter_word_entries(word_results):
            if not word.strip():
                continue
            rect = _poly_to_rect(poly)
            raw_items.append((word, rect, max(0.0, min(1.0, score)), "ocr"))
        if raw_items:
            return raw_items

    txts = getattr(result, "txts", None) or ()
    boxes = getattr(result, "boxes", None)
    scores = getattr(result, "scores", None) or ()
    if boxes is not None and len(txts) > 0:
        for line_txt, poly, score in zip(txts, boxes, scores):
            line_rect = _poly_to_rect(poly)
            for word, wrect, wconf in _split_line_proportional(str(line_txt), line_rect, float(score)):
                raw_items.append((word, wrect, max(0.0, min(1.0, wconf)), "ocr"))
    return raw_items


def _tesseract_raw_words(
    work_image,
    config: str = TESSERACT_BASE_CONFIG,
) -> list[tuple[str, Rect, float, str]]:
    import pytesseract
    from pytesseract import Output

    command = _tesseract_cmd()
    if command:
        pytesseract.pytesseract.tesseract_cmd = command
    data = pytesseract.image_to_data(work_image, lang=LANG, config=config, output_type=Output.DICT)
    raw_items: list[tuple[str, Rect, float, str]] = []
    for index, word in enumerate(data["text"]):
        if not word.strip():
            continue
        left, top = float(data["left"][index]), float(data["top"][index])
        width, height = float(data["width"][index]), float(data["height"][index])
        rect: Rect = (left, top, left + width, top + height)
        raw_conf = float(data["conf"][index])
        conf = raw_conf / 100.0 if raw_conf >= 0 else 0.0
        raw_items.append((word, rect, conf, "ocr"))
    return raw_items


def _tesseract_mock_compat(image) -> tuple[str, list[TextBox]]:
    """PIL Image olmayan mock nesnelerle çağrılan testler için geriye dönük yol."""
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
        left, top = float(data["left"][index]), float(data["top"][index])
        width, height = float(data["width"][index]), float(data["height"][index])
        rect = (left, top, left + width, top + height)
        raw_conf = float(data["conf"][index])
        conf = raw_conf / 100.0 if raw_conf >= 0 else -1.0
        parts.append(word)
        boxes.append(TextBox(offset, offset + len(word), 0, rect, row, conf, "ocr"))
        offset += len(word)
        previous_line = line
    return "".join(parts), boxes


def _quality_score(items: list[tuple[str, Rect, float, str]]) -> float:
    """İki OCR geçişinden hangisinin daha kaliteli olduğunu seçer (recall + güven)."""
    if not items:
        return 0.0
    alnum_chars = sum(sum(1 for ch in w if ch.isalnum()) for w, _, _, _ in items)
    mean_conf = sum(max(0.0, c) for _, _, c, _ in items) / len(items)
    return alnum_chars * (0.4 + 0.6 * mean_conf)


def _mean_conf(items: list[tuple[str, Rect, float, str]]) -> float:
    if not items:
        return 0.0
    return sum(max(0.0, c) for _, _, c, _ in items) / len(items)


def ocr_boxes(image, preprocess: bool = True) -> tuple[str, list[TextBox]]:
    """Görüntüden görsel satır düzeni korunmuş `(metin, TextBox[])` çıkarır."""
    if not hasattr(image, "convert"):
        return _tesseract_mock_compat(image)

    engine_name = _preferred_engine()
    if engine_name == "none":
        raise RuntimeError("OCR motoru bulunamadı; 'rapidocr' + 'onnxruntime' veya Tesseract kurun.")

    if preprocess:
        work_image, transform = preprocess_v2(
            image,
            deskew=True,
            strip_stamps=True,
            strip_lines=True,
            binarize=False,
            coarse_rotate=True,
        )
    else:
        work_image = image
        transform = None

    if engine_name == "rapidocr":
        best_items = _rapidocr_raw_words(work_image)
        # Kötü kontrast/silik tarama durumunda Sauvola binarizasyon ile 2. geçiş dene
        if preprocess and (len(best_items) < 4 or _mean_conf(best_items) < 0.72):
            bin_image = sauvola_binarize(work_image)
            alt_items = _rapidocr_raw_words(bin_image)
            if _quality_score(alt_items) > _quality_score(best_items) * 1.05:
                best_items = alt_items
        # RapidOCR hiç sonuç bulamadıysa ve Tesseract mevcutsa yedek geçiş
        if not best_items and tesseract_available():
            best_items = _tesseract_raw_words(work_image, config=TESSERACT_SPARSE_CONFIG)
    else:
        best_items = _tesseract_raw_words(work_image, config=TESSERACT_BASE_CONFIG)
        if preprocess and (len(best_items) < 4 or _mean_conf(best_items) < 0.68):
            bin_image = sauvola_binarize(work_image)
            alt_items = _tesseract_raw_words(bin_image, config=TESSERACT_SPARSE_CONFIG)
            if _quality_score(alt_items) > _quality_score(best_items) * 1.05:
                best_items = alt_items

    # Satır/okuma sırasını DÜZELTİLMİŞ (yatay) koordinat uzayında kur,
    # sonra redaksiyon kutularını orijinal görüntü koordinatına geri döndür.
    text, boxes = reconstruct_visual_rows(best_items, page_number=0)
    if transform is not None:
        boxes = [
            TextBox(
                box.start,
                box.end,
                box.page,
                transform.invert_rect(box.rect),
                box.row,
                box.conf,
                box.source,
            )
            for box in boxes
        ]
    return text, boxes


def render_page(page, target_pixels: float = 2200.0):
    """Sayfayı OCR ölçeğinde RGB görüntüye çevirir (kaşe temizliği için); `(image, scale)` döner."""
    import pymupdf
    from PIL import Image

    scale = min(6.0, target_pixels / max(page.rect.width, page.rect.height))
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
    return Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples), scale


def _map_ocr_boxes_to_page(page, boxes: list[TextBox], scale: float) -> list[TextBox]:
    import pymupdf

    mapped = []
    for box in boxes:
        x0, y0, x1, y1 = box.rect
        corners = [
            pymupdf.Point(x0 / scale, y0 / scale) * page.derotation_matrix,
            pymupdf.Point(x1 / scale, y1 / scale) * page.derotation_matrix,
        ]
        mapped.append(
            TextBox(
                box.start,
                box.end,
                page.number,
                (
                    min(p.x for p in corners),
                    min(p.y for p in corners),
                    max(p.x for p in corners),
                    max(p.y for p in corners),
                ),
                box.row,
                box.conf,
                "ocr",
            )
        )
    return mapped


def page_boxes(page, target_pixels: float = 2200.0) -> tuple[str, list[TextBox]]:
    """Uyarlanabilir çözünürlüklü sayfa OCR'ı: 2200px hızlı geçiş, düşük güvende 3200px yedek."""
    image, scale = render_page(page, target_pixels)
    text, boxes = ocr_boxes(image)
    if target_pixels <= 2400.0:
        confs = [box.conf for box in boxes if box.conf >= 0]
        mean_conf = (sum(confs) / len(confs)) if confs else 0.0
        if len(boxes) < 4 or mean_conf < 0.72:
            hi_image, hi_scale = render_page(page, 3200.0)
            hi_text, hi_boxes = ocr_boxes(hi_image)
            hi_confs = [box.conf for box in hi_boxes if box.conf >= 0]
            hi_mean = (sum(hi_confs) / len(hi_confs)) if hi_confs else 0.0
            if len(hi_boxes) * (0.4 + 0.6 * hi_mean) > len(boxes) * (0.4 + 0.6 * mean_conf) * 1.05:
                return hi_text, _map_ocr_boxes_to_page(page, hi_boxes, hi_scale)
    return text, _map_ocr_boxes_to_page(page, boxes, scale)
