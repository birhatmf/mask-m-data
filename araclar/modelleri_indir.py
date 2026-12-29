"""İngilizce ad tanıma modelini indirir ve SHA-256 ile doğrular. Yalnızca standart kütüphane kullanır.

python araclar/modelleri_indir.py              # models/ner-en altına indirir
python araclar/modelleri_indir.py --hedef yol  # başka bir klasöre indirir

Türkçe model (models/ner/) bu betikle indirilmez; README'deki "Türkçe model" bölümüne bakın.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co/Project-Bastion/english-pii-detector/resolve/main/"
# (uzak yol, yerel ad, SHA-256 veya None)
FILES = [
    ("onnx/model_quantized.onnx", "model_quantized.onnx", "3181007de5facddfdf5469022479d463f3b1b3c7be9ac29baedf6ff88b95d857"),
    ("tokenizer.json", "tokenizer.json", None),
    ("config.json", "config.json", None),
]
ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def indir(url: str, dest: Path) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"  indiriliyor: {dest.name}", flush=True)
    with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r    {done * 100 // total:3d}%", end="", flush=True)
    print()
    part.replace(dest)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hedef", type=Path, default=ROOT / "models" / "ner-en")
    a = ap.parse_args()
    a.hedef.mkdir(parents=True, exist_ok=True)
    for uzak, ad, beklenen in FILES:
        dest = a.hedef / ad
        if dest.is_file() and (beklenen is None or sha256(dest) == beklenen):
            print(f"  zaten var, tamam: {ad}")
            continue
        try:
            indir(BASE + uzak, dest)
        except OSError as exc:
            print(f"Hata: {ad} indirilemedi ({exc}). İnternet bağlantınızı kontrol edip yeniden deneyin.", file=sys.stderr)
            return 1
        if beklenen and sha256(dest) != beklenen:
            dest.unlink()
            print(f"Hata: {ad} bozuk indi (özet tutmadı). Dosya silindi, yeniden deneyin.", file=sys.stderr)
            return 1
    print(f"Tamam: İngilizce model {a.hedef} içinde.")
    tr = ROOT / "models" / "ner"
    if not any(tr.glob("*.onnx")):
        print("Not: Türkçe model (models/ner) bulunamadı. README'deki \"Türkçe model\" bölümüne bakın.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
