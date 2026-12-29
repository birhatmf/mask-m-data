"""Yerel sunucu. Yalnızca bu bilgisayardan, yalnızca kendi sayfasından gelen istekleri kabul eder."""
from __future__ import annotations

import io
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from . import __version__, clip, detect, engine, kayit, layout, ner, sagtik, settings
from .model import MaskError

UI = Path(__file__).parent / "ui"
LIMIT = 80 * 1024 * 1024
TTL = 45 * 60
TOKEN = secrets.token_urlsafe(24)
app = FastAPI(title="Maskingmydata", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
_jobs: dict[str, dict] = {}
_batches: dict[str, dict] = {}
BATCH_LIMIT = 500
_lock = threading.Lock()
_work = threading.Lock()      # model ve OCR aynı anda tek iş yapar


@app.middleware("http")
async def guard(request: Request, call_next):
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    if host not in ("127.0.0.1", "localhost", "testserver"):
        return JSONResponse({"detail": "Yalnızca bu bilgisayardan açılabilir."}, 403)
    if request.url.path.startswith("/api/"):
        given = request.headers.get("x-maskdata") or request.cookies.get("maskdata") if request.method == "GET" else request.headers.get("x-maskdata")
        if not secrets.compare_digest(given or "", TOKEN):
            return JSONResponse({"detail": "Oturum geçersiz. Sayfayı yenileyin."}, 403)
    res = await call_next(request)
    res.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "no-referrer"
    res.headers["Cache-Control"] = "no-store"
    return res


@app.exception_handler(MaskError)
async def explain(_, exc: MaskError):
    return JSONResponse({"detail": str(exc)}, 422)


@app.get("/")
def home():
    page = (UI / "index.html").read_text(encoding="utf-8").replace("%TOKEN%", TOKEN)
    res = Response(page, media_type="text/html; charset=utf-8")
    res.set_cookie("maskdata", TOKEN, httponly=True, samesite="strict")
    return res


@app.get("/ui/{name}")
def asset(name: str):
    path = (UI / name).resolve()
    if path.parent != UI.resolve() or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/api/state")
def state():
    return {"ner": ner.model_dir() is not None, "kinds": detect.KINDS, "settings": settings.load(), "user": kayit.user(), "formats": sorted(engine.READERS)}


@app.put("/api/settings")
def put_settings(data: dict):
    return settings.store({k: v for k, v in data.items() if k != "columns"})      # sütun kararı yalnızca /api/column ile verilir


def _purge(everything: bool = False) -> None:
    now = time.monotonic()
    with _lock:
        for key in [k for k, v in _jobs.items() if everything or now - v["t"] > TTL]:
            shutil.rmtree(_jobs.pop(key)["dir"], ignore_errors=True)
        for key in [k for k, v in _batches.items() if everything or now - v["t"] > TTL]:
            shutil.rmtree(_batches.pop(key)["dir"], ignore_errors=True)


def _get(key: str) -> dict:
    _purge()
    with _lock:
        if key not in _jobs:
            raise HTTPException(404, "Belge kapanmış. Dosyayı yeniden bırakın.")
        _jobs[key]["t"] = time.monotonic()
        return _jobs[key]


def _view(key: str, job: engine.Job) -> dict:
    text = job.reader.doc.text

    def pack(s, suspect=False):
        d = {"start": s.start, "end": s.end, "kind": s.kind, "label": s.label, "why": s.why, "text": text[s.start:s.end], "suspect": suspect}
        if job.visual:
            d["rects"] = [[p, *job.reader.to_view(p, r)] for p, r, _ in layout.rects(job.reader.doc, s)]
        return d

    out = {
        "id": key, "name": job.name, "visual": job.visual, "notes": job.notes,
        "spans": [pack(s) for s in job.found.spans], "suspects": [pack(s, True) for s in job.found.suspects],
        "codes": len(job.codes), "table": job.table, "columns": job.found.columns, "sql": isinstance(job.reader, engine.Sql),
    }
    if job.visual:
        out["pages"] = [{"w": w, "h": h} for w, h in job.reader.sizes]
        out["code_rects"] = [[p, *job.reader.to_view(p, r), label] for p, r, label in job.codes]
    else:
        out["text"] = text
    return out


async def _receive(file: UploadFile, opener) -> tuple[str, engine.Job]:
    """Yüklenen dosyayı geçici klasöre yazar, açar ve oturuma ekler."""
    _purge()
    name = Path(file.filename or "belge").name
    folder = Path(tempfile.mkdtemp(prefix="maskdata-"))
    try:
        path = folder / f"kaynak{Path(name).suffix.lower()}"
        size = 0
        with path.open("wb") as out:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > LIMIT:
                    raise MaskError("Dosya 80 MB sınırını aşıyor. Belgeyi bölüp yeniden deneyin.")
                out.write(chunk)
        if not size:
            raise MaskError("Dosya boş. Başka bir belge seçin.")

        def work():
            with _work:
                return opener(path, name)

        job = await run_in_threadpool(work)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    key = secrets.token_urlsafe(9)
    with _lock:
        _jobs[key] = {"job": job, "dir": folder, "t": time.monotonic()}
    return key, job


@app.post("/api/open")
async def open_(file: UploadFile = File(...), password: str = Form("")):
    return _view(*await _receive(file, lambda path, name: engine.open_file(path, settings.options(), password, name)))


@app.post("/api/studio")
async def studio_open(file: UploadFile = File(...), password: str = Form("")):
    key, job = await _receive(file, lambda path, name: engine.open_manual(path, password, name))
    return {"id": key, "name": job.name, "pages": [{"w": w, "h": h} for w, h in job.reader.sizes]}


class StudioBox(BaseModel):
    page: int
    rect: tuple[float, float, float, float]
    label: str = ""


class StudioSave(BaseModel):
    boxes: list[StudioBox]
    labels: bool = True


@app.post("/api/studio/save/{key}")
def studio_save(key: str, body: StudioSave):
    item = _get(key)
    job = item["job"]
    if not job.visual:
        raise HTTPException(404)
    name = engine.output_name(job.name)
    out = Path(item["dir"]) / f"cikti{Path(name).suffix.lower()}"
    boxes = [(b.page, tuple(min(1.0, max(0.0, v)) for v in b.rect), b.label.strip()[:28]) for b in body.boxes if 0 <= b.page < len(job.reader.sizes)]
    with _work:
        count = engine.save_manual(job, out, boxes, body.labels)
        data = out.read_bytes()
        out.unlink()
    no = kayit.add(job, "studyo", _source(item), data, boxes=[b[2] for b in boxes])
    return _download(data, name, count, [no])


class Toggle(BaseModel):
    on: bool


@app.get("/api/sagtik")
def menu_state():
    return {"supported": sagtik.supported(), "installed": sagtik.installed()}


@app.post("/api/sagtik")
def menu_set(body: Toggle):
    sagtik.install() if body.on else sagtik.uninstall()
    return menu_state()


@app.get("/api/page/{key}/{n}")
def page(key: str, n: int):
    job = _get(key)["job"]
    if not job.visual or not 0 <= n < len(job.reader.sizes):
        raise HTTPException(404)
    with _work:
        return Response(job.reader.preview(n), media_type="image/png")


class Term(BaseModel):
    text: str
    keep: bool = False
    remember: bool = False


@app.post("/api/term/{key}")
def term(key: str, body: Term):
    """Bir ifadeyi belgenin tamamında kapatır ya da açık bırakır; istenirse hatırlar."""
    word = " ".join(body.text.split())
    if not 2 <= len(word) <= 80:
        raise MaskError("2 ile 80 karakter arasında bir ifade seçin.")
    item = _get(key)
    job = item["job"]
    before = (list(job.opt.always), list(job.opt.keep))
    add, drop = (job.opt.keep, job.opt.always) if body.keep else (job.opt.always, job.opt.keep)
    if word in drop:
        drop.remove(word)
    if word not in add:
        add.append(word)
    learned = None
    if body.remember:
        s = settings.load()
        learned = (word, {k: word in s[k] for k in ("always", "keep")})
        a, b = ("keep", "always") if body.keep else ("always", "keep")
        settings.store({a: s[a] + [word], b: [x for x in s[b] if x != word]})
    item.setdefault("terms", []).append((*before, learned))
    with _work:
        engine.rescan(job)
    return _view(key, job)


@app.post("/api/term/{key}/undo")
def term_undo(key: str):
    """Son "her yerde kapat" işlemini, hatırlatılan ifadeyle birlikte geri alır."""
    item = _get(key)
    job = item["job"]
    if not item.get("terms"):
        raise HTTPException(409, "Geri alınacak ifade yok.")
    job.opt.always[:], job.opt.keep[:], learned = item["terms"].pop()
    if learned:
        word, had = learned
        s = settings.load()
        settings.store({k: [x for x in s[k] if x != word] + ([word] if had[k] else []) for k in had})
    with _work:
        engine.rescan(job)
    return _view(key, job)


class Column(BaseModel):
    key: str
    open: bool | None = None


@app.post("/api/column/{key}")
def column(key: str, body: Column):
    """Sütunu açık ya da kapalı onaylar. Karar saklanır ve açık duran bütün belgelere uygulanır."""
    job = _get(key)["job"]
    if body.key not in {c["key"] for c in job.found.columns}:
        raise HTTPException(404, "Bu sütun belgede yok.")
    with _work:
        settings.decide(body.key, body.open)
        with _lock:
            opened = [item["job"] for item in _jobs.values()]
        for other in opened:
            if any(c["key"] == body.key for c in other.found.columns):
                other.opt.columns = settings.options().columns
                engine.rescan(other)
    return _view(key, job)


class SaveBody(BaseModel):
    skip: list[tuple[int, int]] = []
    extra: list[tuple[int, float, float, float, float]] = []
    labels: bool = True
    codes: bool = True
    fake: bool = False          # tabloda etiket yerine gerçekçi sahte değer
    looked: list[str] = []      # emin olunmayanlardan bakılıp açık bırakılanlar


class ZipItem(SaveBody):
    id: str


def _source(item: dict) -> Path:
    return next(Path(item["dir"]).glob("kaynak*"))


def _masked(key: str, body: SaveBody) -> tuple[bytes, str, int, object]:
    item = _get(key)
    job = item["job"]
    name = engine.output_name(job.name)
    out = Path(item["dir"]) / f"cikti{Path(name).suffix.lower()}"
    extra = [(e[0], tuple(min(1.0, max(0.0, v)) for v in e[1:])) for e in body.extra if job.visual and 0 <= e[0] < len(job.reader.sizes)]
    with _work:
        skip = {tuple(s) for s in body.skip}
        count = engine.save(job, out, skip=skip, extra=extra, labels=body.labels, codes=body.codes, fake=body.fake)
        data = out.read_bytes()
        out.unlink()
    return data, name, count, lambda: kayit.add(job, "belge", _source(item), data, skip=skip, extra=len(extra), looked=body.looked)


@app.post("/api/save/{key}")
def save(key: str, body: SaveBody):
    data, name, count, note = _masked(key, body)
    return _download(data, name, count, [note()])


@app.post("/api/save-all")
def save_all(items: list[ZipItem]):
    """Açık belgelerin maskeli kopyalarını tek zip olarak verir. Biri kapatılamazsa hiçbiri verilmez."""
    if not items:
        raise HTTPException(400, "Açık belge yok.")
    buf, used, total, notes = io.BytesIO(), set(), 0, []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for it in items:
            try:
                data, name, count, note = _masked(it.id, it)
            except MaskError as e:
                raise MaskError(f"{_get(it.id)['job'].name}: {e}") from e
            z.writestr(_unique(name, used), data)
            total += count
            notes.append(note)
    return _download(buf.getvalue(), "maskeli-belgeler.zip", total, [note() for note in notes])      # zip verilmiyorsa kayıt da yazılmaz


def _unique(name: str, used: set[str]) -> str:
    """Zip içinde aynı ada düşen dosyalar birbirini ezmesin."""
    p, n, unique = PurePosixPath(name), 2, name
    while unique.casefold() in used:
        unique, n = str(p.with_name(f"{p.stem}-{n}{p.suffix}")), n + 1
    used.add(unique.casefold())
    return unique


# ---------- toplu maskeleme ----------
# Her dosya açılır açılmaz maskelenir ve kapatılır; diskte yalnızca maskeli kopya bekler.
def _batch(key: str) -> dict:
    _purge()
    with _lock:
        if key not in _batches:
            raise HTTPException(404, "Toplu liste kapanmış. Dosyaları yeniden ekleyin.")
        _batches[key]["t"] = time.monotonic()
        return _batches[key]


def _keep(batch: str, n: int, data: bytes, path: str, name: str, count: int, rec: dict) -> None:
    """Maskeli kopyayı sıraya koyar. `path`, seçilen klasör içindeki yeri; zipte aynı düzen korunur."""
    item = _batch(batch)
    parts = [p for p in path.replace("\\", "/").split("/")[:-1] if p not in ("", ".", "..") and ":" not in p]
    (Path(item["dir"]) / str(n)).write_bytes(data)
    item["files"][n] = {"name": "/".join([*parts, name]), "count": count, "rec": rec, "no": 0}


@app.post("/api/batch")
def batch_new():
    _purge()
    key = secrets.token_urlsafe(9)
    with _lock:
        _batches[key] = {"dir": tempfile.mkdtemp(prefix="maskdata-toplu-"), "t": time.monotonic(), "files": {}, "next": 0}
    return {"id": key}


@app.post("/api/batch/{batch}/file")
async def batch_file(batch: str, file: UploadFile = File(...), password: str = Form(""), path: str = Form(""), labels: bool = Form(True), fake: bool = Form(False)):
    item = _batch(batch)
    if item["next"] >= BATCH_LIMIT:
        raise MaskError(f"Bir listede en çok {BATCH_LIMIT} dosya olabilir. Zipi indirip listeyi temizleyin.")
    key, job = await _receive(file, lambda p, name: engine.open_file(p, settings.options(), password, name))
    try:
        def work():
            data, name, count, _ = _masked(key, SaveBody(labels=labels, fake=fake))
            return data, name, count, kayit.prepare(job, "toplu", _source(_get(key)), data)

        data, name, count, rec = await run_in_threadpool(work)
    finally:
        close(key)
    with _lock:
        n, item["next"] = item["next"], item["next"] + 1
    _keep(batch, n, data, path, name, count, rec)
    asks = len({job.reader.doc.text[s.start:s.end] for s in job.found.suspects})
    return {"n": n, "count": count, "asks": asks, "notes": job.notes}


@app.post("/api/batch/{batch}/{n}")
def batch_replace(batch: str, n: int, body: ZipItem):
    """Belge ekranında gözden geçirilen hali listedeki kopyanın yerine koyar."""
    old = _batch(batch)["files"].get(n)
    if not old:
        raise HTTPException(404, "Bu dosya toplu listede yok.")
    data, name, count, _ = _masked(body.id, body)
    job = _get(body.id)["job"]
    skip = {tuple(s) for s in body.skip}
    extra = sum(1 for e in body.extra if job.visual and 0 <= e[0] < len(job.reader.sizes))
    rec = kayit.prepare(job, "toplu", _source(_get(body.id)), data, skip=skip, extra=extra, looked=body.looked)
    _keep(batch, n, data, old["name"], name, count, rec)
    return {"count": count}


@app.get("/api/batch/{batch}/zip")
def batch_zip(batch: str):
    item = _batch(batch)
    files = [item["files"][n] for n in sorted(item["files"])]
    if not files:
        raise HTTPException(404, "İndirilecek maskeli dosya yok.")
    buf, used = io.BytesIO(), set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, f in sorted(item["files"].items()):
            z.writestr(_unique(f["name"], used), (Path(item["dir"]) / str(n)).read_bytes())
    for f in files:
        f["no"] = f["no"] or kayit.write(f["rec"])      # aynı kopya yeniden indirilirse ikinci kayıt açılmaz
    return _download(buf.getvalue(), "maskeli-belgeler.zip", sum(f["count"] for f in files), [f["no"] for f in files])


@app.delete("/api/batch/{batch}")
def batch_close(batch: str):
    with _lock:
        item = _batches.pop(batch, None)
    if item:
        shutil.rmtree(item["dir"], ignore_errors=True)
    return {"ok": True}


def _download(data: bytes, name: str, count: int, records: list[int] = ()) -> Response:
    return Response(data, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "X-Count": str(count),
        "X-Records": ",".join(map(str, records)),
    })


