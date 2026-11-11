from __future__ import annotations

import base64
import json
import logging
import tempfile
from zipfile import BadZipFile
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openpyxl.utils.exceptions import InvalidFileException
from starlette.background import BackgroundTask

from .core import MaskingError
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
        result = fmt.masker(source, output)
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


def main() -> None:
    configure_logging()
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False, log_level="warning")
