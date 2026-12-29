"""Maskeleme kaydı: hangi belgede ne kapandı, ne bilerek açık bırakıldı.

Belgedeki hiçbir değer yazılmaz, yalnızca sayılar ve dosya özetleri (SHA-256) tutulur. Her kayıt bir öncekinin
özetini taşır; araya girip bir kaydı değiştiren ya da silen `check()` ile görülür. Bilgisayara tam erişimi olan
biri zinciri baştan yazabilir, bu yüzden kesin kanıt gereken yerde döküm başka bir yerde de saklanmalıdır.
"""
from __future__ import annotations

import getpass
import hashlib
import io
import json
import platform
import re
from datetime import date, datetime
from pathlib import Path

from . import __version__, detect, english, pages, settings
from .sagtik import _sirayla

YOL = {"belge": "Belge ekranı", "studyo": "Elle stüdyo", "sagtik": "Sağ tık menüsü", "komut": "Komut satırı", "toplu": "Toplu maskeleme"}
# Stüdyoda etiketi kullanıcı yazabilir; listede olmayan etiket kişi adı olabileceği için "Özel" sayılır.
STUDYO = {"Ad-Soyad", "TCKN", "Telefon", "Adres", "Plaka", "İmza / Kaşe", "IBAN / Kart"}


def _path() -> Path:
    return settings._file().with_name("kayitlar.jsonl")


def _digest(rec: dict) -> str:
    body = {k: v for k, v in rec.items() if k != "ozet"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _sha(data: bytes | Path) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else Path(data).read_bytes()).hexdigest()


def _tally(spans) -> dict[str, list[int]]:
    """Tür adı -> [farklı kişi ya da değer, geçtiği yer]."""
    seen: dict[str, list] = {}
    for s in spans:
        kind = english.TURKISH.get(name := re.sub(r"\s+\d+$", "", s.label), name) if s.kind == "PERSON" else detect.KINDS.get(s.kind, "Özel")
        row = seen.setdefault(kind or "Kişi", [set(), 0])
        row[0].add(s.label)
        row[1] += 1
    return {k: [len(v[0]), v[1]] for k, v in seen.items()}


def user() -> str:
    try:
        return getpass.getuser()
    except Exception:      # hesap adı alınamayan ortamlar
        return "bilinmiyor"


def add(job, way: str, source: bytes | Path, output: bytes | Path, **details) -> int:
    """Kaydı ekler, numarasını döndürür. Yazılamazsa 0 döner; maskeleme bu yüzden durmaz ama kullanıcıya söylenir."""
    try:
        rec = prepare(job, way, source, output, **details)
    except OSError:
        return 0
    return write(rec)


def prepare(job, way: str, source: bytes | Path, output: bytes | Path, *, skip=frozenset(), extra: int = 0, looked=(), boxes=None) -> dict:
    """Kaydın içeriği. Toplu işte belge kapanmadan hazırlanır, çıktı indirilince `write` ile yazılır."""
    s = settings.load()
    text, looked = job.reader.doc.text if boxes is None else "", set(looked)
    asked = [text[x.start:x.end] in looked for x in job.found.suspects]
    if boxes is None:
        closed = _tally(x for x in job.found.spans if (x.start, x.end) not in skip)
        if extra:
            closed["Elle çizilen kutu"] = [extra, extra]
        if job.codes:
            closed["Barkod"] = [len(job.codes), len(job.codes)]
    else:
        closed = {}
        for label in boxes:
            row = closed.setdefault(label if label in STUDYO else "Özel", [0, 0])
            row[0] += 1
            row[1] += 1
    rec = {
        "zaman": datetime.now().astimezone().isoformat(timespec="seconds"),
        "kullanici": s["record_user"] or user(), "bilgisayar": platform.node(), "surum": __version__, "yol": way,
        "dosya": job.name if s["record_names"] else "", "bicim": Path(job.name).suffix.lstrip(".").upper(),
        "sayfa": len(job.reader.sizes) if job.visual else 0, "kaynak": "", "cikti": "",
        "kapali": closed, "acik": _tally(x for x in job.found.spans if (x.start, x.end) in skip),
        "bakildi": sum(asked), "bakilmadi": len(asked) - sum(asked),
        "haric": sorted(detect.KINDS[k] for k in job.opt.skip_kinds if k in detect.KINDS), "istisna": len(job.opt.keep),
        "model": job.found.ner_ready, "dogrulama": boxes is None and not isinstance(job.reader, pages.Picture),
        "uyari": list(job.safe_notes) if boxes is None else [],
    }
    rec["kaynak"], rec["cikti"] = _sha(source), _sha(output)
    return rec


