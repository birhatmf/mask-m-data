from __future__ import annotations

import argparse
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, ttk

from .batch import BatchResult, mask_many, mask_next_to_sources


BG = "#EAF4F2"
CARD = "#FFFFFF"
TEXT = "#16343A"
MUTED = "#536B6F"
PRIMARY = "#0B6B7C"
ACCENT = "#147A64"
BORDER = "#B7D0CC"
ERROR = "#A82920"
SUPPORTED_SUFFIXES = {".pdf", ".xlsx"}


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


class MaskDataDesktop(ttk.Frame):
    def __init__(
        self,
        root: tk.Tk,
        initial_files: list[Path] | None = None,
        output_directory: Path | None = None,
        auto_start: bool = False,
    ) -> None:
        super().__init__(root, padding=(28, 22, 28, 24), style="App.TFrame")
        self.root = root
        self.files: list[Path] = []
        self.messages: dict[str, str] = {}
        self.events: queue.Queue[tuple] = queue.Queue()
        self.output_directory = tk.StringVar(value=str(output_directory.resolve()) if output_directory else "")
        self.status = tk.StringVar(value="PDF veya XLSX belgelerini seçerek başlayın.")
        self.detail = tk.StringVar(value="Belge seçilmedi.")
        self._configure_window()
        self._build()
        self.pack(fill="both", expand=True)
        self._add_files(initial_files or [])
        if auto_start and self.files:
            self.status.set(f"{len(self.files)} belge sağ tık menüsünden alındı; maskeleme başlatılıyor…")
            self.root.after(350, self._start)
        self.root.after(100, self._poll_events)

    def _configure_window(self) -> None:
        self.root.title("Mask Data — Yerel belge maskeleme")
        self.root.geometry("960x720")
        self.root.minsize(740, 600)
        self.root.configure(background=BG)

        families = set(tkfont.families(self.root))
        body = next(
            (name for name in ("Atkinson Hyperlegible", "Avenir Next", "Segoe UI", "DejaVu Sans", "Arial") if name in families),
            "TkDefaultFont",
        )
        heading = next(
            (name for name in ("Avenir Next Condensed", "Segoe UI Semibold", "Arial Narrow", body) if name in families),
            body,
        )
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("App.TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD, bordercolor=BORDER, relief="solid")
        style.configure("TLabel", background=BG, foreground=TEXT, font=(body, 13))
        style.configure("Card.TLabel", background=CARD, foreground=TEXT, font=(body, 13))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(body, 12))
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=(body, 11))
        style.configure("Title.TLabel", background=BG, foreground=TEXT, font=(heading, 26, "bold"))
        style.configure("Eyebrow.TLabel", background=BG, foreground=PRIMARY, font=(body, 10, "bold"))
        style.configure("Primary.TButton", background=PRIMARY, foreground="white", font=(body, 13, "bold"), padding=(18, 11), borderwidth=0)
        style.map("Primary.TButton", background=[("active", "#075261"), ("disabled", "#9EBFC3")])
        style.configure("Secondary.TButton", background=CARD, foreground=PRIMARY, font=(body, 12, "bold"), padding=(13, 9), bordercolor=PRIMARY)
        style.map("Secondary.TButton", background=[("active", "#DCEBE8")])
        style.configure("Quiet.TButton", background=CARD, foreground=TEXT, font=(body, 11), padding=(10, 7), bordercolor=BORDER)
        style.configure("Files.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, rowheight=34, font=(body, 11), bordercolor=BORDER)
        style.configure("Files.Treeview.Heading", background="#DCEBE8", foreground=TEXT, font=(body, 10, "bold"), padding=(6, 7))
        style.map("Files.Treeview", background=[("selected", PRIMARY)], foreground=[("selected", "white")])
        style.configure("Clinical.Horizontal.TProgressbar", background=ACCENT, troughcolor="#DCEBE8", bordercolor="#DCEBE8")

    def _build(self) -> None:
        header = ttk.Frame(self, style="App.TFrame")
        header.pack(fill="x", pady=(0, 14))
        ttk.Label(header, text="KLİNİK BELGE GÜVENLİĞİ", style="Eyebrow.TLabel").pack(anchor="w")
        ttk.Label(header, text="Hasta raporlarını cihazınızda maskeleyin", style="Title.TLabel").pack(anchor="w", pady=(4, 4))
        ttk.Label(
            header,
            text="Dosyalar bu bilgisayardan ayrılmaz. Birden çok PDF veya Excel belgesini tek işlemde hazırlayabilirsiniz.",
            style="Muted.TLabel",
        ).pack(anchor="w")

        card = ttk.Frame(self, style="Card.TFrame", padding=16)
        card.pack(fill="both", expand=True)

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill="x", pady=(0, 12))
        self.add_button = ttk.Button(actions, text="Belge ekle", style="Secondary.TButton", command=self._choose_files)
        self.add_button.pack(side="left")
        self.remove_button = ttk.Button(actions, text="Seçileni kaldır", style="Quiet.TButton", command=self._remove_selected)
        self.remove_button.pack(side="left", padx=(8, 0))
        self.clear_button = ttk.Button(actions, text="Listeyi temizle", style="Quiet.TButton", command=self._clear)
        self.clear_button.pack(side="left", padx=(8, 0))
        self.file_count = ttk.Label(actions, text="0 belge", style="CardMuted.TLabel")
        self.file_count.pack(side="right")

        ttk.Label(card, text="Seçilen belgeler", style="Card.TLabel").pack(anchor="w", pady=(0, 6))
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
        self.tree.heading("file", text="Dosya")
        self.tree.heading("format", text="Tür")
        self.tree.heading("status", text="Durum")
        self.tree.heading("redacted", text="Maskelenen")
        self.tree.column("file", minwidth=260, width=450, stretch=True)
        self.tree.column("format", minwidth=64, width=75, stretch=False, anchor="center")
        self.tree.column("status", minwidth=110, width=130, stretch=False)
        self.tree.column("redacted", minwidth=90, width=100, stretch=False, anchor="center")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._show_detail)

        detail = ttk.Label(card, textvariable=self.detail, style="CardMuted.TLabel", wraplength=850)
        detail.pack(fill="x", anchor="w", pady=(8, 14))

        destination = ttk.Frame(card, style="Card.TFrame")
        destination.pack(fill="x")
        ttk.Label(destination, text="Çıktı klasörü", style="Card.TLabel").pack(anchor="w")
        destination_row = ttk.Frame(destination, style="Card.TFrame")
        destination_row.pack(fill="x", pady=(5, 0))
        self.destination_entry = ttk.Entry(destination_row, textvariable=self.output_directory, state="readonly")
        self.destination_entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.destination_button = ttk.Button(destination_row, text="Değiştir", style="Quiet.TButton", command=self._choose_output)
        self.destination_button.pack(side="left", padx=(8, 0))

        footer = ttk.Frame(self, style="App.TFrame")
        footer.pack(fill="x", pady=(12, 0))
        self.progress = ttk.Progressbar(footer, mode="determinate", maximum=100, style="Clinical.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(0, 8))
        ttk.Label(footer, textvariable=self.status, style="Muted.TLabel", wraplength=650).pack(side="left", anchor="w")
        self.open_button = ttk.Button(footer, text="Çıktı klasörünü aç", style="Secondary.TButton", command=self._open_output)
        self.open_button.pack(side="right", padx=(8, 0))
        self.open_button.state(["disabled"])
        self.run_button = ttk.Button(footer, text="Hepsini maskele", style="Primary.TButton", command=self._start)
        self.run_button.pack(side="right")
        self.run_button.state(["disabled"])

    def _choose_files(self) -> None:
        selected = filedialog.askopenfilenames(
            parent=self.root,
            title="Hastane belgelerini seçin",
            filetypes=(("Desteklenen belgeler", "*.pdf *.xlsx"), ("PDF", "*.pdf"), ("Excel", "*.xlsx")),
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
        self.detail.set("Belge seçilmedi.")
        self.progress["value"] = 0
        self.status.set("PDF veya XLSX belgelerini seçerek başlayın.")
        self._refresh_controls()

    def _refresh_controls(self) -> None:
        self.file_count.configure(text=f"{len(self.files)} belge")
        if self.files and self.output_directory.get():
            self.run_button.state(["!disabled"])
        else:
            self.run_button.state(["disabled"])

    def _show_detail(self, _event=None) -> None:
        selected = self.tree.selection()
        if not selected:
            return
        item = selected[0]
        self.detail.set(self.messages.get(item, f"Kaynak: {item}"))

    def _set_busy(self, busy: bool) -> None:
        widgets = (self.add_button, self.remove_button, self.clear_button, self.destination_button, self.run_button)
        for widget in widgets:
            widget.state(["disabled"] if busy else ["!disabled"])
        if not busy:
            self._refresh_controls()

    def _start(self) -> None:
        if not self.files or not self.output_directory.get():
            return
        self._set_busy(True)
        self.open_button.state(["disabled"])
        self.progress["value"] = 0
        self.status.set(f"0 / {len(self.files)} belge işlendi.")
        for path in self.files:
            self.tree.set(str(path), "status", "Bekliyor")
            self.tree.set(str(path), "redacted", "—")
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        def progress(index: int, total: int, result: BatchResult | None) -> None:
            self.events.put(("progress", index, total, result))

        try:
            results = mask_many(tuple(self.files), Path(self.output_directory.get()), progress)
        except Exception as error:
            self.events.put(("fatal", str(error) or type(error).__name__))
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
                        self.tree.set(item, "status", "İşleniyor…")
                        self.tree.see(item)
                        self.status.set(f"{index} / {total} belge işlendi. {path.name} işleniyor.")
                    elif result.ok:
                        self.tree.set(item, "status", "Tamamlandı")
                        self.tree.set(item, "redacted", str(result.redacted))
                        self.messages[item] = f"Çıktı: {result.output} • {result.redacted} alan maskelendi. Paylaşmadan önce gözle kontrol edin."
                        self.progress["value"] = (index + 1) * 100 / total
                    else:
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
                    self._set_busy(False)
                    if succeeded:
                        self.open_button.state(["!disabled"])
                elif event[0] == "fatal":
                    self.status.set(f"İşlem başlatılamadı: {event[1]} Çıktı klasörünü kontrol edip yeniden deneyin.")
                    self._set_busy(False)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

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
