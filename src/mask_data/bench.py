"""OCR doğruluk ölçümü: dijital PDF'in metin katmanını referans al.

`mask-data-bench` komutunun gövdesi. Taranmış (metin katmanı olmayan) sayfalar
ölçülemez; atlanır.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import pymupdf

from . import ocr
from .metrics import char_recall, evaluate, line_set_cer, soft_cer, token_f1

MIN_NATIVE_CHARS = 40


def _bench_page(page: pymupdf.Page) -> dict | None:
    native = page.get_text("text")
    if len(native.strip()) < MIN_NATIVE_CHARS:
        return None
    text, _boxes = ocr.page_boxes(page)
    m = evaluate(native, text)
    _precision, _recall, f1 = token_f1(native, text)
    return {
        "page": page.number + 1,
        "cer": round(m.cer, 4),
        "soft_cer": round(soft_cer(native, text), 4),
        "token_f1": round(f1, 4),
        "char_recall": round(char_recall(native, text), 4),
        "order_free_cer": round(line_set_cer(native, text), 4),
        "tr_cer": round(m.tr_cer, 4),
        "top_confusions": [list(item) for item in m.confusion[:10]],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mask-data-bench",
        description="Dijital PDF'in metin katmanına karşı OCR doğruluğunu ölçer.",
    )
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json", type=Path, help="Ölçümleri JSON dosyasına yaz")
    parser.add_argument("--min-chars", type=int, default=MIN_NATIVE_CHARS)
    args = parser.parse_args(argv)

    if not ocr.available():
        print("error: OCR gerekli; 'pip install -e .[ocr]' kurun.", file=sys.stderr)
        return 2

    report: list[dict] = []
    for path in args.paths:
        with pymupdf.open(path) as doc:
            for page in doc:
                row = _bench_page(page)
                if row is None:
                    continue
                row["source"] = path.name
                report.append(row)
                print(
                    f"  {path.name} s.{row['page']}: CER {row['cer']:6.1%} | "
                    f"soft {row['soft_cer']:6.1%} | tokenF1 {row['token_f1']:6.1%} | "
                    f"charRec {row['char_recall']:6.1%}"
                )

    if not report:
        print("Ölçülecek dijital sayfa bulunamadı.")
        return 1

    avg = {key: sum(row[key] for row in report) / len(report) for key in ("cer", "soft_cer", "token_f1", "char_recall", "order_free_cer", "tr_cer")}
    print(
        f"\nORTALAMA ({len(report)} sayfa): CER {avg['cer']:.1%} | soft {avg['soft_cer']:.1%} | "
        f"tokenF1 {avg['token_f1']:.1%} | charRec {avg['char_recall']:.1%}"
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
