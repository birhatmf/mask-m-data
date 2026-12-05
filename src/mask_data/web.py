from __future__ import annotations

import base64
import inspect
import json
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from zipfile import BadZipFile

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from . import __version__, ner, ocr
from .audit import export_audit_csv, record_event, sha256_file, summarize_audit
from .batch import mask_many
from .core import MaskingError
from .editor import STORE, apply_session, inspect_file
from .formats import ACCEPT, CATEGORIES, FORMATS
from .logging_setup import configure_logging, describe
from .os_integration import (
    get_integration_status,
    install_app_shortcut,
    install_context_menu,
    uninstall_app_shortcut,
    uninstall_context_menu,
)
from .policy import get_policy, list_presets

logger = logging.getLogger(__name__)

STATIC = Path(__file__).with_name("static")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except (TypeError, ValueError):
        return default


MAX_UPLOAD_BYTES = _env_int("MASK_DATA_MAX_UPLOAD_BYTES", 50 * 1024 * 1024)
MAX_BATCH_FILES = _env_int("MASK_DATA_MAX_BATCH_FILES", 50)
# Eş zamanlı ağır işlem sınırı (tek makinede CPU/DoS koruması)
MAX_CONCURRENT_JOBS = _env_int("MASK_DATA_MAX_CONCURRENT_JOBS", max(2, (os.cpu_count() or 2)))
# IP başına dakikada izin verilen istek sayısı (0 = kapalı)
RATE_LIMIT_PER_MIN = _env_int("MASK_DATA_RATE_LIMIT_PER_MIN", 60)
_SERVER_HANDLE = None

# Sunucu modu: public dağıtımda tehlikeli masaüstü uç noktaları kapatılır.
def _server_mode() -> bool:
    return os.environ.get("MASK_DATA_SERVER_MODE") == "1"


def _require_local_only() -> None:
    if _server_mode():
        raise HTTPException(403, "Bu masaüstü uç noktası sunucu modunda devre dışı.")


_JOB_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_JOBS)
_JOB_SLOTS_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = {}
_RATE_LOCK = threading.Lock()


def _client_key(request: Request) -> str:
    # X-Forwarded-For (nginx) ilk adresi; yoksa bağlantı IP'si
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def register_server_handle(server) -> None:
    """Terminalsiz uygulama başlatıcısının yerel sunucuyu arayüzden kapatabilmesi için kaydeder."""
    global _SERVER_HANDLE
    _SERVER_HANDLE = server

app = FastAPI(title="Mask Data", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


_ALLOWED_HOSTS = frozenset(
    {"127.0.0.1", "localhost", "::1", "testserver", "0.0.0.0"}
)


def _host_allowed(host_header: str) -> bool:
    """DNS-rebinding savunması: Host başlığı yerel bir ad olmalı.

    Yalnızca 127.0.0.1'e bağlanmak DNS-rebinding'i durdurmaz; saldırgan alan adı
    yerel IP'ye çözüp tarayıcıdan aynı-origin POST gönderebilir. Host beyaz listesi
    (port son eki atılarak) bu sınıfı kapatır. `MASK_DATA_ALLOWED_HOSTS` ile genişletilebilir.
    """
    override = os.environ.get("MASK_DATA_ALLOWED_HOSTS", "")
    allowed = _ALLOWED_HOSTS | {h.strip().lower() for h in override.split(",") if h.strip()}
    name = (host_header or "").strip().lower()
    if name.startswith("["):  # IPv6 [::1]:port
        name = name[1:].split("]", 1)[0]
    else:
        name = name.rsplit(":", 1)[0] if name.count(":") == 1 else name
    return name in allowed


def _rate_limited(key: str) -> bool:
    if RATE_LIMIT_PER_MIN <= 0:
        return False
    now = time.monotonic()
    window_start = now - 60.0
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS.setdefault(key, deque())
        while bucket and bucket[0] < window_start:
            bucket.popleft()
        if len(bucket) >= RATE_LIMIT_PER_MIN:
            return True
        bucket.append(now)
        # Bellek sızıntısını önle: boş IP kovalarını periyodik temizle
        if len(_RATE_BUCKETS) > 4096:
            for k in [k for k, v in _RATE_BUCKETS.items() if not v][:2048]:
                _RATE_BUCKETS.pop(k, None)
    return False


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    if not _host_allowed(request.headers.get("host", "")):
        return JSONResponse({"detail": "Blocked host."}, status_code=403)
    if request.method == "POST" and request.headers.get("sec-fetch-site") not in (
        None,
        "same-origin",
    ):
        return JSONResponse({"detail": "Cross-site uploads are blocked."}, status_code=403)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and _rate_limited(_client_key(request)):
        return JSONResponse(
            {"detail": "Çok fazla istek; lütfen kısa süre sonra tekrar deneyin."},
            status_code=429,
            headers={"Retry-After": "60"},
        )
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", media_type="text/html")


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": __version__,
        # Model dosyası diskte mi (hafif); ONNX/OCR oturumları health çağrısında yüklenmez.
        "ner_available": ner.present(),
        "ocr_available": ocr.available(),
        "ocr_engine": ocr._preferred_engine(),
        "offline": True,
    }


