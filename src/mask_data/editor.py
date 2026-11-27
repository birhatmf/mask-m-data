from __future__ import annotations

import logging
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .core import MaskingError, confidence_band, detect, repeat_findings, report
from .formats import FORMATS
from .image import SAVE_FORMAT, _barcode_rectangles as image_barcodes
from .layout import group_rectangles, spatial_kv_findings
from . import ocr
from .pdf import (
    _barcode_rectangles as pdf_barcodes,
    _column_findings,
    _extract,
    _strip_hidden_content,
    _table_findings,
    _time_attached_names,
)

logger = logging.getLogger(__name__)

SESSION_TTL_SECONDS = 15 * 60


@dataclass
class EditorFinding:
    id: str
    page: int
    rects: list[list[float]]  # normalized [x0, y0, x1, y1] in 0..1
    kind: str
    confidence: float
    band: str
    source: str
    rule_id: str
    selected: bool
    location: str = ""


@dataclass
class EditorSession:
    session_id: str
    temp_dir: tempfile.TemporaryDirectory
    source: Path
    extension: str
    category: str
    created_at: float
    pages: list[dict] = field(default_factory=list)
    findings: list[EditorFinding] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def cleanup(self) -> None:
        try:
            self.temp_dir.cleanup()
        except OSError:
            pass


