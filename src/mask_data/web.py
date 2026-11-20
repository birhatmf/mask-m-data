from __future__ import annotations

import base64
import json
import logging
import tempfile
from zipfile import BadZipFile
from pathlib import Path
from typing import Annotated

import uvicorn
from dataclasses import asdict
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .core import MaskingError
from .editor import STORE, apply_session, inspect_file
from .formats import ACCEPT, CATEGORIES, FORMATS
from .logging_setup import configure_logging, describe

logger = logging.getLogger(__name__)

STATIC = Path(__file__).with_name("static")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

app = FastAPI(title="Mask Data", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    if request.method == "POST" and request.headers.get("sec-fetch-site") not in (
        None,
        "same-origin",
    ):
        return JSONResponse({"detail": "Cross-site uploads are blocked."}, status_code=403)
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


@app.post("/mask", response_class=FileResponse)
async def mask(file: Annotated[UploadFile, File(description="PDF or XLSX hospital report")]):
    extension = Path(file.filename or "").suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        raise HTTPException(415, "Desteklenmeyen dosya biçimi.")

    temporary = tempfile.TemporaryDirectory(prefix="mask-data-")
    source = Path(temporary.name) / f"source{extension}"
    output = Path(temporary.name) / f"safe{extension}"
    size = 0
    try:
        with source.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Dosya 50 MB sınırını aşıyor.")
                destination.write(chunk)
        if size == 0:
            raise HTTPException(400, "Boş olmayan bir belge seçin.")
        _validate_signature(source, extension)
        result = await run_in_threadpool(fmt.masker, source, output)
    except HTTPException:
        temporary.cleanup()
        raise
    except (MaskingError, OSError, ValueError, BadZipFile, InvalidFileException, KeyError) as error:
        temporary.cleanup()
        logger.warning("maskeleme reddedildi: %s", describe(error))
        raise HTTPException(422, str(error)) from error
    except Exception as error:  # noqa: BLE001
        temporary.cleanup()
        logger.exception("beklenmeyen hata")
        raise HTTPException(500, describe(error)) from error
    finally:
        await file.close()

    counts = base64.urlsafe_b64encode(
        json.dumps(result["counts"], separators=(",", ":")).encode()
    ).decode()
    download_name = f"guvenli-{fmt.output_noun}{extension}"
    return FileResponse(
        output,
        media_type=fmt.media_type,
        filename=download_name,
        headers={
            "X-Mask-Redacted": str(result["redacted"]),
            "X-Mask-Counts": counts,
            "X-Mask-Review": "required",
            "X-Mask-Filename": download_name,
        },
        background=BackgroundTask(temporary.cleanup),
    )


class ManualBox(BaseModel):
    page: int = 0
    rect: list[float] = Field(min_length=4, max_length=4)
    kind: str = "MANUAL"


class ApplyRequest(BaseModel):
    session_id: str
    approved_ids: list[str] = Field(default_factory=list)
    manual_boxes: list[ManualBox] = Field(default_factory=list)


@app.post("/api/inspect")
async def api_inspect(file: Annotated[UploadFile, File(description="Document to inspect")]):
    extension = Path(file.filename or "").suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        raise HTTPException(415, "Desteklenmeyen dosya biçimi.")

    temporary = tempfile.TemporaryDirectory(prefix="mask-data-edit-")
    source = Path(temporary.name) / f"source{extension}"
    size = 0
    try:
        with source.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Dosya 50 MB sınırını aşıyor.")
                destination.write(chunk)
        if size == 0:
            raise HTTPException(400, "Boş olmayan bir belge seçin.")
        _validate_signature(source, extension)
        session = await run_in_threadpool(inspect_file, source, extension, temporary)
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
    fmt = FORMATS[session.extension]
    try:
        output, result = await run_in_threadpool(
            apply_session,
            session,
            set(payload.approved_ids),
            [box.model_dump() for box in payload.manual_boxes],
        )
    except (MaskingError, OSError, ValueError, KeyError) as error:
        session.cleanup()
        raise HTTPException(422, str(error)) from error
    except Exception as error:  # noqa: BLE001
        session.cleanup()
        logger.exception("beklenmeyen uygulama hatası")
        raise HTTPException(500, describe(error)) from error

    counts = base64.urlsafe_b64encode(
        json.dumps(result["counts"], separators=(",", ":")).encode()
    ).decode()
    download_name = f"guvenli-{fmt.output_noun}{session.extension}"
    return FileResponse(
        output,
        media_type=fmt.media_type,
        filename=download_name,
        headers={
            "X-Mask-Redacted": str(result["redacted"]),
            "X-Mask-Counts": counts,
            "X-Mask-Review": "completed" if not result.get("manual_review_required", True) else "required",
            "X-Mask-Filename": download_name,
        },
        background=BackgroundTask(session.cleanup),
    )


@app.delete("/api/session/{session_id}")
def session_cancel(session_id: str) -> dict[str, bool]:
    session = STORE.pop(session_id)
    if session is not None:
        session.cleanup()
        return {"deleted": True}
    return {"deleted": False}


def main() -> None:
    configure_logging()
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False, log_level="warning")
