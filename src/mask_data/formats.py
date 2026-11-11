from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .docx import mask_docx
from .image import mask_image
from .pdf import mask_pdf
from .textdoc import mask_text_file
from .xls import mask_xls
from .xlsx import mask_xlsm, mask_xlsx

SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XLS = "application/vnd.ms-excel"
XLSM = "application/vnd.ms-excel.sheet.macroEnabled.12"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(frozen=True, slots=True)
class Format:
    extension: str
    masker: Callable[[Path, Path], dict]
    media_type: str
    category: str
    output_noun: str
    magic: tuple[bytes, ...] | None = None


FORMATS: dict[str, Format] = {
    ".pdf": Format(".pdf", mask_pdf, "application/pdf", "pdf", "rapor", (b"%PDF-",)),
    ".xlsx": Format(".xlsx", mask_xlsx, SHEET, "spreadsheet", "veri", (b"PK\x03\x04",)),
    ".xlsm": Format(".xlsm", mask_xlsm, XLSM, "spreadsheet", "veri", (b"PK\x03\x04",)),
    ".xls": Format(".xls", mask_xls, XLS, "spreadsheet", "veri", (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)),
    ".docx": Format(".docx", mask_docx, WORD, "office", "belge", (b"PK\x03\x04",)),
    ".jpg": Format(".jpg", mask_image, "image/jpeg", "image", "goruntu", (b"\xff\xd8\xff",)),
    ".jpeg": Format(".jpeg", mask_image, "image/jpeg", "image", "goruntu", (b"\xff\xd8\xff",)),
    ".png": Format(".png", mask_image, "image/png", "image", "goruntu", (b"\x89PNG\r\n\x1a\n",)),
    ".tiff": Format(".tiff", mask_image, "image/tiff", "image", "goruntu", (b"II*\x00", b"MM\x00*")),
    ".tif": Format(".tif", mask_image, "image/tiff", "image", "goruntu", (b"II*\x00", b"MM\x00*")),
    ".bmp": Format(".bmp", mask_image, "image/bmp", "image", "goruntu", (b"BM",)),
    ".webp": Format(".webp", mask_image, "image/webp", "image", "goruntu", (b"RIFF",)),
    ".txt": Format(".txt", mask_text_file, "text/plain", "text", "metin"),
    ".md": Format(".md", mask_text_file, "text/markdown", "text", "metin"),
    ".csv": Format(".csv", mask_text_file, "text/csv", "text", "metin"),
    ".tsv": Format(".tsv", mask_text_file, "text/tab-separated-values", "text", "metin"),
    ".json": Format(".json", mask_text_file, "application/json", "text", "metin"),
    ".html": Format(".html", mask_text_file, "text/html", "text", "metin"),
    ".xml": Format(".xml", mask_text_file, "application/xml", "text", "metin"),
    ".rtf": Format(".rtf", mask_text_file, "application/rtf", "text", "metin"),
}

SUPPORTED_SUFFIXES = frozenset(FORMATS)
MASKERS = {extension: fmt.masker for extension, fmt in FORMATS.items()}
ACCEPT = ",".join(sorted(FORMATS))
CATEGORIES: dict[str, list[str]] = {}
for _extension, _format in FORMATS.items():
    CATEGORIES.setdefault(_format.category, []).append(_extension)