@app.get("/api/audit/summary")
def api_audit_summary() -> dict:
    return summarize_audit(recent_limit=15)


@app.get("/api/audit/export.csv")
def api_audit_export_csv() -> Response:
    csv_text = export_audit_csv()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mask-data-denetim-gunlugu.csv"'},
    )


@app.get("/api/presets")
def api_presets() -> dict:
    return {"presets": list_presets()}


def _system_status_payload() -> dict:
    status = get_integration_status()
    server_mode = _server_mode()
    is_desktop = (not server_mode) and (
        (_SERVER_HANDLE is not None) or (os.environ.get("MASK_DATA_DESKTOP_MODE") == "1")
    )
    status["can_shutdown"] = _SERVER_HANDLE is not None and not server_mode
    status["desktop_mode"] = is_desktop
    status["server_mode"] = server_mode
    return status


def _downloads_root() -> Path:
    explicit = os.environ.get("MASK_DATA_DOWNLOADS_DIR")
    if explicit:
        return Path(explicit).expanduser()
    return Path(__file__).resolve().parents[2] / "downloads"


_INSTALLER_CATALOG = (
    {
        "id": "windows",
        "platform": "Windows (64-bit)",
        "title": "Windows Kurulum Sihirbazı",
        "ext": ".exe",
        "default_filename": f"MaskData-Setup-{__version__}-win64.exe",
        "install_hint": "Çift tıklayarak Başlat Menüsü ve masaüstü kısayoluyla kurun.",
        "media_type": "application/vnd.microsoft.portable-executable",
    },
    {
        "id": "macos",
        "platform": "macOS (Apple Silicon & Intel)",
        "title": "macOS Disk İmajı",
        "ext": ".dmg",
        "default_filename": f"MaskData-{__version__}-macos.dmg",
        "install_hint": "DMG dosyasını açıp Mask Data uygulamasını Applications klasörüne sürükleyin.",
        "media_type": "application/x-apple-diskimage",
    },
    {
        "id": "debian",
        "platform": "Debian / Ubuntu (Linux amd64)",
        "title": "Debian Kurulum Paketi",
        "ext": ".deb",
        "default_filename": f"mask-data_{__version__}_amd64.deb",
        "install_hint": "sudo apt install ./mask-data_1.0.0_amd64.deb veya Yazılım Merkezi ile kurun.",
        "media_type": "application/vnd.debian.binary-package",
    },
)


def _find_installer(root: Path, ext: str, default_filename: str) -> Path | None:
    if not root.is_dir():
        return None
    preferred = root / default_filename
    if preferred.is_file():
        return preferred
    matches = sorted(root.glob(f"*{ext}"), key=lambda p: p.stat().st_mtime, reverse=True)
    return matches[0] if matches else None


_HASH_CACHE: dict[tuple[str, int, int], str] = {}
_HASH_LOCK = threading.Lock()


def _cached_sha256(path: Path) -> str:
    """Büyük kurulum dosyalarını her istekte yeniden hash'lememek için (mtime,boyut) anahtarlı önbellek."""
    try:
        stat = path.stat()
    except OSError:
        return ""
    key = (str(path), int(stat.st_mtime), int(stat.st_size))
    with _HASH_LOCK:
        cached = _HASH_CACHE.get(key)
    if cached is not None:
        return cached
    digest = sha256_file(path)
    with _HASH_LOCK:
        if len(_HASH_CACHE) > 64:
            _HASH_CACHE.clear()
        _HASH_CACHE[key] = digest
    return digest


