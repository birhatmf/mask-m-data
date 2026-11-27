"""OCR ve PII doğruluk ölçümü: dijital PDF'in metin katmanını referans al.

`mask-data-bench` komutunun gövdesi. `--degrade` ile dijital sayfa yapay olarak
bozulur (kaşe, tablo çizgisi, silik faks, 90° döndürme, eğiklik, bulanıklık vb.)
ve hem OCR doğruluğu (CER/tokenF1) hem de PII Recall / Klinik Koruma ölçülür.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pymupdf

from . import ocr
from .core import detect, distinctive_value, mask_text, normalize
from .metrics import char_recall, evaluate, line_set_cer, soft_cer, token_f1

MIN_NATIVE_CHARS = 40
DEGRADATIONS = (
    "clean",
    "skew7",
    "skew-7",
    "blur",
    "contrast",
    "downscale",
    "jpeg",
    "stamp",
    "table_grid",
    "faded_fax",
)

CLINICAL_KEEP_TERMS = (
    "ALT", "AST", "WBC", "RBC", "HGB", "PLT", "CRP", "TSH", "Referans",
    "Bulgular", "Tanı", "Tani", "Normal", "Sonuç", "Sonuc", "U/L", "g/dL", "mg/dL",
)


def degrade(image, name: str):
    """Sayfayı yapay olarak bozar; deterministik."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    if name == "clean":
        return image
    if name.startswith("skew"):
        fill = (255, 255, 255) if image.mode == "RGB" else 255
        return image.rotate(float(name[4:]), resample=Image.BICUBIC, fillcolor=fill)
    if name == "rot90":
        return image.rotate(-90, expand=True)
    if name == "blur":
        return image.filter(ImageFilter.GaussianBlur(1.2))
    if name == "contrast":
        return ImageEnhance.Contrast(image).enhance(0.5)
    if name == "downscale":
        small = image.resize((max(1, image.width // 2), max(1, image.height // 2)), Image.BILINEAR)
        return small.resize(image.size, Image.BILINEAR)
    if name == "jpeg":
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=30)
        buffer.seek(0)
        return Image.open(buffer).convert(image.mode)
    if name == "stamp":
        rgb = image.convert("RGB").copy()
        overlay = Image.new("RGBA", rgb.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        w, h = rgb.size
        draw.ellipse((int(w * 0.12), int(h * 0.08), int(w * 0.55), int(h * 0.35)), outline=(25, 65, 210, 180), width=6)
        draw.rectangle((int(w * 0.16), int(h * 0.16), int(w * 0.50), int(h * 0.27)), fill=(210, 40, 40, 85))
        return Image.alpha_composite(rgb.convert("RGBA"), overlay).convert("RGB")
    if name == "table_grid":
        copy = image.copy()
        draw = ImageDraw.Draw(copy)
        w, h = copy.size
        line_color = (40, 40, 40) if copy.mode == "RGB" else 40
        for y in range(40, h, max(40, h // 12)):
            draw.line([(10, y), (w - 10, y)], fill=line_color, width=2)
        for x in range(40, w, max(60, w // 6)):
            draw.line([(x, 10), (x, h - 10)], fill=line_color, width=2)
        return copy
    if name == "faded_fax":
        gray = image.convert("L")
        faded = ImageEnhance.Contrast(gray).enhance(0.45)
        faded = ImageEnhance.Brightness(faded).enhance(1.12)
        arr = np.asarray(faded, dtype=np.int16)
        rng = np.random.default_rng(42)
        noise = rng.integers(-18, 19, size=arr.shape)
        # Yukarıdan aşağıya aydınlatma gölgesi
        gradient = np.linspace(0, -35, arr.shape[0], dtype=np.int16)[:, None]
        noisy = np.clip(arr + noise + gradient, 0, 255).astype(np.uint8)
        return Image.fromarray(noisy, mode="L")
    raise ValueError(f"bilinmeyen bozulma: {name}")


def _pii_recall(native: str, hypothesis: str) -> float:
    """Referanstaki ayırt edici PII değerlerinin OCR çıktısında yakalanan oranı."""
    targets = [item for item in detect(native) if distinctive_value(item)]
    if not targets:
        return 1.0
    hyp_findings = detect(hypothesis)
    haystack = normalize(hypothesis)
    hits = 0
    for item in targets:
        val_norm = normalize(item.value)
        present_in_text = bool(
            re.search(
                r"(?<!\w)" + r"\s+".join(re.escape(part) for part in val_norm.split()) + r"(?!\w)",
                haystack,
                re.IGNORECASE,
            )
        )
        present_in_detected = any(
            val_norm.casefold() in normalize(hf.value).casefold() or normalize(hf.value).casefold() in val_norm.casefold()
            for hf in hyp_findings
            if hf.kind == item.kind
        )
        if present_in_text or present_in_detected:
            hits += 1
    return hits / len(targets)


def clinical_preservation(text: str) -> float:
    """Metindeki klinik terimlerin maskeleme sonrasında korunma oranı (over-redaction ölçümü)."""
    present = [term for term in CLINICAL_KEEP_TERMS if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE)]
    if not present:
        return 1.0
    masked = mask_text(text)
    kept = sum(
        1 for term in present if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", masked, re.IGNORECASE)
    )
    return kept / len(present)


def _bench_page(page: pymupdf.Page, degradations: list[str], min_chars: int) -> list[dict]:
    native = page.get_text("text")
    if len(native.strip()) < min_chars:
        return []
    image, _scale = ocr.render_page(page)
    rows = []
    for name in degradations:
        text, _boxes = ocr.ocr_boxes(degrade(image, name))
        m = evaluate(native, text)
        _p, _r, f1 = token_f1(native, text)
        rows.append(
            {
                "page": page.number + 1,
                "degradation": name,
                "cer": round(m.cer, 4),
                "soft_cer": round(soft_cer(native, text), 4),
                "token_f1": round(f1, 4),
                "char_recall": round(char_recall(native, text), 4),
                "pii_recall": round(_pii_recall(native, text), 4),
                "clinical_preservation": round(clinical_preservation(text), 4),
                "order_free_cer": round(line_set_cer(native, text), 4),
                "tr_cer": round(m.tr_cer, 4),
                "top_confusions": [[a, b, n] for (a, b), n in m.confusion[:10]],
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mask-data-bench",
        description="Dijital PDF'in metin katmanına karşı OCR ve PII doğruluğunu ölçer.",
    )
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json", type=Path, help="Ölçümleri JSON dosyasına yaz")
    parser.add_argument("--min-chars", type=int, default=MIN_NATIVE_CHARS)
    parser.add_argument(
        "--degrade",
        default="clean",
        help="Virgülle ayrılmış bozulmalar: " + ",".join(DEGRADATIONS),
    )
    args = parser.parse_args(argv)

    if not ocr.available():
        print("error: OCR gerekli; 'pip install -e .[ai]' veya '[ocr]' kurun.", file=sys.stderr)
        return 2

    degradations = [item.strip() for item in args.degrade.split(",") if item.strip()]
    report_rows: list[dict] = []
    for path in args.paths:
        with pymupdf.open(path) as doc:
            for page in doc:
                for row in _bench_page(page, degradations, args.min_chars):
                    row["source"] = path.name
                    report_rows.append(row)
                    print(
                        f"  {path.name} s.{row['page']} [{row['degradation']}]: "
                        f"CER {row['cer']:6.1%} | soft {row['soft_cer']:6.1%} | "
                        f"tokenF1 {row['token_f1']:6.1%} | PII {row['pii_recall']:6.1%} | "
                        f"Klinik {row['clinical_preservation']:6.1%}"
                    )

    if not report_rows:
        print("Ölçülecek dijital sayfa bulunamadı.")
        return 1

    ordered = list(dict.fromkeys(row["degradation"] for row in report_rows))
    for name in ordered:
        subset = [row for row in report_rows if row["degradation"] == name]
        avg = {
            key: sum(row[key] for row in subset) / len(subset)
            for key in ("cer", "soft_cer", "token_f1", "char_recall", "pii_recall", "clinical_preservation", "order_free_cer", "tr_cer")
        }
        print(
            f"\nORTALAMA [{name}] ({len(subset)} sayfa): CER {avg['cer']:.1%} | soft {avg['soft_cer']:.1%} | "
            f"tokenF1 {avg['token_f1']:.1%} | PII {avg['pii_recall']:.1%} | Klinik {avg['clinical_preservation']:.1%}"
        )

    confusions: Counter[tuple[str, str]] = Counter()
    for row in report_rows:
        for a, b, n in row["top_confusions"]:
            confusions[(a, b)] += n
    top = confusions.most_common(10)
    if top:
        print("EN SIK KARIŞAN ÇİFTLER: " + ", ".join(f"{a}->{b} ({n})" for (a, b), n in top))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report_rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
