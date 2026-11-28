from __future__ import annotations

import atexit
import logging
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .core import MaskPolicy, MaskingError, confidence_band, report
from .formats import FORMATS
from .image import SAVE_FORMAT, _barcode_rectangles as image_barcodes, _save_clean_image
from .layout import group_rectangles
from . import ocr
from .pdf import (
    _barcode_rectangles as pdf_barcodes,
    _extract,
    _strip_hidden_content,
    _verify_pdf,
    detect_spatial_document,
)

logger = logging.getLogger(__name__)

SESSION_TTL_SECONDS = 15 * 60
_REAPER_INTERVAL_SECONDS = 60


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
    sandwich_pages: set[int] = field(default_factory=set)
    ocr_pages: set[int] = field(default_factory=set)
    pdf_password: str = ""
    mode: str = "auto"  # "auto" | "manual"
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
        self._reaper_started = False

    def _ensure_reaper(self) -> None:
        if self._reaper_started:
            return
        self._reaper_started = True

        def _loop() -> None:
            while True:
                time.sleep(_REAPER_INTERVAL_SECONDS)
                with self._lock:
                    self._purge_expired()

        thread = threading.Thread(target=_loop, name="mask-data-session-reaper", daemon=True)
        thread.start()

    def _purge_expired(self) -> None:
        now = time.monotonic()
        expired = [sid for sid, sess in self._sessions.items() if now - sess.created_at > self._ttl]
        for sid in expired:
            sess = self._sessions.pop(sid, None)
            if sess:
                sess.cleanup()

    def clear_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for sess in sessions:
            sess.cleanup()

    def add(self, session: EditorSession) -> None:
        with self._lock:
            self._ensure_reaper()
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
atexit.register(STORE.clear_all)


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


def _inspect_pdf(
    session_id: str,
    temp_path: Path,
    source: Path,
    *,
    policy: MaskPolicy | None = None,
    auto_detect: bool = True,
) -> tuple[list[dict], list[EditorFinding], set[int], set[int]]:
    active_policy = policy or MaskPolicy()
    pages_meta: list[dict] = []
    editor_findings: list[EditorFinding] = []
    sandwich_pages: set[int] = set()
    ocr_pages: set[int] = set()

    with pymupdf.open(source) as doc:
        if doc.needs_pass:
            if not active_policy.pdf_password or not doc.authenticate(active_policy.pdf_password):
                raise MaskingError("Parola korumalı PDF açılamadı; doğru PDF parolasını girin.")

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

        if not auto_detect:
            # Bağımsız manuel stüdyo modu: sıfır otomatik tespit/OCR gürültüsü, anında temiz tuval!
            # Yalnızca sandwich PDF'lerde gizli 3 Tr katmanı varsa kaydet ki apply sırasında sızıntı olmasın.
            for page_num, page in enumerate(doc):
                try:
                    stream = page.read_contents()
                    if page.get_images(full=True) and (b" 3 Tr" in stream or b"\n3 Tr" in stream):
                        sandwich_pages.add(page_num)
                except Exception:  # noqa: BLE001
                    pass
            return pages_meta, editor_findings, sandwich_pages, ocr_pages

        text, boxes = _extract(doc, sandwich_pages=sandwich_pages)
        ocr_pages = {box.page for box in boxes if box.source == "ocr"}
        findings = detect_spatial_document(text, boxes, policy=active_policy)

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
    return pages_meta, editor_findings, sandwich_pages, ocr_pages


def _inspect_image(
    session_id: str,
    temp_path: Path,
    source: Path,
    *,
    policy: MaskPolicy | None = None,
    auto_detect: bool = True,
) -> tuple[list[dict], list[EditorFinding]]:
    from PIL import Image, ImageOps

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
    if not auto_detect:
        return pages_meta, []

    if not ocr.available():
        raise MaskingError("Görüntü maskeleme için OCR gerekir; 'pip install -e .[ocr]' kurun.")
    text, boxes = ocr.ocr_boxes(image)
    findings = detect_spatial_document(text, boxes, policy=policy)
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


def inspect_file(
    source: Path,
    extension: str,
    temp_dir: tempfile.TemporaryDirectory,
    *,
    policy: MaskPolicy | None = None,
    auto_detect: bool = True,
) -> EditorSession:
    fmt = FORMATS.get(extension)
    if fmt is None:
        raise MaskingError("Desteklenmeyen dosya biçimi.")
    session_id = uuid.uuid4().hex
    temp_path = Path(temp_dir.name)
    sandwich_pages: set[int] = set()
    ocr_pages: set[int] = set()
    if fmt.category == "pdf":
        pages_meta, findings, sandwich_pages, ocr_pages = _inspect_pdf(
            session_id,
            temp_path,
            source,
            policy=policy,
            auto_detect=auto_detect,
        )
    elif fmt.category == "image":
        pages_meta, findings = _inspect_image(
            session_id,
            temp_path,
            source,
            policy=policy,
            auto_detect=auto_detect,
        )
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
        sandwich_pages=sandwich_pages,
        ocr_pages=ocr_pages,
        pdf_password=(policy.pdf_password if policy else ""),
        mode="auto" if auto_detect else "manual",
    )
    STORE.add(session)
    return session


