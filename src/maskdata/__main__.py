"""maskdata            uygulamayı açar
maskdata dosya...    dosyaları yanlarına -maskeli adıyla kaydeder
maskdata --sahte dosya...   tablolara etiket yerine gerçekçi sahte değer yazar (.sql için hep açık)
maskdata --sutunlar dosya...              sütunları ve onay durumlarını gösterir, dosya yazmaz
maskdata --ac tablo.sutun dosya...        sütunu açık onaylar, sonra maskeler (--kapat, --onay-sil)
maskdata --kisayol   panodan maskele ve yapıştır
maskdata --sagtik-kur / --sagtik-kaldir   sağ tık menüsü (macOS, Windows)"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import webbrowser
from fnmatch import fnmatchcase
from pathlib import Path


def main() -> int:
    for name in ("stdout", "stderr"):      # pythonw'de (Windows sağ tık) ikisi de yoktur
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    ap = argparse.ArgumentParser(prog="maskdata", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dosya", nargs="*", type=Path)
    ap.add_argument("--kisayol", action="store_true")
    ap.add_argument("--sahte", action="store_true")
    ap.add_argument("--sutunlar", action="store_true")
    for flag in ("--ac", "--kapat", "--onay-sil"):
        ap.add_argument(flag, action="append", default=[], metavar="SÜTUN")
    ap.add_argument("--sagtik", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--sagtik-kur", action="store_true")
    ap.add_argument("--sagtik-kaldir", action="store_true")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--acma", action="store_true", help="tarayıcıyı açma")
    a = ap.parse_args()
    if a.kisayol:
        from .hotkey import run
        run()
        return 0
    if a.sagtik or a.sagtik_kur or a.sagtik_kaldir:
        from . import sagtik
        if a.sagtik:
            return sagtik.run(a.dosya)
        sagtik.install() if a.sagtik_kur else sagtik.uninstall()
        print("Sağ tık menüsü " + ("kuruldu." if a.sagtik_kur else "kaldırıldı."))
        return 0
    choices = [(n, v) for names, v in ((a.ac, True), (a.kapat, False), (a.onay_sil, None)) for n in names]
    if (choices or a.sutunlar) and not a.dosya:
        ap.error("Sütun onayı için dosyayı da yazın.")
    if choices or a.sutunlar:
        code = columns(a.dosya, choices, a.sutunlar)
        if code or a.sutunlar:
            return code
    if a.dosya:
        return files(a.dosya, a.sahte)
    import uvicorn

    from . import ner
    from .server import app

    port = a.port
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    threading.Thread(target=ner.get, daemon=True).start()
    if not a.acma:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    print(f"Maskingmydata açık: {url}   Kapatmak için Ctrl+C")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def columns(paths: list[Path], choices: list[tuple[str, bool | None]], show: bool) -> int:
    """Sütun kararlarını kaydeder. Bir ad dosyaların hiçbirinde yoksa hiçbir karar kaydedilmez."""
    from . import engine, settings
    from .model import MaskError, fold

    try:
        jobs = [engine.open_file(p, settings.options()) for p in paths]
        found = [(c, choice) for name, choice in choices for job in jobs for c in job.found.columns if fnmatchcase(fold(c["name"]), fold(name))]
        if missing := [n for n, _ in choices if not any(fnmatchcase(fold(c["name"]), fold(n)) for c, _ in found)]:
            raise MaskError(f"Bu sütun dosyada yok: {', '.join(missing)}. Adları görmek için --sutunlar kullanın.")
        for c, choice in found:
            settings.decide(c["key"], choice)
        for job in jobs if show else ():
            job.opt = settings.options()
            engine.rescan(job)
            print(job.name)
            for c in job.found.columns:
                mark = "ONAY BEKLİYOR, kapalı" if c["waiting"] else ("açık" if c["open"] else "kapalı") + (", onaylı" if c["chosen"] else "")
                print(f"  {c['name']}: {mark}   örnek: {' | '.join(c['examples'])}")
    except (MaskError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def files(paths: list[Path], fake: bool = False) -> int:
    """Çıkış kodu: 0 hazır, 2 kontrol gerekli, 1 hata."""
    from . import engine, kayit, settings
    from .model import MaskError

    worst = 0
    for path in paths:
        try:
            job = engine.open_file(path, settings.options())
            if not job.found.ner_ready:
                raise MaskError("Ad tanıma modeli yüklü değil. Belge maskelenmedi.")
            out = path.with_name(engine.output_name(path.name))
            n = engine.save(job, out, labels=settings.load()["labels"], fake=fake)
            no = kayit.add(job, "komut", path, out)
            print(f"{out.name}: {n} alan kapatıldı." + (" KONTROL EDİN." if job.needs_review else "") + ("" if no else " Kayıt tutulamadı."))
            text = job.reader.doc.text
            if fake and not job.table:
                print("  - Sahte değer yalnızca tablolara (.sql, .csv, .xlsx, .xls) yazılır, bu dosyada etiket kullanıldı.")
            for note in job.notes + list(dict.fromkeys(f"Emin değil: {text[s.start:s.end]}" for s in job.found.suspects)):
                print("  -", note)
            worst = max(worst, 2 if job.needs_review else 0) if worst != 1 else 1
        except (MaskError, OSError) as exc:
            print(f"{path.name}: {exc}", file=sys.stderr)
            worst = 1
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