@app.get("/api/downloads")
def api_downloads() -> dict:
    root = _downloads_root()
    items = []
    for entry in _INSTALLER_CATALOG:
        found = _find_installer(root, entry["ext"], entry["default_filename"])
        if found is not None:
            items.append(
                {
                    "id": entry["id"],
                    "platform": entry["platform"],
                    "title": entry["title"],
                    "ext": entry["ext"],
                    "version": __version__,
                    "filename": found.name,
                    "available": True,
                    "size_bytes": found.stat().st_size,
                    "sha256": _cached_sha256(found),
                    "download_url": f"/downloads/{found.name}",
                    "install_hint": entry["install_hint"],
                }
            )
        else:
            items.append(
                {
                    "id": entry["id"],
                    "platform": entry["platform"],
                    "title": entry["title"],
                    "ext": entry["ext"],
                    "version": __version__,
                    "filename": entry["default_filename"],
                    "available": False,
                    "size_bytes": 0,
                    "sha256": "",
                    "download_url": "",
                    "install_hint": entry["install_hint"],
                }
            )
    return {"version": __version__, "items": items}


@app.get("/downloads/{filename}", response_class=FileResponse)
def download_installer(filename: str) -> FileResponse:
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(400, "Geçersiz dosya adı.")
    ext = Path(filename).suffix.lower()
    media_map = {item["ext"]: item["media_type"] for item in _INSTALLER_CATALOG}
    if ext not in media_map:
        raise HTTPException(404, "Kurulum paketi bulunamadı.")
    root = _downloads_root().resolve()
    target = (root / filename).resolve()
    if not target.is_file() or target.parent != root:
        raise HTTPException(404, "Kurulum paketi sunucuda bulunamadı.")
    return FileResponse(
        target,
        media_type=media_map[ext],
        filename=target.name,
    )


@app.get("/api/system/status")
def api_system_status() -> dict:
    return _system_status_payload()


@app.post("/api/system/context-menu/install")
def api_system_context_install() -> dict:
    _require_local_only()
    try:
        result = install_context_menu()
    except Exception as error:  # noqa: BLE001
        logger.warning("sağ tık kurulumu başarısız: %s", describe(error))
        raise HTTPException(500, f"Sağ tık menüsü kurulamadı: {describe(error)}") from error
    return {**result, "status": _system_status_payload()}


@app.post("/api/system/context-menu/uninstall")
def api_system_context_uninstall() -> dict:
    _require_local_only()
    try:
        result = uninstall_context_menu()
    except Exception as error:  # noqa: BLE001
        logger.warning("sağ tık kaldırma başarısız: %s", describe(error))
        raise HTTPException(500, f"Sağ tık menüsü kaldırılamadı: {describe(error)}") from error
    return {**result, "status": _system_status_payload()}


@app.post("/api/system/shortcut/install")
def api_system_shortcut_install() -> dict:
    _require_local_only()
    try:
        result = install_app_shortcut()
    except Exception as error:  # noqa: BLE001
        logger.warning("kısayol kurulumu başarısız: %s", describe(error))
        raise HTTPException(500, f"Uygulama kısayolu oluşturulamadı: {describe(error)}") from error
    return {**result, "status": _system_status_payload()}


@app.post("/api/system/shortcut/uninstall")
def api_system_shortcut_uninstall() -> dict:
    _require_local_only()
    try:
        result = uninstall_app_shortcut()
    except Exception as error:  # noqa: BLE001
        logger.warning("kısayol kaldırma başarısız: %s", describe(error))
        raise HTTPException(500, f"Uygulama kısayolu kaldırılamadı: {describe(error)}") from error
    return {**result, "status": _system_status_payload()}


@app.post("/api/system/shutdown")
def api_system_shutdown() -> dict:
    _require_local_only()
    if _SERVER_HANDLE is None:
        return {
            "shutting_down": False,
            "message": "Sunucu komut satırından başlatıldığı için buradan kapatılamaz; terminalde Ctrl+C kullanın.",
        }

    def _stop() -> None:
        if _SERVER_HANDLE is not None:
            _SERVER_HANDLE.should_exit = True

    timer = threading.Timer(0.25, _stop)
    timer.daemon = True
    timer.start()
    return {
        "shutting_down": True,
        "message": "Yerel Mask Data sunucusu kapatıldı. Bu pencereyi güvenle kapatabilirsiniz.",
    }


