"""Kısa metin: maskele, yapay zekâ cevabını geri çevir. Eşleştirme yalnızca bellekte durur."""
from __future__ import annotations

import re
import secrets
import threading
import time

from . import detect as det
from .model import Doc, MaskError

TTL = 30 * 60
_lock = threading.Lock()
_maps: dict[str, tuple[float, dict[str, str]]] = {}


def _clean() -> None:
    now = time.monotonic()
    for key in [k for k, (t, _) in _maps.items() if now - t > TTL]:
        del _maps[key]


def mask(text: str, opt: det.Options | None = None) -> dict:
    found = det.detect(Doc(text), opt)
    if not found.ner_ready:
        raise MaskError("Ad tanıma modeli yüklü değil. Metin maskelenmedi, panonuz değişmedi.")
    names: dict[str, str] = {}
    for s in found.spans:
        value = text[s.start:s.end]
        if len(value) > len(names.get(s.label, "")):
            names[s.label] = value
    key = secrets.token_urlsafe(9)
    with _lock:
        _clean()
        _maps[key] = (time.monotonic(), names)
    return {
        "id": key, "text": det.replace(text, found.spans), "count": len(found.spans),
        "spans": [{"start": s.start, "end": s.end, "kind": s.kind, "label": s.label, "why": s.why} for s in found.spans],
        "suspects": [text[s.start:s.end] for s in found.suspects],
    }


def restore(text: str, key: str) -> dict:
    with _lock:
        _clean()
        if key not in _maps:
            raise MaskError("Eşleştirme silinmiş. Metni yeniden maskeleyip deneyin.")
        names = _maps[key][1]
    done = 0

    def back(m):
        nonlocal done
        label = " ".join((m.group(1) or m.group(2)).split())
        if label in names:
            done += 1
            return names[label]
        return m.group()

    labels = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) or r"(?!)"
    return {"text": re.sub(rf"\[({labels})\]|(?<!\w)({labels})(?!\w)", back, text), "count": done}


def forget() -> None:
    with _lock:
        _maps.clear()