class SessionStore:
    def __init__(self, ttl_seconds: int = SESSION_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._sessions: dict[str, EditorSession] = {}
        self._lock = threading.Lock()

    def _purge_expired(self) -> None:
        now = time.monotonic()
        expired = [sid for sid, sess in self._sessions.items() if now - sess.created_at > self._ttl]
        for sid in expired:
            sess = self._sessions.pop(sid, None)
            if sess:
                sess.cleanup()

    def add(self, session: EditorSession) -> None:
        with self._lock:
            self._purge_expired()
            self._sessions[session.session_id] = session

    def get(self, session_id: str) -> EditorSession | None:
        with self._lock:
            self._purge_expired()
            return self._sessions.get(session_id)

    def pop(self, session_id: str) -> EditorSession | None:
        with self._lock:
            self._purge_expired()
            return self._sessions.pop(session_id, None)


STORE = SessionStore()


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _norm_rect(rect: tuple[float, float, float, float], width: float, height: float) -> list[float]:
    w = max(1.0, width)
    h = max(1.0, height)
    return [
        round(_clamp01(rect[0] / w), 5),
        round(_clamp01(rect[1] / h), 5),
        round(_clamp01(rect[2] / w), 5),
        round(_clamp01(rect[3] / h), 5),
    ]


def _inspect_pdf(session_id: str, temp_path: Path, source: Path) -> tuple[list[dict], list[EditorFinding]]:
    pages_meta: list[dict] = []
    editor_findings: list[EditorFinding] = []
    with pymupdf.open(source) as doc:
        if doc.needs_pass:
            raise MaskingError("Parola korumalı PDF dosyaları henüz desteklenmiyor.")
        text, boxes = _extract(doc)
        findings = repeat_findings(
            text,
            detect(text)
            + _table_findings(text, boxes)
            + _column_findings(text, boxes)
            + _time_attached_names(text)
            + spatial_kv_findings(text, boxes),
        )
        page_dims: dict[int, tuple[float, float]] = {}
        for page_num, page in enumerate(doc):
            w, h = float(page.rect.width), float(page.rect.height)
            page_dims[page_num] = (w, h)
            scale = min(2.0, 1400.0 / max(w, h, 1.0))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            preview_path = temp_path / f"page_{page_num}.png"
            pix.save(preview_path)
            pages_meta.append(
                {
                    "page": page_num,
                    "width": pix.width,
                    "height": pix.height,
                    "url": f"/api/session/{session_id}/page/{page_num}",
                }
            )

        for idx, finding in enumerate(findings):
            rects_by_page = group_rectangles(finding, boxes, mode="auto")
            if not rects_by_page:
                continue
            by_page: dict[int, list[list[float]]] = {}
            for page_num, rect in rects_by_page:
                w, h = page_dims[page_num]
                by_page.setdefault(page_num, []).append(_norm_rect(rect, w, h))
            for page_num, norm_rects in by_page.items():
                conf = round(finding.confidence, 2)
                editor_findings.append(
                    EditorFinding(
                        id=f"f_{idx}_{page_num}",
                        page=page_num,
                        rects=norm_rects,
                        kind=finding.kind,
                        confidence=conf,
                        band=confidence_band(conf),
                        source=finding.source,
                        rule_id=finding.rule_id,
                        selected=conf >= 0.55,
                        location=f"Sayfa {page_num + 1}",
                    )
                )

        barcode_idx = 0
        for page_num, page in enumerate(doc):
            w, h = page_dims[page_num]
            for rect in pdf_barcodes(page):
                editor_findings.append(
                    EditorFinding(
                        id=f"b_{barcode_idx}_{page_num}",
                        page=page_num,
                        rects=[_norm_rect((rect.x0, rect.y0, rect.x1, rect.y1), w, h)],
                        kind="BARCODE",
                        confidence=0.98,
                        band="high",
                        source="zxing",
                        rule_id="barcode",
                        selected=True,
                        location=f"Sayfa {page_num + 1}",
                    )
                )
                barcode_idx += 1
    return pages_meta, editor_findings


def _inspect_image(session_id: str, temp_path: Path, source: Path) -> tuple[list[dict], list[EditorFinding]]:
    from PIL import Image, ImageOps

    if not ocr.available():
        raise MaskingError("Görüntü maskeleme için OCR gerekir; 'pip install -e .[ocr]' kurun.")
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
    w, h = float(image.width), float(image.height)
    preview_path = temp_path / "page_0.png"
    image.save(preview_path, format="PNG")
    pages_meta = [
        {
            "page": 0,
            "width": image.width,
            "height": image.height,
            "url": f"/api/session/{session_id}/page/0",
        }
    ]
    text, boxes = ocr.ocr_boxes(image)
    findings = repeat_findings(
        text,
        detect(text)
        + _table_findings(text, boxes)
        + _column_findings(text, boxes)
        + _time_attached_names(text)
        + spatial_kv_findings(text, boxes),
    )
    editor_findings: list[EditorFinding] = []
    for idx, finding in enumerate(findings):
        rects = [_norm_rect(rect, w, h) for _p, rect in group_rectangles(finding, boxes, mode="pad")]
        if not rects:
            continue
        conf = round(finding.confidence, 2)
        editor_findings.append(
            EditorFinding(
                id=f"f_{idx}_0",
                page=0,
                rects=rects,
                kind=finding.kind,
                confidence=conf,
                band=confidence_band(conf),
                source=finding.source,
                rule_id=finding.rule_id,
                selected=conf >= 0.55,
                location="Görsel",
            )
        )
    for b_idx, rect in enumerate(image_barcodes(image)):
        editor_findings.append(
            EditorFinding(
                id=f"b_{b_idx}_0",
                page=0,
                rects=[_norm_rect(rect, w, h)],
                kind="BARCODE",
                confidence=0.98,
                band="high",
                source="zxing",
                rule_id="barcode",
                selected=True,
                location="Görsel",
            )
        )
    return pages_meta, editor_findings


def inspect_file(source: Path, extension: str, temp_dir: tempfile.TemporaryDirectory) -> EditorSession:
    fmt = FORMATS.get(extension)
    if fmt is None:
        raise MaskingError("Desteklenmeyen dosya biçimi.")
    session_id = uuid.uuid4().hex
    temp_path = Path(temp_dir.name)
    if fmt.category == "pdf":
        pages_meta, findings = _inspect_pdf(session_id, temp_path, source)
    elif fmt.category == "image":
        pages_meta, findings = _inspect_image(session_id, temp_path, source)
    else:
        pages_meta, findings = [], []
    session = EditorSession(
        session_id=session_id,
        temp_dir=temp_dir,
        source=source,
        extension=extension,
        category=fmt.category,
        created_at=time.monotonic(),
        pages=pages_meta,
        findings=findings,
    )
    STORE.add(session)
    return session


def apply_session(
    session: EditorSession,
    approved_ids: set[str],
    manual_boxes: list[dict],
) -> tuple[Path, dict[str, object]]:
    output = Path(session.temp_dir.name) / f"safe{session.extension}"
    findings_by_id = {item.id: item for item in session.findings}
    selected_findings = [item for fid, item in findings_by_id.items() if fid in approved_ids]

    counts: dict[str, int] = {}
    if session.category == "pdf":
        with pymupdf.open(session.source) as doc:
            for item in selected_findings:
                page = doc[item.page]
                w, h = float(page.rect.width), float(page.rect.height)
                for nx0, ny0, nx1, ny1 in item.rects:
                    page.add_redact_annot(pymupdf.Rect(nx0 * w, ny0 * h, nx1 * w, ny1 * h), fill=(0, 0, 0))
                counts[item.kind] = counts.get(item.kind, 0) + 1
            for manual in manual_boxes:
                page_num = int(manual.get("page", 0))
                if 0 <= page_num < len(doc):
                    page = doc[page_num]
                    w, h = float(page.rect.width), float(page.rect.height)
                    nx0, ny0, nx1, ny1 = manual["rect"]
                    page.add_redact_annot(pymupdf.Rect(nx0 * w, ny0 * h, nx1 * w, ny1 * h), fill=(0, 0, 0))
                    kind = str(manual.get("kind") or "MANUAL").upper()
                    counts[kind] = counts.get(kind, 0) + 1
            for page in doc:
                page.apply_redactions()
            _strip_hidden_content(doc)
            doc.save(output, garbage=4, clean=True, deflate=True)
    elif session.category == "image":
        from PIL import Image, ImageDraw

        save_format = SAVE_FORMAT[session.extension]
        with Image.open(session.source) as opened:
            image = opened.convert("RGB")
        w, h = float(image.width), float(image.height)
        draw = ImageDraw.Draw(image)
        for item in selected_findings:
            for nx0, ny0, nx1, ny1 in item.rects:
                draw.rectangle((nx0 * w, ny0 * h, nx1 * w, ny1 * h), fill=(0, 0, 0))
            counts[item.kind] = counts.get(item.kind, 0) + 1
        for manual in manual_boxes:
            nx0, ny0, nx1, ny1 = manual["rect"]
            draw.rectangle((nx0 * w, ny0 * h, nx1 * w, ny1 * h), fill=(0, 0, 0))
            kind = str(manual.get("kind") or "MANUAL").upper()
            counts[kind] = counts.get(kind, 0) + 1
        image.save(output, format=save_format)
    else:
        fmt = FORMATS[session.extension]
        result = fmt.masker(session.source, output)
        return output, result

    total = sum(counts.values())
    rejected_count = len(session.findings) - len(selected_findings)
    result = report(session.category, session.source, output, [])
    result["redacted"] = total
    result["counts"] = dict(sorted(counts.items()))
    result["manual_added"] = len(manual_boxes)
    result["user_rejected"] = rejected_count
    result["manual_review_required"] = False
    return output, result
