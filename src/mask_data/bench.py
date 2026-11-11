"""OCR doğruluk ölçümü: dijital PDF'in metin katmanını referans al.

`mask-data-bench` komutunun gövdesi. Taranmış (metin katmanı olmayan) sayfalar
ölçülemez; atlanır. `--degrade` ile dijital sayfa yapay olarak bozulup
"taranmış gibi" ölçüm yapılır (Faz 0).
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pymupdf

from . import ocr
from .core import detect, distinctive_value, normalize
from .metrics import char_recall, evaluate, line_set_cer, soft_cer, token_f1

MIN_NATIVE_CHARS = 40
DEGRADATIONS = ("clean", "skew7", "skew-7", "blur", "contrast", "downscale", "jpeg")


def degrade(image, name: str):
    """Sayfayı yapay olarak bozar; deterministik."""
    from PIL import Image, ImageEnhance, ImageFilter

    if name == "clean":
        return image
    if name.startswith("skew"):
        return image.rotate(float(name[4:]), resample=Image.BICUBIC, fillcolor=255)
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
        return Image.open(buffer).convert("L")
    raise ValueError(f"bilinmeyen bozulma: {name}")


def _pii_recall(native: str, hypothesis: str) -> float:
    """Referanstaki ayırt edici PII değerlerinin OCR çıktısında kalan oranı."""
    targets = [item for item in detect(native) if distinctive_value(item)]
    if not targets:
        return 1.0
    haystack = normalize(hypothesis)
    hits = sum(
        1
        for item in targets
        if re.search(
            r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(item.value).split()) + r"(?!\w)",
            haystack,
            re.IGNORECASE,
        )
    )
    return hits / len(targets)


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
                "order_free_cer": round(line_set_cer(native, text), 4),
                "tr_cer": round(m.tr_cer, 4),
                "top_confusions": [[a, b, n] for (a, b), n in m.confusion[:10]],
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mask-data-bench",
        description="Dijital PDF'in metin katmanına karşı OCR doğruluğunu ölçer.",
    )
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json", type=Path, help="Ölçümleri JSON dosyasına yaz")
    parser.add_argument("--min-chars", type=int, default=MIN_NATIVE_CHARS)
    parser.add_argument(
        "--degrade",
        default="clean",
        help="Virgülle ayrılmış bozulmalar: clean,skew7,skew-7,blur,contrast,downscale,jpeg",
    )
    args = parser.parse_args(argv)

    if not ocr.available():
        print("error: OCR gerekli; 'pip install -e .[ocr]' kurun.", file=sys.stderr)
        return 2

    degradations = [item.strip() for item in args.degrade.split(",") if item.strip()]
    report: list[dict] = []
    for path in args.paths:
        with pymupdf.open(path) as doc:
            for page in doc:
                for row in _bench_page(page, degradations, args.min_chars):
                    row["source"] = path.name
                    report.append(row)
                    print(
                        f"  {path.name} s.{row['page']} [{row['degradation']}]: "
                        f"CER {row['cer']:6.1%} | soft {row['soft_cer']:6.1%} | "
                        f"tokenF1 {row['token_f1']:6.1%} | charRec {row['char_recall']:6.1%} | "
                        f"PII {row['pii_recall']:6.1%}"
                    )

    if not report:
        print("Ölçülecek dijital sayfa bulunamadı.")
        return 1

    ordered = list(dict.fromkeys(row["degradation"] for row in report))
    for name in ordered:
        subset = [row for row in report if row["degradation"] == name]
        avg = {
            key: sum(row[key] for row in subset) / len(subset)
            for key in ("cer", "soft_cer", "token_f1", "char_recall", "pii_recall", "order_free_cer", "tr_cer")
        }
        print(
            f"\nORTALAMA [{name}] ({len(subset)} sayfa): CER {avg['cer']:.1%} | soft {avg['soft_cer']:.1%} | "
            f"tokenF1 {avg['token_f1']:.1%} | charRec {avg['char_recall']:.1%} | PII {avg['pii_recall']:.1%}"
        )

    confusions: Counter[tuple[str, str]] = Counter()
    for row in report:
        for a, b, n in row["top_confusions"]:
            confusions[(a, b)] += n
    top = confusions.most_common(10)
    if top:
        print("EN SIK KARIŞAN ÇİFTLER: " + ", ".join(f"{a}->{b} ({n})" for (a, b), n in top))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
