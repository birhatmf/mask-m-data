"""Leakage benchmark against pdf-deid-dataset-main ground truth.

Run: .venv/bin/python tests/benchmark_pdf_deid.py [easy|medium|hard]
Measures how many ground-truth PHI values still appear in the masked output text.
Recall is the primary safety metric; precision is not scored (no labeled spans).
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mask_data.pdf import _extract, mask_pdf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "pdf-deid-dataset-main"
LEVELS = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}


def _normalize(value: str) -> str:
    value = value.lower().replace("-year-old", "")
    return re.sub(r"\s+", "", value)


def main(level: str) -> int:
    folder = LEVELS[level]
    ground_truth = json.loads((DATASET / f"Mapping/all_phi/pdf_deid_gts_{level}.json").read_text(encoding="utf-8"))
    total = leaked = 0
    started = time.time()
    for name, values in sorted(ground_truth.items()):
        source = DATASET / "PDF_Original" / folder / name
        if not source.is_file():
            continue
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "masked.pdf"
            try:
                mask_pdf(source, output)
                with __import__("pymupdf").open(output) as document:
                    text, _ = _extract(document)
            except Exception as error:  # noqa: BLE001
                print(f"{name}: ERROR {error}")
                continue
        haystack = _normalize(text)
        missing = [value for value in values if _normalize(value) and _normalize(value) in haystack]
        total += len(values)
        leaked += len(missing)
        print(f"{name}: gt={len(values)} leaked={len(missing)}")
    recall = 1 - leaked / total if total else 0.0
    print(f"\n{level}: gt={total} leaked={leaked} removal_recall={recall:.4f} ({time.time() - started:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "easy"))
