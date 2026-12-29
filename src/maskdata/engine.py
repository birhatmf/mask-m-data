"""Dosyayı aç, bulguları çıkar, kullanıcının kararlarıyla kaydet."""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import detect as det
from . import layout, ner, pages
from .fake import Faker
from .model import MaskError, Rect, Span, fold
from .office import OldSheet, Plain, Sheet, Word, group, masked
from .sql import Sql

READERS = {
    ".pdf": pages.Pdf, ".docx": Word, ".xlsx": Sheet, ".csv": Sheet, ".xls": OldSheet, ".sql": Sql, ".txt": Plain, ".md": Plain,
    **{e: pages.Picture for e in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp")},
}


@dataclass
class Job:
    name: str
    reader: object
    found: det.Found
    opt: det.Options
    codes: list[tuple[int, Rect, str]] = field(default_factory=list)

    @property
    def visual(self) -> bool:
        return hasattr(self.reader, "preview")

    @property
    def table(self) -> bool:
        """Sahte değer yazılabilen biçim mi?"""
        return isinstance(self.reader, (Sheet, OldSheet, Sql))

    @property
    def notes(self) -> list[str]:
        out, cols = self.safe_notes, self.found.open_columns
        return out[:-1] + [f"{out[-1]} Sütunlar: {', '.join(cols[:15])}{' …' if len(cols) > 15 else ''}"] if cols else out

    @property
    def safe_notes(self) -> list[str]:
        """Kayda yazılan uyarılar: sütun adı bile geçmez."""
        out = list(self.reader.doc.warnings)
        if not self.found.ner_ready:
            out.insert(0, "Ad tanıma modeli yüklü değil. Serbest metindeki adlar kaçabilir." if ner.get() is None else "Belgede İngilizce metin var ama İngilizce modeli yüklü değil. Adlar kaçabilir.")
        if not self.reader.doc.text.strip():
            out.append("Belgede okunabilir metin bulunamadı.")
        if self.found.open_columns:
            n = len(self.found.open_columns)
            out.append(f"{n} sütun onaylanmadığı için kapalı çıkar." if self.reader.doc.database else f"Kişisel veri içerip içermediği anlaşılamayan {n} sütun açık kaldı.")
        return out

    @property
    def needs_review(self) -> bool:
        return bool(self.notes or self.found.suspects)


def open_file(path: Path, opt: det.Options | None = None, password: str = "", name: str = "") -> Job:
    cls = READERS.get(path.suffix.lower())
    if cls is None:
        raise MaskError(f"{path.suffix or 'Bu'} biçimi desteklenmiyor. PDF, Word, Excel, görüntü veya metin dosyası seçin.")
    try:
        reader = cls(path, password)
    except MaskError:
        raise
    except Exception as exc:
        raise MaskError("Dosya açılamadı. Bozuk olabilir ya da uzantısı içeriğiyle uyuşmuyor.") from exc
    opt = opt or det.Options()
    return Job(name or path.name, reader, det.detect(reader.doc, opt), opt, list(getattr(reader, "codes", [])))


def open_manual(path: Path, password: str = "", name: str = "") -> Job:
    """Elle stüdyo için açar: kural, model ve OCR çalışmaz."""
    ext = path.suffix.lower()
    cls = pages.BlankPdf if ext == ".pdf" else pages.BlankPicture if READERS.get(ext) is pages.Picture else None
    if cls is None:
        raise MaskError("Elle stüdyo PDF ve görüntü açar. Diğer dosyaları Belge sekmesinden açın.")
    try:
        reader = cls(path, password)
    except MaskError:
        raise
    except Exception as exc:
        raise MaskError("Dosya açılamadı. Bozuk olabilir ya da uzantısı içeriğiyle uyuşmuyor.") from exc
    return Job(name or path.name, reader, det.Found([], [], True), det.Options())


def save_manual(job: Job, out: Path, boxes: list[tuple[int, Rect, str]], labels: bool = True) -> int:
    """Yalnızca elle çizilen kutuları kalıcı olarak kapatır. Kutular görünüm koordinatında (0..1) gelir."""
    if not boxes:
        raise MaskError("Önce en az bir kutu çizin.")
    regions = [(p, job.reader.from_view(p, r), label) for p, r, label in boxes]
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".maskdata-") as tmp:
        part = Path(tmp) / f"cikti{out.suffix}"
        job.reader.save(part, regions, labels)
        part.replace(out)
    return len(regions)


