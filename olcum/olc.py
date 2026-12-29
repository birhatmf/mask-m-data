"""Yakalama ve klinik zarar ölçümü. Eşik altına düşerse 1 ile çıkar.

python olcum/olc.py [set.json]
Set biçimi: [{"text": "...", "spans": [[başla, bitir, "PERSON" | ... | "KEEP"]]}]
KEEP: maskelenmemesi gereken klinik ifade.
"""
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from maskdata.detect import detect
from maskdata.model import Doc

MIN_RECALL, MAX_HARM = 0.95, 0.02
TITLE = re.compile(r"(?:(?:Prof|Uzm|Doç|Op|Dr|Yrd)\.\s*)+")


def main() -> int:
    data = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "olcum" / "sentetik.json").read_text(encoding="utf-8"))
    total, hit, missed, harm, keep, warned = Counter(), Counter(), Counter(), Counter(), 0, 0
    detect(Doc(data[0]["text"]))
    t = time.perf_counter()
    for item in data:
        text, found = item["text"], detect(Doc(item["text"]))
        mask = bytearray(len(text))
        for s in found.spans:
            mask[s.start:s.end] = b"\1" * (s.end - s.start)
        for a, b, kind in item["spans"]:
            if kind == "PERSON" and (m := TITLE.match(text[a:b])):
                a += m.end()
            idx = [i for i in range(a, b) if text[i].isalnum()]
            n = sum(mask[i] for i in idx)
            if kind == "KEEP":
                keep += 1
                harm[text[a:b]] += n > 0
            else:
                total[kind] += 1
                hit[kind] += n == len(idx)
                if n < len(idx):
                    missed[text[a:b]] += 1
                    warned += any(s.start < b and a < s.end for s in found.suspects)
    ms = (time.perf_counter() - t) / len(data) * 1000
    recall, hurt = sum(hit.values()) / sum(total.values()), sum(harm.values()) / max(1, keep)
    print(f"yakalama {recall:.1%}   klinik zarar {hurt:.1%}   belge başına {ms:.0f} ms")
    for k in total:
        print(f"  {k:8s} {hit[k]}/{total[k]}")
    print(f"kaçan {sum(missed.values())}, bunların {warned} tanesi 'bakın' listesinde. Örnek: {[k for k, _ in missed.most_common(6)]}")
    print("zarar gören:", [k for k, v in harm.most_common(6) if v])
    return 0 if recall >= MIN_RECALL and hurt <= MAX_HARM else 1


if __name__ == "__main__":
    raise SystemExit(main())
