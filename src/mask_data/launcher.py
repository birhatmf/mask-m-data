"""Terminalsiz masaüstü uygulaması başlatıcısı + sağ tık hızlı filtreleme giriş noktası.

Kullanım:
- Normal tıklama (`mask-data-app` veya Masaüstü / Başlat Menüsü kısayolu):
  Yerel web sunucusunu arka planda başlatır (zaten çalışıyorsa yeniden açmaz) ve
  Calcite arayüzünü adres çubuksuz uygulama penceresinde (Chrome/Edge/Chromium `--app`)
  veya varsayılan tarayıcıda açar.
- Sağ tık menüsü (`mask-data-app --context-filter dosya1.pdf dosya2.pdf`):
  Arayüz açmadan dosyaları kaynaklarının yanına `masked-...` adıyla maskeler ve
  yerel masaüstü bildirimi gösterir.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .audit import record_event, sha256_file
from .batch import mask_next_to_sources
from .logging_setup import configure_logging
from .os_integration import install_app_shortcut, install_context_menu

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _notify(title: str, message: str) -> None:
    """Kullanıcıya sağ tık işlemi bittiğinde yerel masaüstü bildirimi gösterir (hata yutar)."""
    try:
        if sys.platform.startswith("linux") and shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "Mask Data", title, message])
        elif sys.platform == "darwin":
            safe_title = title.replace('"', '\\"')
            safe_msg = message.replace('"', '\\"')
            subprocess.Popen(["osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'])
    except OSError:
        pass


def _is_healthy(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def _pick_port(host: str, preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, preferred))
            return preferred
        except OSError:
            sock.bind((host, 0))
            return int(sock.getsockname()[1])


def _open_app_window(url: str) -> None:
    """Tarayıcıda uygulama penceresi (`--app=...`) açar; yoksa varsayılan tarayıcıya düşer."""
    app_browsers = [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "microsoft-edge-stable",
        "brave-browser",
    ]
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LocalAppData", "")) / "Google/Chrome/Application/chrome.exe",
        ]
        for cand in candidates:
            if cand.is_file():
                try:
                    subprocess.Popen([str(cand), f"--app={url}"])
                    return
                except OSError:
                    pass
    elif sys.platform == "darwin":
        for app_name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            app_path = Path("/Applications") / f"{app_name}.app" / "Contents" / "MacOS" / app_name
            if app_path.is_file():
                try:
                    subprocess.Popen([str(app_path), f"--app={url}"])
                    return
                except OSError:
                    pass
    else:
        for name in app_browsers:
            found = shutil.which(name)
            if found:
                try:
                    subprocess.Popen(
                        [found, f"--app={url}", "--class=mask-data"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return
                except OSError:
                    pass
    webbrowser.open(url)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mask Data — Terminalsiz uygulama başlatıcı ve sağ tık filtresi")
    parser.add_argument("files", nargs="*", type=Path, help="Sağ tıkla filtrelemede işlenecek belgeler")
    parser.add_argument("--context-filter", action="store_true", help="Arayüz açmadan kaynak yanına masked- çıktısı üret")
    parser.add_argument("--install-integration", action="store_true", help="Sağ tık menüsü ve uygulama kısayolunu kur")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Yerel web arayüzü portu (varsayılan: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Sunucuyu başlat ama tarayıcı penceresi açma")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)

    if args.install_integration:
        ctx = install_context_menu()
        sc = install_app_shortcut()
        print(ctx.get("message", ""))
        print(sc.get("message", ""))
        return 0 if (ctx.get("ok") and sc.get("ok")) else 1

    if args.context_filter:
        started = time.perf_counter()
        results = mask_next_to_sources(args.files)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        ok_count = sum(1 for r in results if r.ok)
        fail_count = len(results) - ok_count
        total_redacted = sum(r.redacted for r in results if r.ok)
        for result in results:
            record_event(
                channel="context_menu",
                preset="medical",
                extension=result.source.suffix.lower() or ".bin",
                status="ok" if result.ok else "error",
                redacted=result.redacted if result.ok else 0,
                counts=result.counts if result.ok else {},
                duration_ms=elapsed_ms // max(1, len(results)),
                input_sha256=sha256_file(result.source),
                output_sha256=sha256_file(result.output) if result.ok else "",
            )
            if result.error:
                print(f"{result.source}: {result.error}", file=sys.stderr)
        if ok_count and not fail_count:
            _notify("Mask Data — Tamamlandı", f"{ok_count} belge maskelendi ({total_redacted} alan). Çıktı: masked-...")
        elif fail_count:
            _notify("Mask Data — Uyarı", f"{ok_count} başarılı, {fail_count} belge işlenemedi.")
        return 0 if results and fail_count == 0 else 1

    # Sunucu bu portta zaten çalışıyorsa yeniden başlatma, sadece pencereyi aç
    if _is_healthy(DEFAULT_HOST, args.port):
        if not args.no_browser:
            _open_app_window(f"http://{DEFAULT_HOST}:{args.port}")
        return 0

    port = _pick_port(DEFAULT_HOST, args.port)
    url = f"http://{DEFAULT_HOST}:{port}"

    import uvicorn
    from .web import app, register_server_handle

    config = uvicorn.Config(app, host=DEFAULT_HOST, port=port, access_log=False, log_level="warning")
    server = uvicorn.Server(config)
    register_server_handle(server)

    if not args.no_browser:
        def _wait_and_open() -> None:
            for _ in range(50):
                if _is_healthy(DEFAULT_HOST, port, timeout=0.2):
                    _open_app_window(url)
                    return
                time.sleep(0.1)
            _open_app_window(url)

        threading.Thread(target=_wait_and_open, daemon=True).start()

    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
