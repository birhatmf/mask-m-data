"""Çevrimdışı model çözümleyici (OCR ve Türkçe PII NER ONNX modelleri).

Çalışma zamanında hiçbir zaman otomatik ağ bağlantısı kurmaz; yalnızca yerel
ortamda önceden hazırlanmış veya PyInstaller paketine gömülmüş modelleri çözer.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DEFAULT_CACHE_DIR = Path.home() / ".mask-data" / "models"


def model_search_roots() -> list[Path]:
    """Model arama dizinlerini öncelik sırasıyla döner."""
    roots: list[Path] = []
    env_dir = os.environ.get("MASK_DATA_MODELS_DIR")
    if env_dir:
        roots.append(Path(env_dir).expanduser())
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass) / "models")
        roots.append(Path(sys.executable).resolve().parent / "models")
    # Proje kökü (geliştirme ortamı): src/mask_data/models.py -> ../../models
    repo_models = Path(__file__).resolve().parents[2] / "models"
    roots.append(repo_models)
    roots.append(DEFAULT_CACHE_DIR)
    # Tekilleştir
    seen: set[Path] = set()
    unique: list[Path] = []
    for root in roots:
        resolved = root.resolve() if root.exists() else root
        if resolved not in seen:
            seen.add(resolved)
            unique.append(root)
    return unique


def resolve_ner_model_dir() -> Path | None:
    """Yerel Türkçe PII NER ONNX model dizinini döner.

    Dizin içinde `config.json`, `tokenizer.json` ve bir `.onnx` dosyası
    (`model_int8.onnx`, `model_quantized.onnx` veya `model.onnx`) bulunmalıdır.
    """
    explicit = os.environ.get("MASK_DATA_NER_MODEL_DIR")
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    for root in model_search_roots():
        candidates.append(root / "ner")
        candidates.append(root)

    for directory in candidates:
        if not directory.is_dir():
            continue
        if not (directory / "config.json").is_file():
            continue
        if not (directory / "tokenizer.json").is_file():
            continue
        if resolve_ner_onnx_file(directory) is not None:
            return directory
    return None


def resolve_ner_onnx_file(model_dir: Path) -> Path | None:
    """Model dizinindeki tercih edilen ONNX ağırlık dosyasını seçer."""
    for name in ("model_int8.onnx", "model_quantized.onnx", "model.onnx"):
        candidate = model_dir / name
        if candidate.is_file():
            return candidate
    for candidate in sorted(model_dir.glob("*.onnx")):
        if candidate.is_file():
            return candidate
    return None


def resolve_ocr_model_paths() -> dict[str, Path] | None:
    """Yerel RapidOCR (PP-OCRv4/v5 Latin) ONNX model dosyalarını çözer."""
    explicit = os.environ.get("MASK_DATA_OCR_MODEL_DIR")
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    for root in model_search_roots():
        candidates.append(root / "ocr")

    for directory in candidates:
        if not directory.is_dir():
            continue
        det = _first_existing(directory, ("det.onnx", "*det*.onnx"))
        cls = _first_existing(directory, ("cls.onnx", "*cls*.onnx"))
        rec = _first_existing(directory, ("rec_latin.onnx", "*latin*rec*.onnx", "*rec*.onnx"))
        keys = _first_existing(directory, ("latin_dict.txt", "*latin*dict*.txt", "*dict*.txt"))
        if det and rec:
            found: dict[str, Path] = {"det": det, "rec": rec}
            if cls:
                found["cls"] = cls
            if keys:
                found["keys"] = keys
            return found
    return None


def _first_existing(directory: Path, patterns: tuple[str, ...]) -> Path | None:
    for pattern in patterns:
        if "*" not in pattern:
            candidate = directory / pattern
            if candidate.is_file():
                return candidate
        else:
            matches = sorted(directory.glob(pattern))
            for match in matches:
                if match.is_file():
                    return match
    return None
