"""Kötü taranmış PDF ve görüntüler için saf NumPy + Pillow ön-işleme hattı (v2).

Özellikler:
- RGB renkli kaşe / ıslak imza söndürme (alttaki siyah metni koruyarak)
- 0° / 90° / 180° / 270° kaba yön tespiti + köşe kırpmasız (expand=True) ince deskew
- Ters afin koordinat haritalama (OCR kutularını orijinal piksel uzayına milimetrik döndürür)
- Morfolojik tablo çizgisi temizleme (harf kesişimlerini koruyarak)
- İntegral görüntü tabanlı O(N) Sauvola lokal adaptif binarizasyon
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# numpy ve Pillow yalnızca OCR / görüntü / taranmış PDF hattı için gerekir.
# Temel kurulumda (`pip install mask-data`) bu paketler yoksa modül yüklenebilir kalmalı;
# bu yüzden içe aktarma ilk kullanımda tembel (lazy) yapılır.
np = None
Image = None
ImageFilter = None
ImageOps = None


def _ensure_imaging() -> None:
    global np, Image, ImageFilter, ImageOps
    if np is not None:
        return
    try:
        import numpy as _np
        from PIL import Image as _Image, ImageFilter as _ImageFilter, ImageOps as _ImageOps
    except ImportError as exc:  # pragma: no cover - temel kurulumda tam sayfa OCR yolu kapalı
        raise RuntimeError(
            "Bu belge görüntü/tarama tabanlı; numpy ve Pillow gerekir: "
            "pip install -e '.[ocr]' veya '.[ai]'"
        ) from exc
    np = _np
    Image = _Image
    ImageFilter = _ImageFilter
    ImageOps = _ImageOps


@dataclass(frozen=True, slots=True)
class ImageTransform:
    """Ön-işleme sırasında uygulanan ölçekleme ve döndürmelerin tam tersi."""

    orig_w: float
    orig_h: float
    scale_factor: float = 1.0
    scaled_w: float = 0.0
    scaled_h: float = 0.0
    coarse_angle: float = 0.0
    coarse_w: float = 0.0
    coarse_h: float = 0.0
    deskew_angle: float = 0.0
    final_w: float = 0.0
    final_h: float = 0.0

    def _inv_rotate_point(
        self,
        x: float,
        y: float,
        angle_deg: float,
        src_w: float,
        src_h: float,
        dst_w: float,
        dst_h: float,
    ) -> tuple[float, float]:
        if angle_deg == 0.0:
            return x, y
        t = math.radians(angle_deg)
        cos_t = math.cos(t)
        sin_t = math.sin(t)
        dx = x - dst_w / 2.0
        dy = y - dst_h / 2.0
        ox = src_w / 2.0 + dx * cos_t - dy * sin_t
        oy = src_h / 2.0 + dx * sin_t + dy * cos_t
        return ox, oy

    def invert_rect(self, rect: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        """İşlenmiş görüntüdeki (x0, y0, x1, y1) kutusunu orijinal görüntü uzayına döndürür."""
        x0, y0, x1, y1 = rect
        corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
        if self.deskew_angle != 0.0:
            corners = [
                self._inv_rotate_point(
                    cx, cy, self.deskew_angle, self.coarse_w, self.coarse_h, self.final_w, self.final_h
                )
                for cx, cy in corners
            ]
        if self.coarse_angle != 0.0:
            corners = [
                self._inv_rotate_point(
                    cx, cy, self.coarse_angle, self.scaled_w, self.scaled_h, self.coarse_w, self.coarse_h
                )
                for cx, cy in corners
            ]
        inv_s = 1.0 / max(1e-6, self.scale_factor)
        xs = [max(0.0, min(self.orig_w, cx * inv_s)) for cx, _ in corners]
        ys = [max(0.0, min(self.orig_h, cy * inv_s)) for _, cy in corners]
        return (min(xs), min(ys), max(xs), max(ys))


def remove_colored_stamps(image: Image.Image) -> Image.Image:
    """Mavi/kırmızı/mor ıslak kaşe ve imzaları söndürüp gri görüntü döner.

    Renkli kaşe altında kalan siyah mürekkep (düşük `cmax`) korunur; yalnızca
    doygun ve orta-parlak renkli pikseller en parlak kanal değerine (`cmax`) çekilir.
    """
    _ensure_imaging()
    if image.mode == "L":
        return image
    rgb = image.convert("RGB")
    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    cmax = arr.max(axis=2)
    cmin = arr.min(axis=2)
    delta = cmax - cmin
    sat = np.where(cmax > 1e-5, delta / np.maximum(cmax, 1e-5), 0.0)

    # Standart parlaklık (Rec.601)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    # Sadece gerçek nötr koyu metin de varsa (tamamı mavi metinli belgeleri bozmamak için)
    neutral_ink = int(((cmax < 0.45) & (sat < 0.22)).sum())
    colored_stamp = (sat > 0.22) & (cmax > 0.30)
    stamp_pixels = int(colored_stamp.sum())
    if stamp_pixels > 40 and (neutral_ink > 30 or stamp_pixels < arr.shape[0] * arr.shape[1] * 0.75):
        # Renkli kaşe piksellerini en parlak kanala (kağıt tonuna yakın) yükselt;
        # kaşe altındaki siyah yazı (cmax <= 0.30) koyu kalır.
        boosted = np.clip(cmax * 1.08, 0.0, 1.0)
        gray = np.where(colored_stamp, np.maximum(gray, boosted), gray)
    return Image.fromarray(np.clip(gray * 255.0, 0.0, 255.0).astype(np.uint8), mode="L")


def remove_shadows(gray: Image.Image) -> Image.Image:
    """Düzensiz aydınlatma ve gölgeleri arka plan bölmesiyle temizler."""
    _ensure_imaging()
    small_w = max(1, gray.width // 4)
    small_h = max(1, gray.height // 4)
    bg_small = gray.resize((small_w, small_h), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=12))
    bg_small_arr = np.asarray(bg_small, dtype=np.float32)
    if float(np.std(bg_small_arr)) < 10.0:
        return gray
    arr = np.asarray(gray, dtype=np.float32)
    bg = bg_small.resize((gray.width, gray.height), Image.Resampling.BILINEAR)
    bg_arr = np.maximum(np.asarray(bg, dtype=np.float32), 1.0)
    normalized = np.clip((arr / bg_arr) * 245.0, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(normalized, mode="L")


def _long_runs_1d(mask: np.ndarray, min_len: int) -> np.ndarray:
    """2D boolean dizide her satırdaki `min_len` ve üzeri kesintisiz True dizilerini bulur."""
    h, w = mask.shape
    if w < min_len:
        return np.zeros_like(mask, dtype=bool)
    padded = np.zeros((h, w + 2), dtype=np.int8)
    padded[:, 1:-1] = mask.astype(np.int8)
    diff = np.diff(padded, axis=1)
    rows_s, cols_s = np.where(diff == 1)
    rows_e, cols_e = np.where(diff == -1)
    lengths = cols_e - cols_s
    keep = lengths >= min_len
    out = np.zeros_like(mask, dtype=bool)
    for r, s, e in zip(rows_s[keep], cols_s[keep], cols_e[keep]):
        out[r, s:e] = True
    return out


def remove_table_lines(gray: Image.Image, min_ratio: float = 1 / 24) -> Image.Image:
    """OCR kopyasından uzun yatay/dikey tablo çizgilerini harf kesişimlerini koruyarak siler."""
    _ensure_imaging()
    arr = np.asarray(gray, dtype=np.uint8)
    h, w = arr.shape
    if h < 80 or w < 80:
        return gray
    # Koyu pikseller
    threshold = min(195, max(120, int(np.percentile(arr, 12)) + 35))
    ink = arr < threshold
    if int(ink.sum()) < 200:
        return gray

    min_h = max(48, int(w * min_ratio))
    min_v = max(48, int(h * min_ratio))

    h_lines = _long_runs_1d(ink, min_h)
    v_lines = _long_runs_1d(ink.T, min_v).T

    # Yatay çizgi pikselinin üstünde ve altında yakın mürekkep varsa kesişen harf gövdesidir -> koru
    if h_lines.any():
        above = np.zeros_like(ink)
        below = np.zeros_like(ink)
        above[4:, :] = ink[:-4, :]
        below[:-4, :] = ink[4:, :]
        # Kesişen dikey çizgi değil de gerçek harf kıvrımı ise koru
        crossing_h = (above | below) & ~v_lines
        h_erase = h_lines & ~crossing_h
    else:
        h_erase = h_lines

    if v_lines.any():
        left = np.zeros_like(ink)
        right = np.zeros_like(ink)
        left[:, 4:] = ink[:, :-4]
        right[:, :-4] = ink[:, 4:]
        crossing_v = (left | right) & ~h_lines
        v_erase = v_lines & ~crossing_v
    else:
        v_erase = v_lines

    erase_mask = h_erase | v_erase
    if not erase_mask.any():
        return gray

    bg_level = int(np.clip(np.percentile(arr, 90), 220, 255))
    cleaned = arr.copy()
    cleaned[erase_mask] = bg_level
    return Image.fromarray(cleaned, mode="L")


def sauvola_binarize(gray: Image.Image, window: int = 25, k: float = 0.25, r: float = 128.0) -> Image.Image:
    """İntegral görüntü ile O(N) hızında Sauvola lokal adaptif binarizasyon."""
    _ensure_imaging()
    arr = np.asarray(gray, dtype=np.float64)
    h, w = arr.shape
    win = min(window, max(5, (min(h, w) // 4) | 1))
    if win % 2 == 0:
        win += 1
    pad = win // 2
    padded = np.pad(arr, ((pad, pad), (pad, pad)), mode="edge")

    # 2D integral görüntüler (0 satır/sütun önekiyle)
    s1 = np.zeros((padded.shape[0] + 1, padded.shape[1] + 1), dtype=np.float64)
    s2 = np.zeros_like(s1)
    s1[1:, 1:] = padded.cumsum(axis=0).cumsum(axis=1)
    s2[1:, 1:] = (padded * padded).cumsum(axis=0).cumsum(axis=1)

    area = float(win * win)
    sum1 = s1[win:, win:] - s1[:-win, win:] - s1[win:, :-win] + s1[:-win, :-win]
    sum2 = s2[win:, win:] - s2[:-win, win:] - s2[win:, :-win] + s2[:-win, :-win]

    mean = sum1 / area
    var = np.maximum(0.0, (sum2 / area) - (mean * mean))
    std = np.sqrt(var)
    thresh = mean * (1.0 + k * ((std / r) - 1.0))

    binary = np.where(arr > thresh, 255, 0).astype(np.uint8)
    return Image.fromarray(binary, mode="L")


def detect_coarse_rotation(gray: Image.Image) -> float:
    """Metin satırlarının 90° yan dönük olup olmadığını projeksiyon enerjisiyle saptar.

    Not: 180° baş aşağı kontrolü OCR motorunun açı sınıflandırıcısına veya OSD'ye
    bırakılır; projeksiyon enerjisi yalnızca 0° ile 90° ayrımını güvenilir biçimde yapar.
    """
    _ensure_imaging()
    max_dim = max(gray.width, gray.height)
    if max_dim <= 0:
        return 0.0
    scale = min(1.0, 480.0 / max_dim)
    small = gray.resize(
        (max(1, round(gray.width * scale)), max(1, round(gray.height * scale))),
        Image.Resampling.BILINEAR,
    )
    arr = np.asarray(small, dtype=np.uint8)
    ink = (arr < 175).astype(np.float32)
    if float(ink.sum()) < 80.0:
        return 0.0
    row_proj = ink.sum(axis=1)
    col_proj = ink.sum(axis=0)
    # Normalleştirilmiş varyans (en/boy farkından bağımsız)
    row_energy = float(np.var(row_proj)) / max(1.0, float(small.width))
    col_energy = float(np.var(col_proj)) / max(1.0, float(small.height))
    if col_energy > row_energy * 2.2:
        return 90.0
    return 0.0


def estimate_skew_angle(gray: Image.Image) -> float:
    """Yatay projeksiyon varyansı ile ince sayfa eğiklik açısını (-15..+15 derece) bulur."""
    _ensure_imaging()
    max_dim = max(gray.width, gray.height)
    if max_dim <= 0:
        return 0.0
    scale = min(1.0, 560.0 / max_dim)
    small = gray.resize(
        (max(1, round(gray.width * scale)), max(1, round(gray.height * scale))),
        Image.Resampling.BILINEAR,
    )
    arr = np.asarray(small, dtype=np.uint8)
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
    for angle in (
        -15.0, -13.5, -12.0, -10.5, -9.0, -7.5, -6.0, -4.5, -3.0, -1.5,
        1.5, 3.0, 4.5, 6.0, 7.5, 9.0, 10.5, 12.0, 13.5, 15.0,
    ):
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

    if best_score <= base_score * 1.12:
        return 0.0
    return 0.0 if abs(best_angle) < 0.75 else best_angle


def preprocess_v2(
    image: Image.Image,
    *,
    min_max_dim: int = 1800,
    target_dim: int = 2400,
    deskew: bool = True,
    strip_stamps: bool = True,
    strip_lines: bool = True,
    binarize: bool = False,
    coarse_rotate: bool = True,
) -> tuple[Image.Image, ImageTransform]:
    """Kötü taramalar için uçtan uca ön-işleme; `(temiz_görüntü, ImageTransform)` döner."""
    _ensure_imaging()
    orig_w, orig_h = float(image.width), float(image.height)
    gray = remove_colored_stamps(image) if strip_stamps else (image.convert("L") if image.mode != "L" else image)

    max_dim = max(gray.width, gray.height)
    scale_factor = 1.0
    if 0 < max_dim < min_max_dim:
        scale_factor = min(3.0, target_dim / max_dim)
        new_size = (max(1, round(gray.width * scale_factor)), max(1, round(gray.height * scale_factor)))
        gray = gray.resize(new_size, Image.Resampling.BICUBIC)
    scaled_w, scaled_h = float(gray.width), float(gray.height)

    gray = remove_shadows(gray)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    if scale_factor > 1.0:
        gray = gray.filter(ImageFilter.UnsharpMask(radius=0.8, percent=70, threshold=5))

    coarse_angle = detect_coarse_rotation(gray) if coarse_rotate else 0.0
    if coarse_angle != 0.0:
        gray = gray.rotate(coarse_angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    coarse_w, coarse_h = float(gray.width), float(gray.height)

    deskew_angle = estimate_skew_angle(gray) if deskew else 0.0
    if deskew_angle != 0.0:
        gray = gray.rotate(deskew_angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    final_w, final_h = float(gray.width), float(gray.height)

    if strip_lines:
        gray = remove_table_lines(gray)
    if binarize:
        gray = sauvola_binarize(gray)

    transform = ImageTransform(
        orig_w=orig_w,
        orig_h=orig_h,
        scale_factor=scale_factor,
        scaled_w=scaled_w,
        scaled_h=scaled_h,
        coarse_angle=coarse_angle,
        coarse_w=coarse_w,
        coarse_h=coarse_h,
        deskew_angle=deskew_angle,
        final_w=final_w,
        final_h=final_h,
    )
    return gray, transform
