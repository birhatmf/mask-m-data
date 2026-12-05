#!/usr/bin/env python3
"""Tek komutla taşınabilir (terminalsiz) Mask Data paketi üretir.

Kullanım:
    .venv/bin/python scripts/build_portable.py
    .venv/bin/python scripts/build_portable.py --with-models   # ModernBERT ONNX dahil tam çevrimdışı paket
"""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "MaskData.spec"
DIST_DIR = ROOT / "dist" / "MaskData"


def _write_helper_launchers(dist_dir: Path) -> None:
    if sys.platform == "win32":
        (dist_dir / "MaskData-Baslat.bat").write_text(
            '@echo off\r\nstart "" "%~dp0MaskData.exe"\r\n',
            encoding="utf-8",
        )
        (dist_dir / "MaskData-SagTik-Kur.bat").write_text(
            '@echo off\r\n"%~dp0MaskData.exe" --install-integration\r\npause\r\n',
            encoding="utf-8",
        )
    else:
        start_sh = dist_dir / "MaskData-Baslat.sh"
        start_sh.write_text(
            '#!/bin/sh\nDIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\nexec "$DIR/MaskData" "$@"\n',
            encoding="utf-8",
        )
        setup_sh = dist_dir / "MaskData-SagTik-Kur.sh"
        setup_sh.write_text(
            '#!/bin/sh\nDIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\nexec "$DIR/MaskData" --install-integration\n',
            encoding="utf-8",
        )
        for script in (start_sh, setup_sh):
            mode = script.stat().st_mode
            script.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Mask Data taşınabilir masaüstü paketi oluştur")
    parser.add_argument(
        "--with-models",
        action="store_true",
        help="~/.mask-data/models/ner ONNX modelini paketin içine göm (tam çevrimdışı dağıtım)",
    )
    args = parser.parse_args(argv)

    env = os.environ.copy()
    if args.with_models:
        env["MASK_DATA_BUNDLE_MODELS"] = "1"

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC)]
    print("Çalıştırılıyor:", " ".join(cmd))
    rc = subprocess.run(cmd, cwd=str(ROOT), env=env).returncode
    if rc != 0:
        return rc

    if DIST_DIR.is_dir():
        _write_helper_launchers(DIST_DIR)
        print(f"Taşınabilir paket hazır: {DIST_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