def rescan(job: Job) -> None:
    job.found = det.detect(job.reader.doc, job.opt)


def save(job: Job, out: Path, *, skip: set[tuple[int, int]] = frozenset(), extra: list[tuple[int, Rect]] = (), labels: bool = True, codes: bool = True, fake: bool = False) -> int:
    """Seçilen bulguları kalıcı olarak kapatır. Doğrulama geçmezse dosya yazılmaz."""
    spans = [s for s in job.found.spans if (s.start, s.end) not in skip]
    doc = job.reader.doc
    if job.visual:
        regions = []
        for s in spans:
            found = layout.rects(doc, s)
            if not found:
                raise MaskError(f"{s.label} alanının sayfadaki yeri bulunamadı. Çıktı oluşturulmadı.")
            regions += [(p, r, s.label) for p, r, _ in found]
        regions += list(job.codes) if codes else []
        regions += [(p, job.reader.from_view(p, r), "Kapatıldı") for p, r in extra]
        count = len(spans) + (len(job.codes) if codes else 0) + len(extra)
        payload = regions
    else:
        count, payload = len(spans), spans
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".maskdata-") as tmp:
        part = Path(tmp) / f"cikti{out.suffix}"
        if job.table and (fake or doc.database):
            faker = Faker() if fake or isinstance(job.reader, Sql) else None
            job.reader.save(part, payload, labels, faker)
            _verify_cells(job, part, spans, labels, faker)
        else:
            job.reader.save(part, payload, labels)
        if not isinstance(job.reader, pages.Picture) and not (job.table and (fake or doc.database)):
            _verify(job, part, spans, skip)
        part.replace(out)
    return count


def _verify_cells(job: Job, path: Path, spans: list[Span], labels: bool, faker) -> None:
    """Çıktıyı yeniden okur; her hücre beklenen değeri taşımalı. Satır sayısıyla doğru orantılıdır."""
    cls = type(job.reader)
    again = cls(path, dialect=job.reader.dialect) if path.suffix.lower() == ".csv" else cls(path)
    want = [c[3] for c in job.reader.cells]
    names = {a: name for a, _, name in job.reader.doc.cells}
    for i, mine in group(job.reader.cells, spans):
        start, end, _, value = job.reader.cells[i]
        want[i] = masked(value, start, end, mine, labels, faker, names.get(start, ""))
    if want != [c[3] for c in again.cells]:
        raise MaskError("Doğrulama geçmedi: çıktı beklenen değerleri taşımıyor. Dosya oluşturulmadı.")


def _verify(job: Job, path: Path, spans: list[Span], skip) -> None:
    """Çıktıyı bir kez okur; kapatılan ayırt edici değerlerden biri duruyorsa durdurur."""
    text = job.reader.doc.text
    kept = [fold(text[a:b]) for a, b in skip]
    values = {
        " ".join(fold(text[s.start:s.end]).split()) for s in spans
        if s.kind in {"TCKN", "IBAN", "CARD", "EMAIL", "PHONE"} or s.kind == "PERSON" and len(text[s.start:s.end].split()) > 1
    }
    values = {v for v in values if len(v) >= 6 and v not in kept}
    if path.suffix == ".pdf":
        import pymupdf

        with pymupdf.open(path) as pdf:
            body = "\n".join(p.get_text() for p in pdf)
    elif path.suffix == ".docx":
        body = Word(path).doc.text
    elif path.suffix == ".xls":
        body = OldSheet(path).doc.text
    elif path.suffix in (".xlsx", ".csv"):
        body = Sheet(path).doc.text
    else:
        body = path.read_text(encoding="utf-8")
    low = " ".join(fold(body).split())
    if any(re.search(rf"(?<!\w){re.escape(v)}(?!\w)", low) for v in values):
        raise MaskError("Doğrulama geçmedi: kapatılan bir bilgi çıktıda duruyor. Dosya oluşturulmadı.")


def output_name(name: str) -> str:
    p = Path(name)
    return f"{p.stem}-maskeli{p.suffix}"