def apply_session(
    session: EditorSession,
    approved_ids: set[str],
    manual_boxes: list[dict],
    *,
    stamp_labels: bool = False,
) -> tuple[Path, dict[str, object]]:
    output = Path(session.temp_dir.name) / f"safe{session.extension}"
    findings_by_id = {item.id: item for item in session.findings}
    selected_findings = [item for fid, item in findings_by_id.items() if fid in approved_ids]

    counts: dict[str, int] = {}
    redacted_regions: list[tuple[int, pymupdf.Rect]] = []
    if session.category == "pdf":
        with pymupdf.open(session.source) as doc:
            if doc.needs_pass and session.pdf_password:
                doc.authenticate(session.pdf_password)
            # Sandwich PDF'lerde kayık koordinatlı gizli 3 Tr katmanını önce temizle
            for page_number in sorted(session.sandwich_pages):
                if 0 <= page_number < len(doc):
                    pg = doc[page_number]
                    pg.add_redact_annot(pg.rect, fill=False)
                    pg.apply_redactions(
                        images=pymupdf.PDF_REDACT_IMAGE_NONE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                    )
            for item in selected_findings:
                page = doc[item.page]
                w, h = float(page.rect.width), float(page.rect.height)
                for nx0, ny0, nx1, ny1 in item.rects:
                    box = pymupdf.Rect(nx0 * w, ny0 * h, nx1 * w, ny1 * h)
                    if stamp_labels:
                        page.add_redact_annot(box, text=f"[{item.kind}]", text_color=(1, 1, 1), fill=(0, 0, 0), fontsize=7)
                    else:
                        page.add_redact_annot(box, fill=(0, 0, 0))
                    redacted_regions.append((item.page, box))
                counts[item.kind] = counts.get(item.kind, 0) + 1
            for manual in manual_boxes:
                page_num = int(manual.get("page", 0))
                if 0 <= page_num < len(doc):
                    page = doc[page_num]
                    w, h = float(page.rect.width), float(page.rect.height)
                    nx0, ny0, nx1, ny1 = manual["rect"]
                    box = pymupdf.Rect(nx0 * w, ny0 * h, nx1 * w, ny1 * h)
                    kind = str(manual.get("kind") or "MANUAL").upper()
                    label_text = str(manual.get("label") or f"[{kind}]")
                    if stamp_labels:
                        page.add_redact_annot(box, text=label_text, text_color=(1, 1, 1), fill=(0, 0, 0), fontsize=7)
                    else:
                        page.add_redact_annot(box, fill=(0, 0, 0))
                    redacted_regions.append((page_num, box))
                    counts[kind] = counts.get(kind, 0) + 1
            for page in doc:
                page.apply_redactions()
            _strip_hidden_content(doc)
            doc.save(output, garbage=4, clean=True, deflate=True)

        # Editörden çıkan PDF'i de güvenlik doğrulamasından geçir
        if redacted_regions and not stamp_labels:
            _leftovers, _rem_codes, rem_regions, _ = _verify_pdf(
                output,
                [],
                redacted_regions,
                check_barcodes=False,
                ocr_pages=session.ocr_pages,
            )
            if rem_regions:
                output.unlink(missing_ok=True)
                raise MaskingError("Çıktı doğrulaması başarısız (temizlenmemiş bölge); güvenli olmayan çıktı silindi.")
    elif session.category == "image":
        from PIL import Image, ImageDraw, ImageOps

        save_format = SAVE_FORMAT[session.extension]
        with Image.open(session.source) as opened:
            # KRİTİK: _inspect_image ile birebir aynı EXIF yönlendirmesini uygula
            image = ImageOps.exif_transpose(opened).convert("RGB")
        w, h = float(image.width), float(image.height)
        draw = ImageDraw.Draw(image)
        for item in selected_findings:
            for nx0, ny0, nx1, ny1 in item.rects:
                rect = (nx0 * w, ny0 * h, nx1 * w, ny1 * h)
                draw.rectangle(rect, fill=(0, 0, 0))
                if stamp_labels:
                    draw.text((rect[0] + 3, rect[1] + 2), f"[{item.kind}]", fill=(255, 255, 255))
            counts[item.kind] = counts.get(item.kind, 0) + 1
        for manual in manual_boxes:
            nx0, ny0, nx1, ny1 = manual["rect"]
            rect = (nx0 * w, ny0 * h, nx1 * w, ny1 * h)
            kind = str(manual.get("kind") or "MANUAL").upper()
            label_text = str(manual.get("label") or f"[{kind}]")
            draw.rectangle(rect, fill=(0, 0, 0))
            if stamp_labels:
                draw.text((rect[0] + 3, rect[1] + 2), label_text, fill=(255, 255, 255))
            counts[kind] = counts.get(kind, 0) + 1
        _save_clean_image(image, output, save_format)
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
    result["mode"] = session.mode
    return output, result
