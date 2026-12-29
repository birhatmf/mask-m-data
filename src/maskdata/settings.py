"""Bu bilgisayarda kalan tercihler."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from .detect import KINDS, Options

DEFAULT = {"keep": [], "always": [], "show_kinds": [], "all_dates": False, "labels": True, "hotkey": "", "record_user": "", "record_names": False, "columns": {}}


def _file() -> Path:
    return Path(os.environ.get("MASKDATA_HOME", Path.home() / ".maskdata")) / "ayarlar.json"


def load() -> dict:
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {k: saved.get(k, v) for k, v in DEFAULT.items()}


def store(data: dict) -> dict:
    new = load()
    for k, v in data.items():
        if k in ("keep", "always") and isinstance(v, list):
            new[k] = sorted({str(x).strip()[:80] for x in v if len(str(x).strip()) >= 2})[:500]
        elif k == "show_kinds" and isinstance(v, list):
            new[k] = [x for x in v if x in KINDS]
        elif k in ("all_dates", "labels", "record_names"):
            new[k] = bool(v)
        elif k == "record_user":
            new[k] = " ".join(str(v).split())[:60]
        elif k == "columns" and isinstance(v, dict):
            new[k] = v
        elif k == "hotkey":
            new[k] = str(v)[:40]
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
    path.chmod(0o600)
    return new


def decide(key: str, open_: bool | None) -> None:
    """Sütun kararını kimin ne zaman verdiğiyle saklar; None kararı siler."""
    from .kayit import user

    saved = load()
    columns = dict(saved["columns"])
    columns.pop(key, None)
    if open_ is not None:
        columns[key] = {"acik": open_, "kim": saved["record_user"] or user(), "zaman": datetime.now().astimezone().isoformat(timespec="seconds")}
    store({"columns": columns})


def options() -> Options:
    s = load()
    return Options(keep=s["keep"], always=s["always"], skip_kinds=set(s["show_kinds"]), all_dates=s["all_dates"],
                   columns={k: v["acik"] is True for k, v in s["columns"].items()})