@app.get("/api/records")
def records():
    return {"check": kayit.check(), "records": kayit.all_records()[::-1]}


@app.get("/api/records/excel")
def records_excel(start: date | None = None, end: date | None = None):
    rows = kayit.between(start, end)
    if not rows:
        raise HTTPException(404, "Bu aralıkta kayıt yok.")
    return _download(kayit.excel(rows), f"maskeleme-kayitlari-{date.today():%Y-%m-%d}.xlsx", len(rows))


@app.get("/api/records/{no}/pdf")
def record_pdf(no: int):
    rec = kayit.get(no)
    if not rec:
        raise HTTPException(404, "Kayıt bulunamadı.")
    return _download(kayit.pdf(rec), f"maskeleme-raporu-{no}.pdf", 1)


@app.get("/api/job/{key}")
def view(key: str):
    return _view(key, _get(key)["job"])


@app.delete("/api/job/{key}")
def close(key: str):
    with _lock:
        item = _jobs.pop(key, None)
    if item:
        shutil.rmtree(item["dir"], ignore_errors=True)
    return {"ok": True}


class TextBody(BaseModel):
    text: str
    id: str = ""


@app.post("/api/text")
def text_mask(body: TextBody):
    if len(body.text) > 200_000:
        raise MaskError("Metin çok uzun. Dosya olarak kaydedip Belge sekmesinden açın.")
    with _work:
        return clip.mask(body.text, settings.options())


@app.post("/api/restore")
def text_restore(body: TextBody):
    return clip.restore(body.text, body.id)


@app.on_event("shutdown")
def bye() -> None:
    _purge(True)
    clip.forget()
