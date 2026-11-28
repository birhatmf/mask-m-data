from __future__ import annotations

import argparse
import logging
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

try:
    import tkinter as tk
    from tkinter import filedialog, font as tkfont, ttk
except ImportError:  # pragma: no cover - headless Linux/CI (--context-filter yine de çalışır)
    tk = None  # type: ignore[assignment]
    filedialog = None  # type: ignore[assignment]
    tkfont = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]

from .batch import BatchResult, mask_many, mask_next_to_sources
from .formats import SUPPORTED_SUFFIXES
from .logging_setup import configure_logging, describe, log_path

logger = logging.getLogger(__name__)

INK = "#3C4044"
INK_2 = "#2D3034"
PAPER = "#F3F2F0"
CARD = "#FFFFFF"
TEXT = "#272A2D"
MUTED = "#5A5F65"
LINE = "#DDDCDB"
PRIMARY = "#FD7B41"
PRIMARY_DARK = "#E8652B"
ACCENT = "#EDBF9B"
REDACT = "#111315"
DISABLED = "#B8B6B4"

STEPS = ("Belge alındı", "Metin / OCR", "Maskeleme", "Doğrulama", "Çıktı yazıldı")
WORK_STEPS = (1, 2, 3)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mask Data yerel masaüstü uygulaması")
    parser.add_argument("files", nargs="*", type=Path, help="Açılışta eklenecek PDF/XLSX belgeleri")
    parser.add_argument(
        "--filter",
        action="store_true",
        help="Dosyaları ekledikten sonra maskelemeyi otomatik başlat",
    )
    parser.add_argument(
        "--context-filter",
        action="store_true",
        help="Arayüz açmadan dosyaları kaynaklarının yanına masked- önekiyle yaz",
    )
    parser.add_argument("--output-dir", type=Path, help="Maskelenmiş belgelerin yazılacağı klasör")
    return parser


def valid_input_files(paths: list[Path]) -> list[Path]:
    return [
        path.resolve()
        for path in paths
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    ]


_BASE_FRAME = ttk.Frame if ttk is not None else object