def write(rec: dict) -> int:
    try:
        with _sirayla("kayit.kilit"):
            path, tip = _path(), _path().with_name("kayitlar.son")
            last = _tip()
            rec = {"no": last["no"] + 1, **rec, "onceki": last["ozet"]}
            rec["ozet"] = _digest(rec)
            torn = path.exists() and path.stat().st_size and path.read_bytes()[-1:] != b"\n"
            with path.open("a", encoding="utf-8") as f:
                f.write(("\n" if torn else "") + json.dumps(rec, ensure_ascii=False) + "\n")
            path.chmod(0o600)
            tip.write_text(json.dumps({"no": rec["no"], "ozet": rec["ozet"]}), encoding="utf-8")
            tip.chmod(0o600)
        return rec["no"]
    except OSError:
        return 0


def _tip() -> dict:
    """Zincirin ucu. Uç dosyası kayıtlardan geride kalmışsa (yarıda kesilme) kayıtlara bakılır."""
    try:
        tip = json.loads(_path().with_name("kayitlar.son").read_text(encoding="utf-8"))
        tip = {"no": int(tip["no"]), "ozet": str(tip["ozet"])}
    except (OSError, ValueError, KeyError, TypeError):
        tip = {"no": 0, "ozet": ""}
    last = max((r for r in _rows() if r), key=lambda r: r["no"], default=None)
    return {"no": last["no"], "ozet": last["ozet"]} if last and last["no"] > tip["no"] else tip


def _rows() -> list[dict | None]:
    try:
        lines = _path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            rec = json.loads(line)
            out.append(rec if isinstance(rec, dict) and isinstance(rec.get("no"), int) and "ozet" in rec and "zaman" in rec else None)
        except ValueError:
            out.append(None)
    return out


def all_records() -> list[dict]:
    return [r for r in _rows() if r]


def get(no: int) -> dict | None:
    return next((r for r in all_records() if r["no"] == no), None)


def check() -> dict:
    """Zincir sağlam mı; değilse ilk sorunlu kaydın numarası."""
    rows, prev, n = _rows(), "", 0
    for r in rows:
        if not r or r["no"] != n + 1 or r.get("onceki") != prev or r["ozet"] != _digest(r):
            return {"ok": False, "at": n + 1, "count": sum(bool(x) for x in rows)}
        n, prev = r["no"], r["ozet"]
    tip = _tip()
    return {"ok": tip == {"no": n, "ozet": prev}, "at": n + 1, "count": n}


def when(rec: dict) -> datetime:
    return datetime.fromisoformat(rec["zaman"])


def between(start: date | None, end: date | None) -> list[dict]:
    return [r for r in all_records() if (not start or when(r).date() >= start) and (not end or when(r).date() <= end)]


def places(rows: dict) -> int:
    return sum(v[1] for v in rows.values())


