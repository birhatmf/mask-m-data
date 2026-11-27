#!/usr/bin/env python3
"""Mask Data çevrimdışı ONNX model hazırlama betiği.

Kullanım:
  python scripts/prepare_models.py --ner quantized    # MIT lisanslı hazır INT8 ONNX (akdeniz27)
  python scripts/prepare_models.py --ner kvkk         # Apache 2.0 ersanbil/kvkk-pii-ner -> INT8 ONNX export
  python scripts/prepare_models.py --ocr              # RapidOCR PP-OCRv4/v5 Latin ağırlıklarını hazırla
  python scripts/prepare_models.py --all              # Hem NER hem OCR

Not: Bu betik yalnızca geliştirme veya CI/paketleme zamanında çalıştırılır;
uygulamanın kendisi çalışma zamanında asla ağa bağlanmaz.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.request
from pathlib import Path

DEFAULT_OUT = Path.home() / ".mask-data" / "models"

AKDENIZ_REPO = "https://huggingface.co/akdeniz27/bert-base-turkish-cased-ner-quantized/resolve/main"
AKDENIZ_FILES = (
    ("model_quantized.onnx", "model_quantized.onnx"),
    ("tokenizer.json", "tokenizer.json"),
    ("config.json", "config.json"),
)


def _download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    print(f"İndiriliyor: {url} -> {target}")
    req = urllib.request.Request(url, headers={"User-Agent": "mask-data-model-prep/1.0"})
    with urllib.request.urlopen(req, timeout=180) as response, tmp.open("wb") as out:
        shutil.copyfileobj(response, out)
    tmp.replace(target)
    size_mb = target.stat().st_size / (1024 * 1024)
    print(f"Tamamlandı: {target.name} ({size_mb:.1f} MB)")


def prepare_ner_quantized(out_dir: Path) -> Path:
    """Hazır MIT lisanslı INT8 ONNX Türkçe NER modelini indirir (torch gerekmez)."""
    ner_dir = out_dir / "ner"
    ner_dir.mkdir(parents=True, exist_ok=True)
    for remote_name, local_name in AKDENIZ_FILES:
        dest = ner_dir / local_name
        if not dest.is_file():
            _download(f"{AKDENIZ_REPO}/{remote_name}", dest)
        else:
            print(f"Mevcut, atlanıyor: {dest}")
    # config.json doğrula
    cfg = json.loads((ner_dir / "config.json").read_text(encoding="utf-8"))
    print(f"NER model hazır: {ner_dir} (etiketler: {list(cfg.get('id2label', {}).values())})")
    return ner_dir


def prepare_ner_kvkk(out_dir: Path) -> Path:
    """ersanbil/kvkk-pii-ner (Apache 2.0) modelini INT8 ONNX olarak dışa aktarır.

    Not: Bu seçenek geliştirme makinesinde `optimum[onnxruntime]` + `torch` gerektirir;
    çıktı olan `model_int8.onnx` çalışma zamanında `torch` olmadan çalışır.
    """
    try:
        from optimum.onnxruntime import ORTModelForTokenClassification, ORTQuantizer
        from optimum.onnxruntime.configuration import AutoQuantizationConfig
        from transformers import AutoTokenizer
    except ImportError as exc:
        raise SystemExit(
            "KVKK modeli export için 'pip install optimum[onnxruntime] transformers torch' gerekir.\n"
            "PyTorch kurmadan hazır INT8 ONNX için '--ner quantized' kullanabilirsiniz."
        ) from exc

    model_id = "ersanbil/kvkk-pii-ner"
    ner_dir = out_dir / "ner"
    tmp_fp32 = out_dir / "_tmp_kvkk_fp32"
    ner_dir.mkdir(parents=True, exist_ok=True)
    tmp_fp32.mkdir(parents=True, exist_ok=True)

    print(f"Export ediliyor: {model_id} -> {tmp_fp32}")
    ort_model = ORTModelForTokenClassification.from_pretrained(model_id, export=True)
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    ort_model.save_pretrained(tmp_fp32)
    tokenizer.save_pretrained(ner_dir)
    shutil.copy2(tmp_fp32 / "config.json", ner_dir / "config.json")

    print("INT8 dinamik kuantizasyon uygulanıyor...")
    quantizer = ORTQuantizer.from_pretrained(tmp_fp32)
    qconfig = AutoQuantizationConfig.avx2(is_static=False, per_channel=False)
    quantizer.quantize(save_dir=ner_dir, quantization_config=qconfig)
    # Standart adlandırma
    for candidate in ner_dir.glob("*quantized*.onnx"):
        target = ner_dir / "model_int8.onnx"
        if candidate != target:
            candidate.replace(target)
        break
    shutil.rmtree(tmp_fp32, ignore_errors=True)
    print(f"KVKK INT8 ONNX hazır: {ner_dir}")
    return ner_dir


def prepare_ocr_rapidocr(out_dir: Path) -> Path:
    """RapidOCR Latin (Türkçe destekli) ONNX ağırlıklarını indirir/önbellekler."""
    ocr_dir = out_dir / "ocr"
    ocr_dir.mkdir(parents=True, exist_ok=True)
    try:
        from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR
    except ImportError as exc:
        raise SystemExit("RapidOCR kurulu değil: 'pip install rapidocr onnxruntime'") from exc

    print("RapidOCR PP-OCRv4/v5 Latin modelleri hazırlanıyor...")
    engine = RapidOCR(
        params={
            "Det.engine_type": EngineType.ONNXRUNTIME,
            "Cls.engine_type": EngineType.ONNXRUNTIME,
            "Rec.engine_type": EngineType.ONNXRUNTIME,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
            "Rec.lang_type": LangRec.LATIN,
        }
    )
    # RapidOCR'ın indirdiği model yollarını yerel ocr_dir'e kopyala (tam çevrimdışı bundle için)
    copied = 0
    for attr in ("text_det", "text_cls", "text_rec"):
        sub = getattr(engine, attr, None)
        session = getattr(sub, "session", None)
        model_path = getattr(session, "model_path", None) or getattr(sub, "model_path", None)
        if model_path and Path(model_path).is_file():
            src = Path(model_path)
            dst_name = {"text_det": "det.onnx", "text_cls": "cls.onnx", "text_rec": "rec_latin.onnx"}[attr]
            shutil.copy2(src, ocr_dir / dst_name)
            copied += 1
        dict_path = getattr(sub, "rec_keys_path", None) or getattr(sub, "character_dict_path", None)
        if dict_path and Path(dict_path).is_file():
            shutil.copy2(Path(dict_path), ocr_dir / "latin_dict.txt")
    print(f"OCR modelleri hazır ({copied} dosya kopyalandı): {ocr_dir}")
    return ocr_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mask Data çevrimdışı ONNX modellerini hazırlar.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Hedef models dizini")
    parser.add_argument("--ner", choices=("quantized", "kvkk"), help="Türkçe PII NER modelini hazırla")
    parser.add_argument("--ocr", action="store_true", help="RapidOCR Latin ONNX modellerini hazırla")
    parser.add_argument("--all", action="store_true", help="Varsayılan NER (quantized) + OCR modellerini hazırla")
    args = parser.parse_args(argv)

    if not (args.ner or args.ocr or args.all):
        parser.print_help()
        return 1

    if args.all or args.ner == "quantized":
        prepare_ner_quantized(args.out)
    elif args.ner == "kvkk":
        prepare_ner_kvkk(args.out)

    if args.all or args.ocr:
        prepare_ocr_rapidocr(args.out)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
