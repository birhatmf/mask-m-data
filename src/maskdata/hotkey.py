"""Genel kısayol: panodaki metni maskele ve yapıştır, ya da geri çevir. Deneysel."""
from __future__ import annotations

import sys
import threading
import time

from . import clip, settings
from .model import MaskError

DEFAULT = "<cmd>+<shift>+m" if sys.platform == "darwin" else "<ctrl>+<shift>+m"


class Clipboard:
    """Pano ve yapıştırma tek yerde; testte sahtesiyle değiştirilir."""

    def read(self) -> str:
        import pyperclip
        return pyperclip.paste()

    def write(self, text: str) -> None:
        import pyperclip
        pyperclip.copy(text)

    def paste(self) -> None:
        from pynput.keyboard import Controller, Key
        kb, mod = Controller(), Key.cmd if sys.platform == "darwin" else Key.ctrl
        with kb.pressed(mod):
            kb.press("v")
            kb.release("v")


class Hotkey:
    def __init__(self, board=None, tell=print):
        self.board, self.tell, self.last = board or Clipboard(), tell, ""
        self._busy = threading.Lock()

    def mask_and_paste(self) -> bool:
        if not self._busy.acquire(blocking=False):
            return False
        try:
            text = self.board.read()
            if not text.strip():
                self.tell("Panoda metin yok.")
                return False
            try:
                got = clip.mask(text, settings.options())
            except MaskError as exc:
                self.tell(str(exc))
                return False
            self.last = got["id"]
            self.board.write(got["text"])
            time.sleep(0.12)
            self.board.paste()
            note = f" Kontrol edin: {', '.join(got['suspects'])}" if got["suspects"] else ""
            self.tell(f"{got['count']} alan kapatıldı.{note}")
            return True
        finally:
            self._busy.release()

    def restore_clipboard(self) -> bool:
        try:
            got = clip.restore(self.board.read(), self.last)
        except MaskError as exc:
            self.tell(str(exc))
            return False
        self.board.write(got["text"])
        self.tell(f"{got['count']} etiket gerçek değerine döndü.")
        return True


def run() -> None:
    try:
        from pynput import keyboard
        import pyperclip  # noqa: F401
    except ImportError:
        raise SystemExit("Kısayol için: pip install -e '.[kisayol]'")
    hk = Hotkey()
    combo = settings.load()["hotkey"] or DEFAULT
    back = combo.rsplit("+", 1)[0] + "+g"

    def later(fn):
        return lambda: threading.Timer(0.25, fn).start()      # kullanıcı tuşları bırakana kadar bekle

    print(f"Maskele ve yapıştır: {combo}   Geri çevir: {back}   Çıkmak için Ctrl+C")
    with keyboard.GlobalHotKeys({combo: later(hk.mask_and_paste), back: later(hk.restore_clipboard)}) as listener:
        listener.join()