# ---------- çıktılar ----------
def excel(records: list[dict]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    ws = book.active
    ws.title = "Kayıtlar"
    cols = [
        ("Kayıt", 8, lambda r: r["no"]), ("Zaman", 18, lambda r: when(r).replace(tzinfo=None)), ("Maskeleyen", 20, lambda r: r["kullanici"]),
        ("Bilgisayar", 20, lambda r: r["bilgisayar"]), ("Nereden", 16, lambda r: YOL.get(r["yol"], r["yol"])), ("Dosya adı", 28, lambda r: r["dosya"]),
        ("Biçim", 9, lambda r: r["bicim"]), ("Sayfa", 8, lambda r: r["sayfa"] or None), ("Kapatılan yer", 14, lambda r: places(r["kapali"])),
        ("Kapatılanlar", 48, lambda r: ", ".join(f"{k}: {v[1]}" for k, v in r["kapali"].items())),
        ("Bilerek açık bırakılan yer", 16, lambda r: places(r["acik"]) + r["bakildi"]), ("Bakılmadan açık kalan yer", 16, lambda r: r["bakilmadi"]),
        ("Ayarla açık kalan türler", 24, lambda r: ", ".join(r["haric"])), ("Çıktı doğrulandı", 12, lambda r: "Evet" if r["dogrulama"] else "Hayır"),
        ("Kaynak SHA-256", 68, lambda r: r["kaynak"]), ("Çıktı SHA-256", 68, lambda r: r["cikti"]), ("Kayıt özeti", 68, lambda r: r["ozet"]),
    ]
    ws.append([c[0] for c in cols])
    for r in records:
        row = ws.max_row + 1
        for i, (_, _, pick) in enumerate(cols, 1):
            cell = ws.cell(row, i, pick(r))
            if isinstance(cell.value, str):
                cell.data_type = "s"      # "=" ile başlayan ad formül sayılmasın
        ws.cell(row, 2).number_format = "dd.mm.yyyy hh:mm"
    for i, (_, width, _) in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
        head = ws.cell(1, i)
        head.font, head.fill, head.alignment = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="14231F"), Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(1, len(records)) + (1 if records else 0)}"
    state = check()
    note = book.create_sheet("Açıklama")
    for line in (
        f"Döküm zamanı: {datetime.now():%d.%m.%Y %H:%M}", f"Dökümdeki kayıt: {len(records)}. Bu bilgisayardaki toplam kayıt: {state['count']}.",
        "Kayıt zinciri sağlam." if state["ok"] else f"Kayıt zinciri {state['at']} numaralı kayıtta bozuk: kayıt değişmiş, silinmiş ya da yarım kalmış.",
        "Bu dökümde belgelerdeki kişisel bilgiler yer almaz.", "Maskeleyen adı bilgisayar hesabından ya da ayarlardan gelir, kimlik doğrulaması değildir.",
    ):
        note.append([line])
    note.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def pdf(rec: dict) -> bytes:
    """Tek belgenin maskeleme raporu."""
    import pymupdf

    here = Path(__file__).parent
    normal, bold = (pymupdf.Font(fontbuffer=(here / "data" / f"rapor-{w}.ttf").read_bytes()) for w in (400, 700))
    INK, SOFT, LINE, ALERT = (.08, .14, .12), (.28, .38, .35), (.66, .76, .73), (.72, .23, .04)
    L, R, state = 56, 539, {}
    doc = pymupdf.open()

    def page():
        state.update(p=doc.new_page(width=595, height=842), y=56.0)

    def room(h):
        if state["y"] + h > 780:
            page()

    def put(x, y, text, size=10.5, font=normal, color=INK, right=False):
        # Yazı tipinde olmayan harf (dosya adı, hesap adı) raporu durdurmasın.
        text = "".join(c if font.has_glyph(ord(c)) else "?" for c in str(text))
        w = pymupdf.TextWriter(state["p"].rect)
        w.append((x - font.text_length(text, size) if right else x, y), text, font=font, fontsize=size)
        w.write_text(state["p"], color=color)

    def wrap(text, width, size=10.5, font=normal):
        lines, cur = [], ""
        for word in str(text).split():
            while font.text_length(word, size) > width:      # boşluksuz uzun dosya adı
                n = max(1, int(len(word) * width / font.text_length(word, size)) - 1)
                lines += [cur] if cur else []
                cur = ""
                lines.append(word[:n])
                word = word[n:]
            if cur and font.text_length(f"{cur} {word}", size) > width:
                lines.append(cur)
                cur = word
            else:
                cur = f"{cur} {word}".strip()
        return lines + [cur] if cur else lines or [""]

    def para(text, color=INK, font=normal, size=10.5, x=L):
        for line in wrap(text, R - x, size, font):
            room(16)
            put(x, state["y"], line, size, font, color)
            state["y"] += size * 1.45

    def heading(text):
        room(60)
        state["y"] += 20
        put(L, state["y"], text, 14, bold)
        state["y"] += 20

    def rule(color=LINE, width=.7):
        state["p"].draw_line((L, state["y"] - 11), (R, state["y"] - 11), color=color, width=width)

    def field(name, value):
        lines = wrap(value, R - L - 130)
        room(16 * len(lines))
        put(L, state["y"], name, color=SOFT)
        for line in lines:
            put(L + 130, state["y"], line)
            state["y"] += 16

    page()
    with pymupdf.open(here / "ui" / "logo.svg") as svg, pymupdf.open("pdf", svg.convert_to_pdf()) as logo:
        state["p"].show_pdf_page(pymupdf.Rect(L, 40, L + 36, 76), logo, 0)
    put(L + 48, 67, "Maskeleme raporu", 24, bold)
    put(R, 67, f"Kayıt {rec['no']}", 14, bold, right=True)
    state["y"] = 108.0
    field("Zaman", f"{when(rec):%d.%m.%Y %H:%M} (UTC{when(rec):%z})")
    field("Maskeleyen", rec["kullanici"])
    field("Bilgisayar", rec["bilgisayar"] or "bilinmiyor")
    field("Nereden", f"{YOL.get(rec['yol'], rec['yol'])}, Maskingmydata {rec['surum']}")
    if rec["dosya"]:
        field("Dosya adı", rec["dosya"])
    field("Belge", rec["bicim"] + (f", {rec['sayfa']} sayfa" if rec["sayfa"] else ""))

    heading("Kapatılanlar")
    if rec["kapali"]:
        put(L, state["y"], "Tür", 9.5, color=SOFT)
        put(430, state["y"], "Farklı", 9.5, color=SOFT, right=True)
        put(R, state["y"], "Yer", 9.5, color=SOFT, right=True)
        state["y"] += 17
        for kind, (n, at) in sorted(rec["kapali"].items(), key=lambda x: -x[1][1]):
            room(18)
            rule()
            put(L, state["y"], kind)
            put(430, state["y"], n, right=True)
            put(R, state["y"], at, right=True)
            state["y"] += 17
        rule(INK, 1.4)
        put(L, state["y"] + 2, "Toplam", font=bold)
        put(R, state["y"] + 2, places(rec["kapali"]), font=bold, right=True)
        state["y"] += 17
    else:
        para("Bu belgede kapatılan yer yok.")

    heading("Açık bırakılanlar")
    if rec["yol"] == "studyo":
        para("Elle stüdyoda otomatik tarama yapılmaz. Yalnızca çizilen kutular kapandı, geri kalan her yer açıktır.")
    else:
        if rec["bakilmadi"]:
            para(f"{rec['bakilmadi']} yerden emin olunamadı ve kimse bakmadan açık kaldı. Belgeyi paylaşmadan önce kontrol edin.", ALERT, bold)
        if rec["bakildi"]:
            para(f"Emin olunamayan {rec['bakildi']} yere bakıldı ve açık kalmasına karar verildi.")
        for kind, (_, at) in rec["acik"].items():
            para(f"{kind}: {at} yer kullanıcı kararıyla açık bırakıldı.")
        if rec["haric"]:
            para("Ayarlarda açık bırakılan türler: " + ", ".join(rec["haric"]) + ".")
        if rec["istisna"]:
            para(f"\"Asla kapatma\" listesinde {rec['istisna']} ifade vardı.")
        if not (rec["bakilmadi"] or rec["bakildi"] or rec["acik"] or rec["haric"] or rec["istisna"]):
            para("Bulunan her şey kapatıldı, bilerek açık bırakılan yer yok.")

    heading("Kontroller")
    if rec["yol"] != "studyo":
        para("Ad tanıma modeli çalıştı." if rec["model"] else "Ad tanıma modeli yüklü değildi, serbest metindeki adlar kaçmış olabilir.", INK if rec["model"] else ALERT)
    para("Çıktı yeniden okundu; kapatılan ad-soyad, kimlik, telefon, e-posta, IBAN ve kart numaraları içinde bulunmadı." if rec["dogrulama"]
         else "Çıktı yeniden okunarak doğrulanmadı, gözle kontrol edin.")
    for note in rec["uyari"]:
        if "Ad tanıma modeli" not in note:
            para(note, ALERT)

    heading("Dosya izleri (SHA-256)")
    for name, key in (("Kaynak belge", "kaynak"), ("Maskeli çıktı", "cikti"), ("Bu kayıt", "ozet"), ("Önceki kayıt", "onceki")):
        room(18)
        put(L, state["y"], name, color=SOFT)
        put(L + 90, state["y"], rec[key] or "yok, ilk kayıt", 9)
        state["y"] += 16
    state["y"] += 6
    para("Elinizdeki dosyanın bu rapora ait olup olmadığını Kayıtlar ekranındaki \"Dosyanın kaydını bul\" ile görebilirsiniz.", SOFT, size=9.5)

    note = ("Bu raporda belgedeki kişisel bilgiler yer almaz. Maskeleme, kişinin başka bilgilerle bulunamayacağı anlamına gelmez. "
            "Maskeleyen adı bilgisayar hesabından ya da ayarlardan gelir, kimlik doğrulaması değildir.")
    for i, p in enumerate(doc):
        state.update(p=p, y=800.0)
        p.draw_line((L, 788), (R, 788), color=LINE, width=.7)
        for line in wrap(note, R - L - 50, 8.5):
            put(L, state["y"], line, 8.5, color=SOFT)
            state["y"] += 12
        put(R, 800, f"{i + 1} / {len(doc)}", 8.5, color=SOFT, right=True)
    doc.set_metadata({"title": f"Maskeleme raporu, kayıt {rec['no']}", "producer": f"Maskingmydata {rec['surum']}"})
    data = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return data
