"""OCR doğruluk ölçümü.

Dijital PDF'in metin katmanını referans alıp OCR çıktısını karşılaştırır.
Sıraya duyarlı CER yanında, sıradan bağımsız kelime/karakter örtüşmesi de
raporlanır; böylece okuma sırası bozuk ama içerik doğru olan sayfalar yanlış
"kötü" diye işaretlenmez.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

TR_CHARS = set("şğıİöüçŞĞÖÜÇ")

# OCR'ın sık karıştırdığı rakam benzeri karakterler; yalnızca tanı için kullanılır.
LOOKALIKE_DIGITS = str.maketrans(
    {"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "İ": "1", "ı": "1", "S": "5", "B": "8", "Z": "2", "G": "6", "b": "6"}
)


@dataclass(frozen=True, slots=True)
class Metrics:
    cer: float
    wer: float
    substitutions: int
    insertions: int
    deletions: int
    matches: int
    ref_len: int
    ref_words: int
    tr_cer: float
    confusion: tuple[tuple[str, str, int], ...]

    def as_dict(self) -> dict:
        return {
            "cer": round(self.cer, 4),
            "wer": round(self.wer, 4),
            "substitutions": self.substitutions,
            "insertions": self.insertions,
            "deletions": self.deletions,
            "matches": self.matches,
            "ref_len": self.ref_len,
            "ref_words": self.ref_words,
            "tr_cer": round(self.tr_cer, 4),
            "top_confusions": [list(item) for item in self.confusion[:15]],
        }


def normalize(text: str) -> str:
    return " ".join(text.replace("\u00ad", "").split())


def normalize_lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.replace("\u00ad", "").splitlines()]


def tokenize(text: str) -> Counter:
    return Counter(re.findall(r"\w+|[^\w\s]", text.casefold()))


def align(ref: str, hyp: str) -> list[tuple[str, str, str]]:
    """Levenshtein hizalaması; her adım (kind, ref_char, hyp_char) döner."""
    if not ref:
        return [("ins", "", char) for char in hyp]
    if not hyp:
        return [("del", char, "") for char in ref]

    n, m = len(ref), len(hyp)
    costs = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        costs[i][0] = i
    for j in range(m + 1):
        costs[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            substitution = costs[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1])
            costs[i][j] = min(costs[i - 1][j] + 1, costs[i][j - 1] + 1, substitution)

    ops: list[tuple[str, str, str]] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ref[i - 1] == hyp[j - 1]:
            ops.append(("eq", ref[i - 1], hyp[j - 1]))
            i -= 1
            j -= 1
        elif i > 0 and j > 0 and costs[i][j] == costs[i - 1][j - 1] + 1:
            ops.append(("sub", ref[i - 1], hyp[j - 1]))
            i -= 1
            j -= 1
        elif i > 0 and costs[i][j] == costs[i - 1][j] + 1:
            ops.append(("del", ref[i - 1], ""))
            i -= 1
        else:
            ops.append(("ins", "", hyp[j - 1]))
            j -= 1
    ops.reverse()
    return ops


def evaluate(reference: str, hypothesis: str, max_chars: int = 20000) -> Metrics:
    ref = normalize(reference)[:max_chars]
    hyp = normalize(hypothesis)[:max_chars]
    ops = align(ref, hyp)
    subs = sum(1 for kind, _, _ in ops if kind == "sub")
    ins = sum(1 for kind, _, _ in ops if kind == "ins")
    dels = sum(1 for kind, _, _ in ops if kind == "del")
    matches = sum(1 for kind, _, _ in ops if kind == "eq")

    tr_ref_len = sum(1 for char in ref if char in TR_CHARS)
    tr_errors = sum(1 for kind, a, _ in ops if kind == "sub" and a in TR_CHARS)

    ref_words = ref.split()
    hyp_words = hyp.split()
    word_ops = align(ref_words, hyp_words)
    word_errors = sum(1 for kind, _, _ in word_ops if kind != "eq")

    confusion: Counter[tuple[str, str]] = Counter()
    for kind, a, b in ops:
        if kind == "sub":
            confusion[(a, b)] += 1

    return Metrics(
        cer=sum((subs, ins, dels)) / max(1, len(ref)),
        wer=word_errors / max(1, len(ref_words)),
        substitutions=subs,
        insertions=ins,
        deletions=dels,
        matches=matches,
        ref_len=len(ref),
        ref_words=len(ref_words),
        tr_cer=tr_errors / max(1, tr_ref_len),
        confusion=tuple(confusion.most_common(20)),
    )


def token_f1(reference: str, hypothesis: str) -> tuple[float, float, float]:
    ref_tokens = tokenize(reference)
    hyp_tokens = tokenize(hypothesis)
    if not ref_tokens or not hyp_tokens:
        return 0.0, 0.0, 0.0
    overlap = sum((ref_tokens & hyp_tokens).values())
    precision = overlap / sum(hyp_tokens.values())
    recall = overlap / sum(ref_tokens.values())
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def char_recall(reference: str, hypothesis: str) -> float:
    ref_chars = Counter(reference.replace(" ", ""))
    hyp_chars = Counter(hypothesis.replace(" ", ""))
    if not ref_chars:
        return 1.0
    return sum((ref_chars & hyp_chars).values()) / sum(ref_chars.values())


def soft_normalize(text: str) -> str:
    base = normalize(text)
    for mark in ".,;:/()%-+*<>":
        base = base.replace(f" {mark}", mark).replace(f"{mark} ", mark)
    return base


def soft_cer(reference: str, hypothesis: str, max_chars: int = 20000) -> float:
    ref = soft_normalize(reference)[:max_chars]
    hyp = soft_normalize(hypothesis)[:max_chars]
    if not ref:
        return 0.0
    errors = sum(1 for kind, _, _ in align(ref, hyp) if kind != "eq")
    return errors / len(ref)


def line_set_cer(reference: str, hypothesis: str) -> float:
    """Satır sırasını yok sayan CER; okuma sırası cezasını düşürür."""
    ref_lines = sorted(line for line in normalize_lines(reference) if line)
    hyp_lines = sorted(line for line in normalize_lines(hypothesis) if line)
    ref_text = "\n".join(ref_lines)
    hyp_text = "\n".join(hyp_lines)
    if not ref_text:
        return 0.0
    errors = sum(1 for kind, _, _ in align(ref_text, hyp_text) if kind != "eq")
    return errors / len(ref_text)
