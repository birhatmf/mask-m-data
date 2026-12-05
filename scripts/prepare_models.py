#!/usr/bin/env python3
"""Mask Data çevrimdışı ONNX model hazırlama betiği.

Kullanım:
  python scripts/prepare_models.py --ner modernbert   # ÖNERİLEN: Apache 2.0 hazır INT8 ONNX (143.5 MB, 25 KVKK sınıfı, torch gerekmez)
  python scripts/prepare_models.py --ner kvkk         # Apache 2.0 ersanbil/kvkk-pii-ner -> MatMul+Gather INT8 ONNX (~106 MB)
  python scripts/prepare_models.py --ner quantized    # Eski varsayılan: MIT lisanslı hazır INT8 ONNX (akdeniz27, 177 MB)
  python scripts/prepare_models.py --ocr              # RapidOCR PP-OCRv4/v5 Latin ağırlıklarını hazırla
  python scripts/prepare_models.py --all              # Varsayılan NER (modernbert) + OCR modellerini hazırla

Not: Bu betik yalnızca geliştirme veya CI/paketleme zamanında çalıştırılır;
uygulamanın kendisi çalışma zamanında asla ağa bağlanmaz.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import urllib.request
from pathlib import Path

DEFAULT_OUT = Path.home() / ".mask-data" / "models"

MODERNBERT_REPO = "https://huggingface.co/ytu-ce-cosmos/modernbert-tr-pii-ner/resolve/main"
MODERNBERT_FILES = (
    ("onnx/model_quantized.onnx", "model_int8.onnx"),
    ("tokenizer.json", "tokenizer.json"),
    ("config.json", "config.json"),
)

# Tedarik zinciri bütünlüğü: bilinen dosyaların beklenen SHA-256 özetleri.
# İndirme sonrası eşleşmezse dosya reddedilir (offline güvenlik ürününde model bozulması/enjeksiyonu engellenir).
# `MASK_DATA_MODEL_PINS` ortam değişkeni ile ek pin/override verilebilir ("dosya=sha256,...").
EXPECTED_SHA256 = {
    "ytu-ce-cosmos/modernbert-tr-pii-ner:onnx/model_quantized.onnx": (
        "a4ed8f998ae00d9fa7bcbec76b59556eb3343b7d8275eb8a639544a362465829"
    ),
}


def _expected_digest(repo_id: str, remote_name: str) -> str | None:
    key = f"{repo_id}:{remote_name}"
    override = os.environ.get("MASK_DATA_MODEL_PINS", "")
    for pair in override.split(","):
        if "=" in pair:
            name, digest = pair.split("=", 1)
            if name.strip() == key:
                return digest.strip().lower()
    return EXPECTED_SHA256.get(key)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()

AKDENIZ_REPO = "https://huggingface.co/akdeniz27/bert-base-turkish-cased-ner-quantized/resolve/main"
AKDENIZ_FILES = (
    ("model_quantized.onnx", "model_quantized.onnx"),
    ("tokenizer.json", "tokenizer.json"),
    ("config.json", "config.json"),
)


def _download(url: str, target: Path, *, repo_id: str = "", remote_name: str = "") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    print(f"İndiriliyor: {url} -> {target}")
    req = urllib.request.Request(url, headers={"User-Agent": "mask-data-model-prep/1.0"})
    with urllib.request.urlopen(req, timeout=240) as response, tmp.open("wb") as out:
        shutil.copyfileobj(response, out)
    expected = _expected_digest(repo_id, remote_name) if repo_id and remote_name else None
    if expected:
        actual = _sha256(tmp)
        if actual != expected:
            tmp.unlink(missing_ok=True)
            raise SystemExit(
                f"HATA: {target.name} SHA-256 doğrulaması başarısız.\n"
                f"  beklenen: {expected}\n  gerçek  : {actual}\n"
                "Model dosyası reddedildi (tedarik zinciri bütünlüğü)."
            )
        print(f"  SHA-256 doğrulandı: {actual[:16]}…")
    tmp.replace(target)
    size_mb = target.stat().st_size / (1024 * 1024)
    print(f"Tamamlandı: {target.name} ({size_mb:.1f} MB)")


def _clear_existing_ner(ner_dir: Path) -> None:
    if not ner_dir.is_dir():
        return
    for old in ner_dir.glob("*.onnx"):
        old.unlink(missing_ok=True)
    for name in ("config.json", "tokenizer.json"):
        (ner_dir / name).unlink(missing_ok=True)


def prepare_ner_modernbert(out_dir: Path, force: bool = False) -> Path:
    """Apache 2.0 hazır INT8 ONNX Türkçe KVKK/PII ModernBERT modelini indirir (torch gerekmez)."""
    ner_dir = out_dir / "ner"
    if force:
        _clear_existing_ner(ner_dir)
    ner_dir.mkdir(parents=True, exist_ok=True)
    # Başka bir modelden kalma model_quantized.onnx varsa çakışmayı önle
    if (ner_dir / "model_quantized.onnx").is_file() and not (ner_dir / "model_int8.onnx").is_file():
        _clear_existing_ner(ner_dir)
    for remote_name, local_name in MODERNBERT_FILES:
        dest = ner_dir / local_name
        if force or not dest.is_file():
            _download(
                f"{MODERNBERT_REPO}/{remote_name}",
                dest,
                repo_id="ytu-ce-cosmos/modernbert-tr-pii-ner",
                remote_name=remote_name,
            )
        else:
            print(f"Mevcut, atlanıyor: {dest}")
    cfg = json.loads((ner_dir / "config.json").read_text(encoding="utf-8"))
    labels = sorted({v.split("-", 1)[-1] for v in cfg.get("id2label", {}).values() if v != "O"})
    print(f"ModernBERT-TR KVKK PII NER hazır: {ner_dir} ({len(labels)} sınıf: {', '.join(labels[:8])}...)")
    return ner_dir


def prepare_ner_quantized(out_dir: Path, force: bool = False) -> Path:
    """Hazır MIT lisanslı INT8 ONNX Türkçe NER modelini indirir (torch gerekmez)."""
    ner_dir = out_dir / "ner"
    if force:
        _clear_existing_ner(ner_dir)
    ner_dir.mkdir(parents=True, exist_ok=True)
    for remote_name, local_name in AKDENIZ_FILES:
        dest = ner_dir / local_name
        if force or not dest.is_file():
            _download(
                f"{AKDENIZ_REPO}/{remote_name}",
                dest,
                repo_id="akdeniz27/bert-base-turkish-cased-ner-quantized",
                remote_name=remote_name,
            )
        else:
            print(f"Mevcut, atlanıyor: {dest}")
    cfg = json.loads((ner_dir / "config.json").read_text(encoding="utf-8"))
    print(f"NER model hazır: {ner_dir} (etiketler: {list(cfg.get('id2label', {}).values())})")
    return ner_dir


def prepare_ner_kvkk(out_dir: Path, force: bool = False) -> Path:
    """ersanbil/kvkk-pii-ner (Apache 2.0) modelini MatMul+Gather INT8 ONNX (~106 MB) olarak dışa aktarır.

    Not: Bu seçenek geliştirme makinesinde `torch`, `transformers`, `onnx`, `onnxruntime` gerektirir;
    çıktı olan `model_int8.onnx` çalışma zamanında `torch` olmadan çalışır.
    """
    try:
        import torch
        from onnxruntime.quantization import QuantType, quantize_dynamic
        from transformers import AutoModelForTokenClassification, AutoTokenizer
    except ImportError as exc:
        raise SystemExit(
            "KVKK modeli export için 'pip install torch transformers onnx onnxruntime' gerekir.\n"
            "PyTorch kurmadan hazır INT8 KVKK ONNX için '--ner modernbert' kullanabilirsiniz."
        ) from exc

    model_id = "ersanbil/kvkk-pii-ner"
    ner_dir = out_dir / "ner"
    tmp_fp32 = out_dir / "_tmp_kvkk_fp32"
    if force:
        _clear_existing_ner(ner_dir)
    ner_dir.mkdir(parents=True, exist_ok=True)
    tmp_fp32.mkdir(parents=True, exist_ok=True)

    print(f"Dışa aktarılıyor: {model_id} -> {tmp_fp32}")
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForTokenClassification.from_pretrained(model_id)
    model.eval()
    tokenizer.save_pretrained(ner_dir)
    model.config.save_pretrained(ner_dir)

    fp32_onnx = tmp_fp32 / "model.onnx"
    dummy = tokenizer("Hasta Ahmet Yılmaz Ankara adresinde muayene edildi.", return_tensors="pt")
    input_names = ["input_ids", "attention_mask"]
    dynamic_axes = {
        "input_ids": {0: "batch", 1: "seq"},
        "attention_mask": {0: "batch", 1: "seq"},
        "logits": {0: "batch", 1: "seq"},
    }
    args = (dummy["input_ids"], dummy["attention_mask"])
    if "token_type_ids" in dummy:
        input_names.append("token_type_ids")
        dynamic_axes["token_type_ids"] = {0: "batch", 1: "seq"}
        args = (dummy["input_ids"], dummy["attention_mask"], dummy["token_type_ids"])

    with torch.no_grad():
        torch.onnx.export(
            model,
            args,
            str(fp32_onnx),
            input_names=input_names,
            output_names=["logits"],
            dynamic_axes=dynamic_axes,
            opset_version=17,
            do_constant_folding=True,
            dynamo=False,
        )

    print("INT8 dinamik kuantizasyon (MatMul + Embedding Gather) uygulanıyor...")
    target = ner_dir / "model_int8.onnx"
    quantize_dynamic(
        model_input=str(fp32_onnx),
        model_output=str(target),
        weight_type=QuantType.QInt8,
        op_types_to_quantize=["MatMul", "Gather"],
    )
    shutil.rmtree(tmp_fp32, ignore_errors=True)
    size_mb = target.stat().st_size / (1024 * 1024)
    print(f"KVKK INT8 ONNX hazır: {target} ({size_mb:.1f} MB)")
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
    parser.add_argument(
        "--ner",
        choices=("modernbert", "kvkk", "quantized"),
        help="Türkçe PII NER modelini hazırla (önerilen: modernbert)",
    )
    parser.add_argument("--ocr", action="store_true", help="RapidOCR Latin ONNX modellerini hazırla")
    parser.add_argument("--all", action="store_true", help="Varsayılan NER (modernbert) + OCR modellerini hazırla")
    parser.add_argument("--force", action="store_true", help="Mevcut model dosyalarını sıfırlayıp yeniden indir")
    args = parser.parse_args(argv)

    if not (args.ner or args.ocr or args.all):
        parser.print_help()
        return 1

    if args.ner == "modernbert" or (args.all and not args.ner):
        prepare_ner_modernbert(args.out, force=args.force)
    elif args.ner == "kvkk":
        prepare_ner_kvkk(args.out, force=args.force)
    elif args.ner == "quantized":
        prepare_ner_quantized(args.out, force=args.force)

    if args.all or args.ocr:
        prepare_ocr_rapidocr(args.out)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