@app.get("/formats")
def formats() -> dict:
    return {
        "accept": ACCEPT,
        "extensions": sorted(FORMATS),
        "categories": CATEGORIES,
        "media_types": {extension: fmt.media_type for extension, fmt in FORMATS.items()},
        "nouns": {extension: fmt.output_noun for extension, fmt in FORMATS.items()},
    }


def _validate_signature(path: Path, extension: str) -> None:
    magic = FORMATS[extension].magic
    if not magic:
        return
    with path.open("rb") as source:
        signature = source.read(8)
    if not signature.startswith(magic):
        raise HTTPException(415, f"Seçilen dosya geçerli bir {extension[1:].upper()} dosyası değil.")


def _parse_terms(raw: str) -> tuple[str, ...]:
    if not raw:
        return ()
    parts = [line.strip() for chunk in raw.splitlines() for line in chunk.split(",")]
    return tuple(p for p in parts if p)


def _consent_root() -> Path:
    explicit = os.environ.get("MASK_DATA_CONSENT_DIR")
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".mask-data" / "training-consent"


def _consent_enabled() -> bool:
    """Herkese açık sunucuda varsayılan KAPALI; yalnızca bilinçli açılırsa rıza verisi saklanır."""
    return os.environ.get("MASK_DATA_TRAINING_CONSENT_ENABLED") == "1"


def _save_training_consent(
    file_path: Path,
    extension: str,
    *,
    preset: str,
    channel: str,
) -> str:
    """Açık rıza veren kullanıcının maskelenmiş çıktısını eğitim amacıyla saklar ve silme kimliği döner."""
    consent_id = uuid.uuid4().hex
    target_dir = _consent_root() / consent_id
    target_dir.mkdir(parents=True, exist_ok=True)
    artifact_name = f"masked{extension}"
    shutil.copy2(file_path, target_dir / artifact_name)
    meta = {
        "consent_id": consent_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "channel": channel,
        "preset": preset,
        "extension": extension,
        "sha256": sha256_file(file_path),
        "kvkk_training_consent": True,
    }
    (target_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return consent_id


@contextmanager
def _job_slot():
    """Eşzamanlı ağır işlemi sınırlar; kapasite dolunca 503 döner (tek makinede DoS koruması)."""
    if not _JOB_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "Sunucu şu anda meşgul; lütfen kısa süre sonra tekrar deneyin.")
    try:
        yield
    finally:
        _JOB_SLOTS.release()


def _invoke_masker(masker, source: Path, output: Path, policy):
    if "policy" in inspect.signature(masker).parameters:
        return masker(source, output, policy=policy)
    return masker(source, output)


@app.post("/mask", response_class=FileResponse)
async def mask(
    file: Annotated[UploadFile, File(description="Document to redact")],
    preset: Annotated[str, Form()] = "medical",
    stamp_labels: Annotated[bool, Form()] = False,
    password: Annotated[str, Form()] = "",
    allowlist: Annotated[str, Form()] = "",
    denylist: Annotated[str, Form()] = "",
    training_consent: Annotated[bool, Form()] = False,
):
    extension = Path(file.filename or "").suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        raise HTTPException(415, "Desteklenmeyen dosya biçimi.")

    policy = get_policy(
        preset,
        allowlist=_parse_terms(allowlist),
        denylist=_parse_terms(denylist),
        stamp_labels=stamp_labels,
        pdf_password=password,
    )

    started = time.perf_counter()
    temporary = tempfile.TemporaryDirectory(prefix="mask-data-")
    source = Path(temporary.name) / f"source{extension}"
    output = Path(temporary.name) / f"safe{extension}"
    size = 0
    try:
        with source.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"Dosya {MAX_UPLOAD_BYTES // (1024 * 1024)} MB sınırını aşıyor.")
                destination.write(chunk)
        if size == 0:
            raise HTTPException(400, "Boş olmayan bir belge seçin.")
        _validate_signature(source, extension)
        with _job_slot():
            result = await run_in_threadpool(_invoke_masker, fmt.masker, source, output, policy)
    except HTTPException:
        temporary.cleanup()
        raise
    except (MaskingError, OSError, ValueError, BadZipFile, InvalidFileException, KeyError) as error:
        record_event(
            channel="web_single",
            preset=policy.preset,
            extension=extension,
            status="error",
            duration_ms=int((time.perf_counter() - started) * 1000),
            input_sha256=sha256_file(source),
        )
        temporary.cleanup()
        logger.warning("maskeleme reddedildi: %s", describe(error))
        raise HTTPException(422, str(error)) from error
    except Exception as error:  # noqa: BLE001
        record_event(
            channel="web_single",
            preset=policy.preset,
            extension=extension,
            status="error",
            duration_ms=int((time.perf_counter() - started) * 1000),
            input_sha256=sha256_file(source),
        )
        temporary.cleanup()
        logger.exception("beklenmeyen hata")
        raise HTTPException(500, describe(error)) from error
    finally:
        await file.close()

    record_event(
        channel="web_single",
        preset=policy.preset,
        extension=extension,
        status="ok",
        redacted=int(result.get("redacted", 0)),
        counts=result.get("counts"),
        duration_ms=int((time.perf_counter() - started) * 1000),
        input_sha256=sha256_file(source),
        output_sha256=sha256_file(output),
    )

    consent_id = ""
    if training_consent and _consent_enabled():
        consent_id = _save_training_consent(output, extension, preset=policy.preset, channel="web_single")

    counts = base64.urlsafe_b64encode(
        json.dumps(result["counts"], separators=(",", ":")).encode()
    ).decode()
    download_name = f"guvenli-{fmt.output_noun}{extension}"
    headers = {
        "X-Mask-Redacted": str(result["redacted"]),
        "X-Mask-Counts": counts,
        "X-Mask-Review": "required",
        "X-Mask-Filename": download_name,
    }
    if consent_id:
        headers["X-Consent-Id"] = consent_id
    return FileResponse(
        output,
        media_type=fmt.media_type,
        filename=download_name,
        headers=headers,
        background=BackgroundTask(temporary.cleanup),
    )