class MaskDataDesktop(_BASE_FRAME):  # type: ignore[misc]
    def __init__(
        self,
        root: tk.Tk,
        initial_files: list[Path] | None = None,
        output_directory: Path | None = None,
        auto_start: bool = False,
    ) -> None:
        super().__init__(root, padding=(0, 0, 0, 0), style="App.TFrame")
        self.root = root
        self.files: list[Path] = []
        self.messages: dict[str, str] = {}
        self.events: queue.Queue[tuple] = queue.Queue()
        self.output_directory = tk.StringVar(value=str(output_directory.resolve()) if output_directory else "")
        self.status = tk.StringVar(value="PDF, Excel, Word, görüntü veya metin belgesi ekleyin.")
        self.detail = tk.StringVar(value="Henüz belge eklenmedi.")
        self.step_index = 0
        self.busy = False
        self._ticks = 0
        self._scan = 0.0
        self._configure_window()
        self._build()
        self.pack(fill="both", expand=True)
        self._add_files(initial_files or [])
        if auto_start and self.files:
            self.status.set(f"{len(self.files)} belge sağ tık menüsünden alındı; maskeleme başlatılıyor…")
            self.root.after(350, self._start)
        self.root.after(100, self._poll_events)
        self.root.after(60, self._tick)

    # ---- theme ----------------------------------------------------------
    def _configure_window(self) -> None:
        self.root.title("Mask Data — Yerel belge maskeleme")
        self.root.geometry("980x760")
        self.root.minsize(760, 620)
        self.root.configure(background=PAPER)

        families = set(tkfont.families(self.root))
        body = next(
            (name for name in ("Atkinson Hyperlegible", "Avenir Next", "Segoe UI", "DejaVu Sans", "Arial") if name in families),
            "TkDefaultFont",
        )
        heading = next(
            (name for name in ("Avenir Next Condensed", "Segoe UI Semibold", "Arial Narrow", body) if name in families),
            body,
        )
        mono = next(
            (name for name in ("Menlo", "SF Mono", "Consolas", "DejaVu Sans Mono", "Courier New") if name in families),
            body,
        )
        self.body_font, self.heading_font, self.mono_font = body, heading, mono

        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("App.TFrame", background=PAPER)
        style.configure("Card.TFrame", background=CARD)
        style.configure("Toolbar.TFrame", background=CARD)
        style.configure("TLabel", background=PAPER, foreground=TEXT, font=(body, 13))
        style.configure("Card.TLabel", background=CARD, foreground=TEXT, font=(body, 13))
        style.configure("Muted.TLabel", background=PAPER, foreground=MUTED, font=(body, 12))
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=(body, 11))

        style.configure("Primary.TButton", background=PRIMARY, foreground="white", font=(body, 13, "bold"), padding=(22, 13), borderwidth=0, focuscolor=ACCENT)
        style.map("Primary.TButton", background=[("active", PRIMARY_DARK), ("disabled", DISABLED)], foreground=[("disabled", "#E7EFEE")])
        style.configure("Secondary.TButton", background=CARD, foreground=PRIMARY, font=(body, 12, "bold"), padding=(15, 10), bordercolor=PRIMARY, borderwidth=1)
        style.map("Secondary.TButton", background=[("active", "#DCEBE8"), ("disabled", CARD)], foreground=[("disabled", DISABLED)])
        style.configure("Quiet.TButton", background=CARD, foreground=TEXT, font=(body, 11), padding=(12, 8), bordercolor=LINE, borderwidth=1)
        style.map("Quiet.TButton", background=[("active", "#E5EEED"), ("disabled", CARD)], foreground=[("disabled", DISABLED)])

        style.configure("Files.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, rowheight=38, font=(body, 11), borderwidth=0)
        style.configure("Files.Treeview.Heading", background=PAPER, foreground=MUTED, font=(mono, 9), padding=(8, 9), relief="flat")
        style.map("Files.Treeview", background=[("selected", INK_2)], foreground=[("selected", "white")])
        style.map("Files.Treeview.Heading", background=[("active", PAPER)])
        style.configure("Clinical.Horizontal.TProgressbar", background=ACCENT, troughcolor="#DCE7E5", bordercolor="#DCE7E5", borderwidth=0)

    # ---- layout ---------------------------------------------------------
    def _build(self) -> None:
        self._build_hero()
        self._build_footer()
        self._build_card()

    def _build_card(self) -> None:
        card = ttk.Frame(self, style="Card.TFrame", padding=(26, 20, 26, 22))
        card.pack(fill="both", expand=True, padx=22, pady=(16, 16))

        actions = ttk.Frame(card, style="Toolbar.TFrame")
        actions.pack(fill="x", pady=(0, 14))
        self.add_button = ttk.Button(actions, text="Belge ekle", style="Secondary.TButton", command=self._choose_files)
        self.add_button.pack(side="left")
        self.remove_button = ttk.Button(actions, text="Seçileni kaldır", style="Quiet.TButton", command=self._remove_selected)
        self.remove_button.pack(side="left", padx=(10, 0))
        self.clear_button = ttk.Button(actions, text="Listeyi temizle", style="Quiet.TButton", command=self._clear)
        self.clear_button.pack(side="left", padx=(10, 0))
        self.file_count = ttk.Label(actions, text="0 belge", style="CardMuted.TLabel")
        self.file_count.pack(side="right")

        ttk.Label(card, text="BELGELER", style="CardMuted.TLabel", font=(self.mono_font, 9)).pack(anchor="w", pady=(0, 7))
        table = ttk.Frame(card, style="Card.TFrame")
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            table,
            columns=("file", "format", "status", "redacted"),
            show="headings",
            style="Files.Treeview",
            selectmode="extended",
            height=5,
        )
        self.tree.heading("file", text="DOSYA")
        self.tree.heading("format", text="TÜR")
        self.tree.heading("status", text="DURUM")
        self.tree.heading("redacted", text="MASKELENEN")
        self.tree.column("file", minwidth=280, width=470, stretch=True)
        self.tree.column("format", minwidth=64, width=78, stretch=False, anchor="center")
        self.tree.column("status", minwidth=120, width=138, stretch=False)
        self.tree.column("redacted", minwidth=96, width=108, stretch=False, anchor="center")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._show_detail)

        ttk.Label(card, textvariable=self.detail, style="CardMuted.TLabel", wraplength=860).pack(fill="x", anchor="w", pady=(10, 16))

        destination = ttk.Frame(card, style="Card.TFrame")
        destination.pack(fill="x")
        ttk.Label(destination, text="ÇIKTI KLASÖRÜ", style="CardMuted.TLabel", font=(self.mono_font, 9)).pack(anchor="w")
        destination_row = ttk.Frame(destination, style="Card.TFrame")
        destination_row.pack(fill="x", pady=(5, 0))
        self.destination_entry = ttk.Entry(destination_row, textvariable=self.output_directory, state="readonly")
        self.destination_entry.pack(side="left", fill="x", expand=True, ipady=7)
        self.destination_button = ttk.Button(destination_row, text="Değiştir", style="Quiet.TButton", command=self._choose_output)
        self.destination_button.pack(side="left", padx=(10, 0))

    def _build_footer(self) -> None:
        footer = tk.Frame(self, bg=INK_2)
        footer.pack(side="bottom", fill="x")
        inner = tk.Frame(footer, bg=INK_2, padx=22, pady=16)
        inner.pack(fill="x")

        self.scan = tk.Canvas(inner, height=8, bg=INK_2, highlightthickness=0, bd=0)
        self.scan.pack(fill="x", pady=(0, 10))
        self.progress = ttk.Progressbar(inner, mode="determinate", maximum=100, style="Clinical.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(0, 14))

        row = tk.Frame(inner, bg=INK_2)
        row.pack(fill="x")
        tk.Label(row, textvariable=self.status, bg=INK_2, fg="#B7CBC9", font=(self.body_font, 11), wraplength=560, justify="left").pack(side="left", anchor="w")
        self.run_button = ttk.Button(row, text="Maskelemeyi başlat", style="Primary.TButton", command=self._start)
        self.run_button.pack(side="right")
        self.run_button.state(["disabled"])
        self.open_button = ttk.Button(row, text="Çıktı klasörünü aç", style="Secondary.TButton", command=self._open_output)
        self.open_button.pack(side="right", padx=(10, 0))
        self.open_button.state(["disabled"])

    def _build_hero(self) -> None:
        hero = tk.Frame(self, bg=INK)
        hero.pack(fill="x")
        inner = tk.Frame(hero, bg=INK, padx=26, pady=20)
        inner.pack(fill="x")

        top = tk.Frame(inner, bg=INK)
        top.pack(fill="x")
        self._brand_mark(top).pack(side="left")
        title_box = tk.Frame(top, bg=INK)
        title_box.pack(side="left", padx=(14, 0))
        tk.Label(title_box, text="KLİNİK BELGE GÜVENLİĞİ", bg=INK, fg="#6FD0BC", font=(self.mono_font, 9, "bold")).pack(anchor="w")
        tk.Label(title_box, text="Hasta kimliğini çıkar, raporu koru", bg=INK, fg="white", font=(self.heading_font, 24, "bold")).pack(anchor="w")
        tk.Label(top, text="Yalnızca bu bilgisayarda · bulut yok", bg=INK, fg="#9FB9B8", font=(self.body_font, 11)).pack(side="right", anchor="e")

        pipeline = tk.Frame(inner, bg=INK)
        pipeline.pack(fill="x", pady=(18, 2))
        self.step_dots: list[tk.Canvas] = []
        self.step_labels: list[tk.Label] = []
        for index, name in enumerate(STEPS):
            step = tk.Frame(pipeline, bg=INK)
            step.pack(side="left")
            dot = tk.Canvas(step, width=26, height=26, bg=INK, highlightthickness=0, bd=0)
            dot.pack(side="left")
            label = tk.Label(step, text=name, bg=INK, fg="#7E9796", font=(self.body_font, 11))
            label.pack(side="left", padx=(8, 0))
            self.step_dots.append(dot)
            self.step_labels.append(label)
            if index < len(STEPS) - 1:
                tk.Frame(pipeline, bg="#2C4C50", height=1, width=22).pack(side="left", padx=10, pady=(13, 0))
        self._render_step(0)

    def _brand_mark(self, parent: tk.Widget) -> tk.Canvas:
        canvas = tk.Canvas(parent, width=40, height=40, bg=INK, highlightthickness=0, bd=0)
        canvas.create_rectangle(4, 4, 36, 36, fill="#123138", outline="#2C4C50")
        for offset, width in ((11, 22), (17, 22), (23, 12)):
            canvas.create_rectangle(10, offset, 10 + width, offset + 3, fill="#5C8F86", outline="")
        canvas.create_rectangle(10, 29, 32, 32, fill=REDACT, outline="")
        return canvas

    # ---- selection ------------------------------------------------------
    def _choose_files(self) -> None:
        selected = filedialog.askopenfilenames(
            parent=self.root,
            title="Hastane belgelerini seçin",
            filetypes=(("Desteklenen belgeler", " ".join(f"*{ext}" for ext in sorted(SUPPORTED_SUFFIXES))), ("Tüm dosyalar", "*.*")),
        )
        self._add_files([Path(name) for name in selected])

    def _add_files(self, paths: list[Path]) -> None:
        known = {path.resolve() for path in self.files}
        for path in valid_input_files(paths):
            if path not in known:
                self.files.append(path)
                known.add(path)
                self.tree.insert("", "end", iid=str(path), values=(path.name, path.suffix[1:].upper(), "Hazır", "—"))
        if self.files and not self.output_directory.get():
            self.output_directory.set(str(self.files[0].parent / "Mask Data Çıktıları"))
        self._refresh_controls()

    def _choose_output(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Çıktı klasörünü seçin", mustexist=False)
        if chosen:
            self.output_directory.set(chosen)
            self._refresh_controls()

    def _remove_selected(self) -> None:
        selected = set(self.tree.selection())
        self.files = [path for path in self.files if str(path) not in selected]
        for item in selected:
            self.tree.delete(item)
            self.messages.pop(item, None)
        self._refresh_controls()

    def _clear(self) -> None:
        self.files.clear()
        self.messages.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.detail.set("Henüz belge eklenmedi.")
        self.progress["value"] = 0
        self.status.set("PDF, Excel, Word, görüntü veya metin belgesi ekleyin.")
        self._render_step(0)
        self._refresh_controls()

    def _refresh_controls(self) -> None:
        self.file_count.configure(text=f"{len(self.files)} belge")
        ready = bool(self.files) and bool(self.output_directory.get()) and not self.busy
        self.run_button.state(["!disabled"] if ready else ["disabled"])

    def _show_detail(self, _event=None) -> None:
        selected = self.tree.selection()
        if not selected:
            return
        item = selected[0]
        self.detail.set(self.messages.get(item, f"Kaynak: {item}"))

    # ---- pipeline rendering --------------------------------------------
    def _render_step(self, active: int) -> None:
        for index, dot in enumerate(self.step_dots):
            dot.delete("all")
            if index < active:
                dot.create_oval(4, 4, 22, 22, fill=ACCENT, outline="")
                dot.create_line(9, 13, 12, 16, 18, 9, fill="white", width=2)
            elif index == active:
                dot.create_oval(3, 3, 23, 23, outline=ACCENT, width=2)
                dot.create_oval(9, 9, 17, 17, fill=ACCENT, outline="")
            else:
                dot.create_oval(6, 6, 20, 20, fill="#1C3C41", outline="")
            self.step_labels[index].configure(fg="#EAF4F2" if index <= active else "#7E9796")

    # ---- busy -----------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        widgets = (self.add_button, self.remove_button, self.clear_button, self.destination_button, self.run_button)
        for widget in widgets:
            widget.state(["disabled"] if busy else ["!disabled"])
        self.run_button.configure(text="İşleniyor…" if busy else "Hepsini maskele")
        if not busy:
            self._refresh_controls()

    def _start(self) -> None:
        if not self.files or not self.output_directory.get():
            return
        self._set_busy(True)
        self.open_button.state(["disabled"])
        self.progress["value"] = 0
        self.step_index = 0
        self._render_step(0)
        self.status.set(f"0 / {len(self.files)} belge işlendi.")
        for path in self.files:
            self.tree.set(str(path), "status", "Bekliyor")
            self.tree.set(str(path), "redacted", "—")
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        def progress(index: int, total: int, result: BatchResult | None) -> None:
            self.events.put(("progress", index, total, result))

        try:
            workers = max(1, min(4, (os.cpu_count() or 2) // 2))
            results = mask_many(tuple(self.files), Path(self.output_directory.get()), progress, workers=workers)
        except Exception as error:  # noqa: BLE001
            logger.exception("toplu maskeleme başarısız")
            self.events.put(("fatal", describe(error)))
        else:
            self.events.put(("finished", results))

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    _, index, total, result = event
                    path = self.files[index]
                    item = str(path)
                    if result is None:
                        self.step_index = 0
                        self._render_step(self.step_index)
                        self.tree.set(item, "status", "Taranıyor…")
                        self.tree.see(item)
                        self.status.set(f"{index} / {total} · {path.name} taranıyor ve maskeleniyor")
                    elif result.ok:
                        self.step_index = len(STEPS) - 1
                        self._render_step(self.step_index)
                        self.tree.set(item, "status", "Tamamlandı")
                        self.tree.set(item, "redacted", str(result.redacted))
                        self.messages[item] = f"Çıktı: {result.output} • {result.redacted} alan maskelendi. Paylaşmadan önce gözle kontrol edin."
                        self.progress["value"] = (index + 1) * 100 / total
                    else:
                        self.step_index = 0
                        self._render_step(0)
                        self.tree.set(item, "status", "Hata")
                        self.tree.set(item, "redacted", "—")
                        self.messages[item] = f"İşlenemedi: {result.error} Kaynağı düzeltip yeniden deneyin."
                        self.progress["value"] = (index + 1) * 100 / total
                elif event[0] == "finished":
                    results = event[1]
                    succeeded = sum(result.ok for result in results)
                    failed = len(results) - succeeded
                    self.status.set(
                        f"{succeeded} belge tamamlandı."
                        + (f" {failed} belge işlenemedi; hata satırını seçerek ayrıntıyı görün." if failed else " Çıktıları paylaşmadan önce gözle kontrol edin.")
                    )
                    if failed == 0 and succeeded:
                        self._render_step(len(STEPS))
                    self._set_busy(False)
                    if succeeded:
                        self.open_button.state(["!disabled"])
                elif event[0] == "fatal":
                    self.status.set(
                        f"İşlem başlatılamadı: {event[1]} Ayrıntı: {log_path()}"
                    )
                    self._set_busy(False)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    # ---- animation ------------------------------------------------------
    def _tick(self) -> None:
        self._ticks += 1
        if self.busy and self._ticks % 9 == 0 and self.step_index < WORK_STEPS[-1]:
            self.step_index += 1
            self._render_step(self.step_index)
        width = max(self.scan.winfo_width(), 1)
        self._scan = (self._scan + (3.2 if self.busy else 1.1)) % (width + 160)
        self.scan.delete("all")
        x = self._scan - 160
        shades = ("#6FA79C", "#2E7E70", ACCENT) if self.busy else ("#D3E0DE", "#C6D6D3", "#B7CBC7")
        for offset, shade in ((0, shades[0]), (14, shades[1]), (30, shades[2])):
            self.scan.create_rectangle(max(x + offset, 0), 1, min(x + offset + 120, width), 7, fill=shade, outline="")
        self.root.after(60, self._tick)

    def _open_output(self) -> None:
        directory = self.output_directory.get()
        if not directory:
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", directory])
        elif sys.platform == "win32":
            subprocess.Popen(["explorer", directory])
        else:
            subprocess.Popen(["xdg-open", directory])


def main(argv: list[str] | None = None) -> None:
    configure_logging()
    args = build_parser().parse_args(argv)
    if args.context_filter:
        results = mask_next_to_sources(args.files)
        for result in results:
            if result.error:
                print(f"{result.source}: {result.error}", file=sys.stderr)
        raise SystemExit(0 if results and all(result.ok for result in results) else 1)
    root = tk.Tk()
    MaskDataDesktop(
        root,
        initial_files=args.files,
        output_directory=args.output_dir,
        auto_start=args.filter,
    )
    root.mainloop()


if __name__ == "__main__":
    main()
