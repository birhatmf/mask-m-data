"""Sağ tık menüsü: seçilen dosyaları pencere açmadan maskeleyip yanlarına yazar (macOS ve Windows)."""
from __future__ import annotations

import contextlib
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import settings

AD = "Maskingmydata ile filtrele"
VERB = "Maskingmydata.Filtrele"


def _engine():
    from . import engine

    return engine


def target(source: Path, review: bool) -> Path:
    """Kaynağın yanında boş bir ad ayırır; var olan hiçbir dosyanın üstüne yazılmaz."""
    stem = f"{source.stem}-maskeli" + ("-kontrol-edin" if review else "")
    n = 1
    while True:
        out = source.with_name(f"{stem}{'' if n == 1 else f'-{n}'}{source.suffix}")
        try:
            out.open("xb").close()
            return out
        except FileExistsError:
            n += 1


@contextlib.contextmanager
def _sirayla(name: str = "sagtik.kilit"):
    """Birden çok dosya seçilince Windows her biri için ayrı süreç açar; modeli sırayla yüklesinler."""
    path = settings._file().with_name(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)      # 10 sn bekler, sonra hata verir
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def one(source: Path) -> tuple[Path, int, bool, int]:
    """Tek dosya: (çıktı, kapatılan alan sayısı, gözle kontrol gerekli mi, kayıt numarası)."""
    from . import kayit

    engine = _engine()
    job = engine.open_file(source, settings.options())
    if not job.found.ner_ready:
        raise engine.MaskError("Ad tanıma modeli yüklü değil. Belge maskelenmedi.")
    out = target(source, job.needs_review)
    try:
        with tempfile.TemporaryDirectory(dir=source.parent, prefix=".maskdata-") as tmp:
            part = Path(tmp) / f"cikti{source.suffix}"
            count = engine.save(job, part, labels=settings.load()["labels"])
            part.replace(out)
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    return out, count, job.needs_review, kayit.add(job, "sagtik", source, out)


def run(paths: list[Path]) -> int:
    """Çıkış kodu: 0 hazır, 2 kontrol gerekli, 1 hata."""
    done, review, errors = [], [], []
    with _sirayla():
        if len(paths) == 1:
            notify("Maskeleniyor", paths[0].name)
        for path in paths:
            try:
                out, count, look, no = one(path.resolve())
                (review if look else done).append(f"{out.name}: {count} alan kapatıldı" + ("" if no else " (kayıt tutulamadı)"))
                print(out)
            except Exception as exc:      # bir dosyadaki hata diğerlerini durdurmasın, sessiz de kalmasın
                errors.append(f"{path.name}: {exc}")
                print(errors[-1], file=sys.stderr)
    if errors:
        alert("Maskelenemeyen dosya var", "\n".join(errors + review + done))
        return 1
    if review:
        alert("Göndermeden önce kontrol edin", "\n".join(review + done) + "\n\nEmin olunamayan yerler olabilir. Gerekirse Maskingmydata'da açın.")
        return 2
    notify("Maskelendi", "\n".join(done))
    return 0


def _clip(text: str) -> str:
    return text if len(text) <= 900 else text[:900] + "…"


def notify(title: str, message: str) -> None:
    _show(title, message, False)


def alert(title: str, message: str) -> None:
    _show(title, message, True)


def _show(title: str, message: str, modal: bool) -> None:
    """Dosya adları güvenilmez metindir: betiğin içine gömülmez, parametre olarak verilir."""
    if os.environ.get("MASKDATA_SESSIZ"):
        return
    message = _clip(message)
    try:
        if sys.platform == "darwin":
            line = ('display dialog (item 2 of argv) with title (item 1 of argv) buttons {"Tamam"} default button 1 with icon caution'
                    if modal else "display notification (item 2 of argv) with title (item 1 of argv)")
            subprocess.Popen(["/usr/bin/osascript", "-e", "on run argv", "-e", line, "-e", "end run", title, message])
        elif sys.platform == "win32":
            if modal:
                import ctypes

                ctypes.windll.user32.MessageBoxW(None, message, f"Maskingmydata: {title}", 0x30 | 0x10000)
            else:
                script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;$n=New-Object Windows.Forms.NotifyIcon;"
                          "$n.Icon=[Drawing.SystemIcons]::Information;$n.Visible=$true;"
                          "$n.ShowBalloonTip(5000,$env:MD_T,$env:MD_M,'Info');Start-Sleep 6;$n.Dispose()")
                subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                                 env={**os.environ, "MD_T": title, "MD_M": message}, creationflags=0x08000000)
    except OSError:
        pass


# ---------- kurulum ----------
def supported() -> bool:
    return sys.platform in ("darwin", "win32")


def _workflow(home: Path | None = None) -> Path:
    return (home or Path.home()) / "Library" / "Services" / f"{AD}.workflow"


def _python() -> str:
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")      # Windows'ta konsol penceresi açılmasın
    return str(quiet if exe.name.lower() == "python.exe" and quiet.is_file() else exe)


def installed() -> bool:
    if sys.platform == "darwin":
        return _workflow().is_dir()
    if sys.platform == "win32":
        import winreg

        try:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, _key(".pdf")).Close()
            return True
        except OSError:
            return False
    return False


def mac_workflow(home: Path | None = None, python: str = "") -> Path:
    contents = _workflow(home) / "Contents"
    contents.mkdir(parents=True, exist_ok=True)
    doc = plistlib.loads((Path(__file__).parent / "macos" / "document.wflow").read_bytes())
    command = f'{shlex.quote(python or _python())} -m maskdata --sagtik "$@" >/dev/null 2>&1'
    doc["actions"][0]["action"]["ActionParameters"]["COMMAND_STRING"] = command
    (contents / "document.wflow").write_bytes(plistlib.dumps(doc))
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "NSServices": [{
            "NSMenuItem": {"default": AD},
            "NSMessage": "runWorkflowAsService",
            "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
            "NSSendFileTypes": [
                "com.adobe.pdf", "public.image", "public.plain-text", "net.daringfireball.markdown",
                "public.comma-separated-values-text", "org.openxmlformats.wordprocessingml.document",
                "org.openxmlformats.spreadsheetml.sheet", "com.microsoft.excel.xls",
            ],
        }],
    }))
    return contents.parent


def _key(ext: str) -> str:
    return rf"Software\Classes\SystemFileAssociations\{ext}\shell\{VERB}"


def install() -> None:
    if not supported():
        raise _engine().MaskError("Sağ tık menüsü yalnızca macOS ve Windows'ta kurulabiliyor.")
    if sys.platform == "darwin":
        mac_workflow()
        subprocess.run(["/System/Library/CoreServices/pbs", "-update"], check=False, capture_output=True)
        return
    import winreg

    exe = _python()
    for ext in sorted(_engine().READERS):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _key(ext)) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, AD)
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, str(Path(__file__).parent / "ui" / "icon.ico"))
            winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _key(ext) + r"\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f'"{exe}" -m maskdata --sagtik "%1"')


def uninstall() -> None:
    if sys.platform == "darwin":
        shutil.rmtree(_workflow(), ignore_errors=True)
        subprocess.run(["/System/Library/CoreServices/pbs", "-update"], check=False, capture_output=True)
    elif sys.platform == "win32":
        import winreg

        for ext in _engine().READERS:
            for sub in (_key(ext) + r"\command", _key(ext)):
                with contextlib.suppress(OSError):
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
