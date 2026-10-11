from __future__ import annotations

import base64
import json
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

from .pdf import MaskingError, mask_pdf
from .xlsx import mask_xlsx


STATIC = Path(__file__).with_name("static")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MASKERS = {".pdf": mask_pdf, ".xlsx": mask_xlsx}
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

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


def _validate_signature(path: Path, extension: str) -> None:
    with path.open("rb") as source:
        signature = source.read(5)
    if extension == ".pdf" and not signature.startswith(b"%PDF-"):
        raise HTTPException(415, "Seçilen dosya geçerli bir PDF değil.")
    if extension == ".xlsx" and not signature.startswith(b"PK"):
        raise HTTPException(415, "Seçilen dosya geçerli bir XLSX çalışma kitabı değil.")


@app.post("/mask", response_class=FileResponse)
async def mask(file: Annotated[UploadFile, File(description="PDF or XLSX hospital report")]):
    extension = Path(file.filename or "").suffix.lower()
    masker = MASKERS.get(extension)
    if masker is None:
        raise HTTPException(415, "Yalnızca PDF ve XLSX dosyaları destekleniyor.")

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
            raise HTTPException(400, "Boş olmayan bir PDF veya XLSX dosyası seçin.")
        _validate_signature(source, extension)
        result = masker(source, output)
    except HTTPException:
        temporary.cleanup()
        raise
    except (MaskingError, OSError, ValueError, BadZipFile, InvalidFileException, KeyError) as error:
        temporary.cleanup()
        raise HTTPException(422, str(error)) from error
    except Exception:
        temporary.cleanup()
        raise
    finally:
        await file.close()

    counts = base64.urlsafe_b64encode(
        json.dumps(result["counts"], separators=(",", ":")).encode()
    ).decode()
    download_name = (
        "guvenli-hastane-raporu.pdf" if extension == ".pdf" else "guvenli-hastane-verisi.xlsx"
    )
    return FileResponse(
        output,
        media_type=MEDIA_TYPES[extension],
        filename=download_name,
        headers={
            "X-Mask-Redacted": str(result["redacted"]),
            "X-Mask-Counts": counts,
            "X-Mask-Review": "required",
        },
        background=BackgroundTask(temporary.cleanup),
    )


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False, log_level="warning")
