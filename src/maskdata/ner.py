"""Cümle bazlı NER. Model kısa cümlelerle eğitildiği için sayfa bloğu değil cümle görür."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from pathlib import Path

import numpy as np

from .model import MaskError

_SPLIT = re.compile(r"(?<=[a-zçğıöşü0-9)][.!?])\s+(?=[A-ZÇĞİÖŞÜ])|(?<=[A-ZÇĞİÖŞÜ]{4}[.!?])\s+(?=[A-ZÇĞİÖŞÜ])")
_WANTED = {"PERSON": "PERSON", "PER": "PERSON", "KISI_AD_SOYAD": "PERSON", "ADDRESS": "ADDRESS", "ADRES": "ADDRESS"}
_HEALTH = {"HEALTH_DATA", "SAGLIK_BILGISI"}


def model_dir(name: str = "ner") -> Path | None:
    roots = [os.environ.get("MASKDATA_NER_DIR" if name == "ner" else "MASKDATA_NER_EN_DIR"), Path(getattr(sys, "_MEIPASS", ".")) / "models" / name,
             Path(__file__).resolve().parents[2] / "models" / name, Path.home() / ".maskdata" / "models" / name]
    for root in roots:
        if root and all((Path(root) / f).is_file() for f in ("config.json", "tokenizer.json")) and list(Path(root).glob("*.onnx")):
            return Path(root)
    return None


def segments(text: str) -> list[tuple[int, int]]:
    """Cümle aralıkları. Sayfa kenarında bölünen satırlar birleştirilir."""
    lines, pos = [], 0
    for line in text.split("\n"):
        lines.append((pos, pos + len(line)))
        pos += len(line) + 1
    widest = max((e - s for s, e in lines), default=0)
    joined: list[list[int]] = []
    for s, e in lines:
        raw = text[s:e]
        if joined and raw.strip():
            ps, pe = joined[-1]
            prev = text[text.rfind("\n", ps, pe) + 1 if "\n" in text[ps:pe] else ps:pe]
            if len(prev) > 55 and len(prev) > widest * 0.6 and "\t" not in prev + raw and prev.rstrip()[-1:] not in ".:!?" and ":" not in raw[:28]:
                joined[-1][1] = e
                continue
        joined.append([s, e])
    out = []
    for s, e in joined:
        p = s
        for m in _SPLIT.finditer(text, s, e):
            out.append((p, m.start()))
            p = m.end()
        out.append((p, e))
    return [(s, e) for s, e in out if sum(c.isalpha() for c in text[s:e]) >= 4]


class Ner:
    def __init__(self, folder: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        names = {int(k): v.split("-", 1)[-1].upper() for k, v in cfg["id2label"].items()}
        self.columns = {k: [i for i, n in names.items() if _WANTED.get(n) == k] for k in ("PERSON", "ADDRESS")}
        self.health = [i for i, n in names.items() if n in _HEALTH]
        self.tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        for off in ("no_truncation", "no_padding"):      # tokenizers 1.x bu yöntemleri kaldırdı
            if hasattr(self.tok, off):
                getattr(self.tok, off)()
        self.cls = self.tok.token_to_id("[CLS]")
        self.sep = self.tok.token_to_id("[SEP]")
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        self.sess = ort.InferenceSession(str(sorted(folder.glob("*.onnx"))[0]), opt, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}

    def _run(self, batch: list[list[int]]) -> list[np.ndarray]:
        n = max(map(len, batch)) + 2
        ids = np.zeros((len(batch), n), np.int64)
        mask = np.zeros_like(ids)
        for i, seq in enumerate(batch):
            ids[i, :len(seq) + 2] = [self.cls, *seq, self.sep]
            mask[i, :len(seq) + 2] = 1
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        logits = self.sess.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
        logits = np.exp(logits - logits.max(-1, keepdims=True))
        probs = logits / logits.sum(-1, keepdims=True)
        return [probs[i, 1:len(seq) + 1] for i, seq in enumerate(batch)]

    def score(self, text: str, table: bool = False) -> dict[str, np.ndarray]:
        """Karakter başına kişi, adres ve sağlık olasılığı."""
        out = {k: np.zeros(len(text), np.float32) for k in ("PERSON", "ADDRESS", "HEALTH")}
        where: dict[str, list[int]] = {}
        for s, e in segments(text):
            sent = text[s:e].replace("\n", " ")
            if table:        # tablolarda satırlar çoğunlukla yalnızca tarih ve tutarda ayrılır; tekrar hesaplanmasın
                sent = re.sub(r"\d", "1", sent)
            where.setdefault(sent, []).append(s)
        jobs = []
        for sent, enc in zip(where, self.tok.encode_batch(list(where), add_special_tokens=False)):
            for i in range(0, max(1, len(enc.ids)), 400):
                jobs.append((sent, enc.ids[i:i + 400], enc.offsets[i:i + 400]))
        jobs.sort(key=lambda j: len(j[1]))
        for i in range(0, len(jobs), 8):
            chunk = jobs[i:i + 8]
            for (sent, _, offsets), p in zip(chunk, self._run([j[1] for j in chunk])):
                cols = {k: p[:, v].sum(1) if v else np.zeros(len(p)) for k, v in {**self.columns, "HEALTH": self.health}.items()}
                for t, (a, b) in enumerate(offsets):
                    for base in where[sent]:
                        for k in out:
                            out[k][base + a:base + b] = cols[k][t]
        return out


class English:
    """İngilizce kişisel veri modeli (RoBERTa, BIO'suz etiketler). 256 parçalık, örtüşen pencerelerle çalışır."""

    KINDS = {"NAME": "PERSON", "EMAIL": "EMAIL", "PHONE": "PHONE", "ADDRESS": "ADDRESS", "SSN": "ID", "CARD": "CARD", "PASSWORD": "SECRET", "USERNAME": "ID",
             "DOB": "BIRTH", "DRIVER": "ID", "IP": "IP", "ACCOUNT": "ID", "ID_NUM": "ID", "SECRET": "SECRET"}

    def __init__(self, folder: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        self.columns = {int(i): self.KINDS[n] for i, n in cfg["id2label"].items() if n in self.KINDS}
        self.first, self.last = cfg["bos_token_id"], cfg["eos_token_id"]
        self.tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        for off in ("no_truncation", "no_padding"):
            if hasattr(self.tok, off):
                getattr(self.tok, off)()
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        self.sess = ort.InferenceSession(str(sorted(folder.glob("*.onnx"))[0]), opt, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}

    def score(self, text: str, blocks: list[tuple[int, int]]) -> dict[str, np.ndarray]:
        out = {k: np.zeros(len(text), np.float32) for k in dict.fromkeys(self.columns.values())}
        for start, end in blocks:
            enc = self.tok.encode(text[start:end], add_special_tokens=False)
            for i in range(0, len(enc.ids), 190):
                ids = np.array([[self.first, *enc.ids[i:i + 254], self.last]], np.int64)
                feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
                logits = self.sess.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0][0, 1:-1]
                probs = np.exp(logits - logits.max(-1, keepdims=True))
                probs /= probs.sum(-1, keepdims=True)
                for (a, b), p in zip(enc.offsets[i:i + 254], probs):
                    for c, kind in self.columns.items():
                        if p[c] > 0.01:
                            out[kind][start + a:start + b] = np.maximum(out[kind][start + a:start + b], p[c])
                if i + 254 >= len(enc.ids):
                    break
        return out


_lock = threading.Lock()
_engine: Ner | None = None
_english: English | None = None


def english() -> English | None:
    global _english
    with _lock:
        if _english is None and (folder := model_dir("ner-en")):
            try:
                _english = English(folder)
            except Exception as exc:
                raise MaskError("İngilizce ad tanıma modeli açılamadı, belge işlenmedi. Uygulamayı yeniden kurun.") from exc
        return _english


def get() -> Ner | None:
    global _engine
    with _lock:
        if _engine is None and (folder := model_dir()):
            try:
                _engine = Ner(folder)
            except Exception as exc:
                raise MaskError("Ad tanıma modeli açılamadı, belge işlenmedi. Uygulamayı yeniden kurun.") from exc
        return _engine