@app.post("/api/mask-batch", response_class=FileResponse)
async def api_mask_batch(
    files: Annotated[list[UploadFile], File(description="Multiple PDF/Office/image/text documents")],
    preset: Annotated[str, Form()] = "medical",
    stamp_labels: Annotated[bool, Form()] = False,
    password: Annotated[str, Form()] = "",
    allowlist: Annotated[str, Form()] = "",
    denylist: Annotated[str, Form()] = "",
    training_consent: Annotated[bool, Form()] = False,
):
    if not files:
        raise HTTPException(400, "En az bir belge seçin.")
    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(413, f"Tek seferde en fazla {MAX_BATCH_FILES} belge yüklenebilir.")

    policy = get_policy(
        preset,
        allowlist=_parse_terms(allowlist),
        denylist=_parse_terms(denylist),
        stamp_labels=stamp_labels,
        pdf_password=password,
    )

    started = time.perf_counter()
    temporary = tempfile.TemporaryDirectory(prefix="mask-data-batch-")
    in_dir = Path(temporary.name) / "in"
    out_dir = Path(temporary.name) / "out"
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    saved_sources: list[Path] = []
    skipped_errors: list[dict[str, object]] = []
    try:
        for idx, upload in enumerate(files, start=1):
            extension = Path(upload.filename or "").suffix.lower()
            if extension not in FORMATS:
                skipped_errors.append({"index": idx, "status": "error", "error": f"Desteklenmeyen biçim: {extension or '(yok)'}"})
                await upload.close()
                continue
            target = in_dir / f"doc_{idx:03d}{extension}"
            size = 0
            try:
                with target.open("wb") as dst:
                    while chunk := await upload.read(1024 * 1024):
                        size += len(chunk)
                        if size > MAX_UPLOAD_BYTES:
                            raise HTTPException(413, f"{idx}. dosya {MAX_UPLOAD_BYTES // (1024 * 1024)} MB sınırını aşıyor.")
                        dst.write(chunk)
                if size == 0:
                    skipped_errors.append({"index": idx, "status": "error", "error": "Boş dosya."})
                    target.unlink(missing_ok=True)
                    continue
                _validate_signature(target, extension)
                saved_sources.append(target)
            finally:
                await upload.close()

        if not saved_sources:
            raise HTTPException(422, "İşlenebilir geçerli belge bulunamadı.")

        workers = max(1, min(4, len(saved_sources), (os.cpu_count() or 2) // 2))
        with _job_slot():
            results = await run_in_threadpool(mask_many, saved_sources, out_dir, None, workers, policy)

        total_redacted = 0
        succeeded = 0
        manifest_items: list[dict[str, object]] = list(skipped_errors)
        zip_path = Path(temporary.name) / "maskelenmis-belgeler.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, res in enumerate(results, start=1):
                if res.ok and res.output and res.output.is_file():
                    succeeded += 1
                    total_redacted += res.redacted
                    zf.write(res.output, arcname=res.output.name)
                    manifest_items.append(
                        {
                            "index": idx,
                            "output_name": res.output.name,
                            "status": "ok",
                            "redacted": res.redacted,
                            "counts": res.counts,
                        }
                    )
                else:
                    manifest_items.append(
                        {
                            "index": idx,
                            "status": "error",
                            "error": res.error or "İşlenemedi.",
                        }
                    )
            manifest = {
                "preset": policy.preset,
                "total_files": len(files),
                "succeeded": succeeded,
                "failed": len(files) - succeeded,
                "total_redacted": total_redacted,
                "items": manifest_items,
            }
            zf.writestr("rapor.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        merged_counts: dict[str, int] = {}
        for res in results:
            if res.ok:
                for k, v in res.counts.items():
                    merged_counts[k] = merged_counts.get(k, 0) + int(v)
        record_event(
            channel="web_batch",
            preset=policy.preset,
            extension=".zip",
            status="ok" if succeeded else "error",
            file_count=len(files),
            redacted=total_redacted,
            counts=merged_counts,
            duration_ms=int((time.perf_counter() - started) * 1000),
            output_sha256=sha256_file(zip_path),
        )
    except HTTPException:
        temporary.cleanup()
        raise
    except Exception as error:  # noqa: BLE001
        temporary.cleanup()
        logger.exception("toplu maskeleme hatası")
        raise HTTPException(500, describe(error)) from error

    consent_id = ""
    if training_consent and succeeded > 0 and _consent_enabled():
        consent_id = _save_training_consent(zip_path, ".zip", preset=policy.preset, channel="web_batch")

    summary_b64 = base64.urlsafe_b64encode(
        json.dumps(
            {"succeeded": succeeded, "failed": len(files) - succeeded, "redacted": total_redacted},
            separators=(",", ":"),
        ).encode()
    ).decode()
    headers = {
        "X-Mask-Redacted": str(total_redacted),
        "X-Mask-Batch-Summary": summary_b64,
        "X-Mask-Filename": "maskelenmis-belgeler.zip",
    }
    if consent_id:
        headers["X-Consent-Id"] = consent_id
    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename="maskelenmis-belgeler.zip",
        headers=headers,
        background=BackgroundTask(temporary.cleanup),
    )


class ManualBox(BaseModel):
    page: int = 0
    rect: list[float] = Field(min_length=4, max_length=4)
    kind: str = "MANUAL"
    label: str = ""


class ApplyRequest(BaseModel):
    session_id: str
    approved_ids: list[str] = Field(default_factory=list)
    manual_boxes: list[ManualBox] = Field(default_factory=list)
    stamp_labels: bool = False
    training_consent: bool = False


@app.post("/api/inspect")
async def api_inspect(
    file: Annotated[UploadFile, File(description="Document to inspect")],
    mode: Annotated[str, Form()] = "auto",
    preset: Annotated[str, Form()] = "medical",
    password: Annotated[str, Form()] = "",
):
    extension = Path(file.filename or "").suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        raise HTTPException(415, "Desteklenmeyen dosya biçimi.")

    auto_detect = mode.strip().lower() != "manual"
    policy = get_policy(preset, pdf_password=password)

    temporary = tempfile.TemporaryDirectory(prefix="mask-data-edit-")
    source = Path(temporary.name) / f"source{extension}"
    size = 0
    try:
        with source.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"Dosya {MAX_UPLOAD_BYTES // (1024 * 1024)} MB sınırını aşıyor.")
                destination.write(chunk)
        if size == 0:
            raise HTTPException(400, "Boş olmayan bir belge seçin.")
        _validate_signature(source, extension)
        with _job_slot():
            session = await run_in_threadpool(
                inspect_file,
                source,
                extension,
                temporary,
                policy=policy,
                auto_detect=auto_detect,
            )
    except HTTPException:
        temporary.cleanup()
        raise
    except (MaskingError, OSError, ValueError, BadZipFile, InvalidFileException, KeyError) as error:
        temporary.cleanup()
        logger.warning("ön inceleme reddedildi: %s", describe(error))
        raise HTTPException(422, str(error)) from error
    except Exception as error:  # noqa: BLE001
        temporary.cleanup()
        logger.exception("beklenmeyen ön inceleme hatası")
        raise HTTPException(500, describe(error)) from error
    finally:
        await file.close()

    return {
        "session_id": session.session_id,
        "category": session.category,
        "extension": session.extension,
        "mode": session.mode,
        "pages": session.pages,
        "findings": [asdict(item) for item in session.findings],
    }


@app.get("/api/session/{session_id}/page/{page_number}", response_class=FileResponse)
def session_page(session_id: str, page_number: int) -> FileResponse:
    session = STORE.get(session_id)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı veya süresi doldu.")
    page_path = Path(session.temp_dir.name) / f"page_{page_number}.png"
    if not page_path.is_file():
        raise HTTPException(404, "Sayfa bulunamadı.")
    return FileResponse(page_path, media_type="image/png")


@app.post("/api/apply", response_class=FileResponse)
async def api_apply(payload: ApplyRequest):
    session = STORE.pop(payload.session_id)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı veya süresi doldu.")
    started = time.perf_counter()
    fmt = FORMATS[session.extension]
    try:
        with _job_slot():
            output, result = await run_in_threadpool(
                apply_session,
                session,
                set(payload.approved_ids),
                [box.model_dump() for box in payload.manual_boxes],
                stamp_labels=payload.stamp_labels,
            )
    except (MaskingError, OSError, ValueError, KeyError) as error:
        session.cleanup()
        raise HTTPException(422, str(error)) from error
    except Exception as error:  # noqa: BLE001
        session.cleanup()
        logger.exception("beklenmeyen uygulama hatası")
        raise HTTPException(500, describe(error)) from error

    record_event(
        channel="web_manual" if session.mode == "manual" else "web_review",
        preset="manual" if session.mode == "manual" else "review",
        extension=session.extension,
        status="ok",
        redacted=int(result.get("redacted", 0)),
        counts=result.get("counts"),
        duration_ms=int((time.perf_counter() - started) * 1000),
        input_sha256=sha256_file(session.source),
        output_sha256=sha256_file(output),
    )

    consent_id = ""
    if payload.training_consent and _consent_enabled():
        consent_id = _save_training_consent(
            output,
            session.extension,
            preset="manual" if session.mode == "manual" else "review",
            channel="web_manual" if session.mode == "manual" else "web_review",
        )

    counts = base64.urlsafe_b64encode(
        json.dumps(result["counts"], separators=(",", ":")).encode()
    ).decode()
    download_name = f"guvenli-{fmt.output_noun}{session.extension}"
    headers = {
        "X-Mask-Redacted": str(result["redacted"]),
        "X-Mask-Counts": counts,
        "X-Mask-Review": "completed" if not result.get("manual_review_required", True) else "required",
        "X-Mask-Filename": download_name,
    }
    if consent_id:
        headers["X-Consent-Id"] = consent_id
    return FileResponse(
        output,
        media_type=fmt.media_type,
        filename=download_name,
        headers=headers,
        background=BackgroundTask(session.cleanup),
    )


@app.delete("/api/consent/{consent_id}")
def consent_delete(consent_id: str) -> dict[str, bool | str]:
    if not (consent_id.isalnum() and len(consent_id) == 32):
        raise HTTPException(400, "Geçersiz rıza kimliği.")
    target_dir = _consent_root() / consent_id
    if target_dir.is_dir():
        shutil.rmtree(target_dir, ignore_errors=True)
        return {
            "deleted": True,
            "consent_id": consent_id,
            "message": "Açık rıza kapsamındaki eğitim veriniz sunucudan kalıcı olarak silindi.",
        }
    return {
        "deleted": False,
        "consent_id": consent_id,
        "message": "Kayıt bulunamadı veya daha önce silindi.",
    }


@app.delete("/api/session/{session_id}")
def session_cancel(session_id: str) -> dict[str, bool | str]:
    session = STORE.pop(session_id)
    if session is not None:
        session.cleanup()
        return {
            "deleted": True,
            "message": "Belge ve geçici oturum verileri sunucudan kalıcı olarak silindi.",
        }
    return {
        "deleted": False,
        "message": "Oturum bulunamadı veya daha önce silindi.",
    }


def main() -> None:
    configure_logging()
    host = os.environ.get("MASK_DATA_HOST", "127.0.0.1")
    port = _env_int("MASK_DATA_PORT", 8000)
    uvicorn.run(app, host=host, port=port, access_log=False, log_level="warning")
