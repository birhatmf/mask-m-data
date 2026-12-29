"""PP-OCRv6 ile yerel okuma. Model rapidocr paketinin içinde gelir, indirme yapılmaz."""
from __future__ import annotations

import os
import threading

from .model import MaskError, Rect

_lock = threading.Lock()
_engine = None


def get():
    global _engine
    with _lock:
        if _engine is None:
            try:
                from rapidocr import RapidOCR

                _engine = RapidOCR(params={
                    "Global.log_level": "critical", "Global.use_cls": False,
                    "EngineConfig.onnxruntime.intra_op_num_threads": max(1, min(4, os.cpu_count() or 1)),
                    "Det.limit_type": "max", "Det.limit_side_len": 1280,
                    "Det.thresh": 0.25, "Det.box_thresh": 0.42, "Det.unclip_ratio": 1.7,
                })
            except Exception as exc:
                raise MaskError("Yazı tanıma başlatılamadı, taranmış belge işlenmedi. Uygulamayı yeniden kurun.") from exc
        return _engine


def _prepare(rgb):
    """Kaşeyi soldurur, küçük görüntüyü büyütür, eğriliği düzeltir. (görüntü, 2x3 dönüşüm) döner."""
    import cv2
    import numpy as np

    top, low = rgb.max(2).astype(np.int16), rgb.min(2).astype(np.int16)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    colored = (top - low > 0.22 * np.maximum(top, 1)) & (top > 77)
    if 40 < int(colored.sum()) < 0.75 * colored.size:
        gray = np.where(colored, np.maximum(gray, np.minimum(top * 1.08, 255).astype(np.uint8)), gray)
    side = max(gray.shape)
    k = min(3.0, 2200 / side) if side < 1800 else 1.0
    if k > 1:
        gray = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    M = np.array([[k, 0, 0], [0, k, 0]], float)

    s = min(1.0, 700 / max(gray.shape))
    ink = (cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) < 170).astype(np.uint8) * 255
    h, w = ink.shape
    if ink.any() and np.var(ink.sum(0) / 255.0) / h > 2.2 * np.var(ink.sum(1) / 255.0) / w:
        H = gray.shape[0]
        gray = cv2.rotate(gray, cv2.ROTATE_90_CLOCKWISE)          # yan dönmüş sayfa
        M = np.array([[0, -1, H], [1, 0, 0]], float) @ np.vstack([M, [0, 0, 1]])
        ink = cv2.rotate(ink, cv2.ROTATE_90_CLOCKWISE)
        h, w = ink.shape

    def energy(a: float) -> float:
        rot = cv2.warpAffine(ink, cv2.getRotationMatrix2D((w / 2, h / 2), a, 1), (w, h), flags=cv2.INTER_NEAREST)
        return float((rot.sum(1) / 255.0 ** 1) @ (rot.sum(1) / 255.0))

    zero = energy(0)
    best = max(np.arange(-15, 15.1, 1.5), key=energy)
    best = max(best + np.arange(-1.25, 1.3, 0.25), key=energy)
    if abs(best) >= 0.75 and energy(best) > zero * 1.12:
        H, W = gray.shape
        R = cv2.getRotationMatrix2D((W / 2, H / 2), best, 1)
        c, n = abs(R[0, 0]), abs(R[0, 1])
        W2, H2 = int(H * n + W * c), int(H * c + W * n)
        R[:, 2] += (W2 - W) / 2, (H2 - H) / 2
        gray = cv2.warpAffine(gray, R, (W2, H2), flags=cv2.INTER_CUBIC, borderValue=255)
        M = R @ np.vstack([M, [0, 0, 1]])
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB), M


def _grid(rgb) -> list[list[list[Rect]]]:
    """Taranmış sayfadaki çizgili tabloların hücreleri"""
    import cv2

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12)
    H, W = ink.shape
    n = max(H, W) // 40
    lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (n, 1)))
    lines |= cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, n)))
    lines = cv2.dilate(lines, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
    shapes, tree = cv2.findContours(lines, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    tables: dict[int, list[Rect]] = {}
    for i, c in enumerate(shapes):
        parent = tree[0][i][3]
        x, y, w, h = cv2.boundingRect(c)
        if parent >= 0 and w > W * 0.03 and h > H * 0.008 and cv2.contourArea(c) > 0.7 * w * h:
            tables.setdefault(parent, []).append((float(x), float(y), float(x + w), float(y + h)))
    out = []
    for cells in tables.values():
        rows: list[list[Rect]] = []
        for c in sorted(cells, key=lambda c: c[1]):
            if rows and c[1] - rows[-1][0][1] < 0.5 * min(c[3] - c[1], rows[-1][0][3] - rows[-1][0][1]):
                rows[-1].append(c)
            else:
                rows.append([c])
        if len(rows) >= 2 and sum(len(r) >= 2 for r in rows) >= 2:
            out.append([sorted(r) for r in rows])
    return out


def read(image) -> list[tuple[str, Rect, Rect, float, bool]]:
    return page(image)[0]


def page(image) -> tuple[list[tuple[str, Rect, Rect, float, bool]], list]:
    """Kelimeler: (metin, düzeltilmiş konum, özgün görüntüdeki konum, güven, True). Yanında çizgili tablolar."""
    import cv2
    import numpy as np

    work, M = _prepare(np.asarray(image.convert("RGB")))
    result = get()(work[:, :, ::-1].copy(), return_word_box=True)
    inv = cv2.invertAffineTransform(M)
    words: list[tuple[str, float, object]] = []

    def walk(x):
        if isinstance(x, (list, tuple)):
            if len(x) >= 3 and isinstance(x[0], str) and isinstance(x[1], (int, float)):
                words.append((x[0], float(x[1]), x[2]))
            else:
                for y in x:
                    walk(y)

    walk(getattr(result, "word_results", None))
    out = []
    for text, conf, poly in words:
        if not text.strip():
            continue
        pts = np.asarray(poly, float).reshape(-1, 2)
        view = (*pts.min(0), *pts.max(0))
        corners = np.array([[view[0], view[1], 1], [view[2], view[1], 1], [view[0], view[3], 1], [view[2], view[3], 1]]) @ inv.T
        out.append((text.strip(), tuple(map(float, view)), tuple(map(float, (*corners.min(0), *corners.max(0)))), conf, True))
    return out, _grid(work)
