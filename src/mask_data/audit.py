"""Ham PII içermeyen KVKK uyumlu yerel denetim günlüğü (Audit Trail).

Her maskeleme işlemi `~/.mask-data/audit/audit.jsonl` (veya `MASK_DATA_AUDIT_FILE`)
dosyasına yalnızca güvenli meta verilerle kaydedilir:
- Zaman damgası (UTC ISO-8601)
- Kanal (`web_single`, `web_batch`, `web_manual`, `context_menu`, `cli`)
- Profil (`medical`, `insurance_auto`, `manual`, vb.)
- Dosya uzantısı ve yalnızca SHA-256 özeti (dosya adı ve belge içeriği ASLA yazılmaz)
- Maskelenen toplam alan sayısı ve kategori dağılımı
- İşlem süresi (ms) ve durum (`ok` / `error`)
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__

logger = logging.getLogger(__name__)
_LOCK = threading.Lock()
_DEFAULT_MAX_BYTES = 5 * 1024 * 1024


def audit_file_path() -> Path:
    explicit = os.environ.get("MASK_DATA_AUDIT_FILE")
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".mask-data" / "audit" / "audit.jsonl"


def sha256_file(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def record_event(
    *,
    channel: str,
    preset: str,
    extension: str,
    status: str = "ok",
    redacted: int = 0,
    counts: dict[str, int] | None = None,
    duration_ms: int = 0,
    input_sha256: str = "",
    output_sha256: str = "",
    file_count: int = 1,
) -> dict[str, Any]:
    """Tek bir KVKK denetim kaydını (ham PII olmadan) JSONL günlüğüne ekler."""
    safe_counts = {str(k): int(v) for k, v in (counts or {}).items() if int(v) > 0}
    entry: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "version": __version__,
        "channel": str(channel)[:32],
        "preset": str(preset)[:48],
        "extension": str(extension).lower()[:16],
        "status": "ok" if status == "ok" else "error",
        "file_count": max(1, int(file_count)),
        "redacted": max(0, int(redacted)),
        "counts": safe_counts,
        "duration_ms": max(0, int(duration_ms)),
        "input_sha256": str(input_sha256)[:64],
        "output_sha256": str(output_sha256)[:64],
    }
    try:
        path = audit_file_path()
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size >= _DEFAULT_MAX_BYTES:
                rotated = path.with_suffix(".jsonl.1")
                path.replace(rotated)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError as error:
        logger.warning("denetim günlüğü yazılamadı: %s", error)
    return entry


def read_events(limit: int = 200) -> list[dict[str, Any]]:
    path = audit_file_path()
    if not path.is_file():
        return []
    events: list[dict[str, Any]] = []
    try:
        with _LOCK:
            lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for raw in lines[-max(1, limit) :]:
        raw = raw.strip()
        if not raw:
            continue
        try:
            item = json.loads(raw)
            if isinstance(item, dict):
                events.append(item)
        except json.JSONDecodeError:
            continue
    return list(reversed(events))


def summarize_audit(recent_limit: int = 12) -> dict[str, Any]:
    path = audit_file_path()
    events = read_events(limit=2000)
    total_runs = len(events)
    total_files = sum(int(e.get("file_count", 1)) for e in events)
    total_redacted = sum(int(e.get("redacted", 0)) for e in events)
    by_channel: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for event in events:
        ch = str(event.get("channel") or "unknown")
        by_channel[ch] = by_channel.get(ch, 0) + 1
        for k, v in (event.get("counts") or {}).items():
            by_kind[str(k)] = by_kind.get(str(k), 0) + int(v)
    return {
        "audit_path": str(path),
        "total_runs": total_runs,
        "total_files": total_files,
        "total_redacted": total_redacted,
        "by_channel": by_channel,
        "by_kind": dict(sorted(by_kind.items(), key=lambda kv: (-kv[1], kv[0]))),
        "recent": events[:recent_limit],
    }


def export_audit_csv(limit: int = 5000) -> str:
    events = read_events(limit=limit)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "timestamp",
            "version",
            "channel",
            "preset",
            "extension",
            "status",
            "file_count",
            "redacted",
            "duration_ms",
            "input_sha256",
            "output_sha256",
            "categories",
        ]
    )
    for ev in events:
        cats = ";".join(f"{k}={v}" for k, v in sorted((ev.get("counts") or {}).items()))
        writer.writerow(
            [
                ev.get("timestamp", ""),
                ev.get("version", ""),
                ev.get("channel", ""),
                ev.get("preset", ""),
                ev.get("extension", ""),
                ev.get("status", ""),
                ev.get("file_count", 1),
                ev.get("redacted", 0),
                ev.get("duration_ms", 0),
                ev.get("input_sha256", ""),
                ev.get("output_sha256", ""),
                cats,
            ]
        )
    return buf.getvalue()
