"""Veritabanı tabloları: sütun adı ve içeriğe göre karar verir. Satır sayısıyla doğru orantılı çalışır."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import replace

from . import clinical, labels, rules
from .model import Doc, Span, fold

_EMPTY = {"null", "none", "nan", "yok", "bilinmiyor", "belirtilmemis", "true", "false", "unknown"}
_TIME = re.compile(r"\d{4}-\d{1,2}-\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}(?::?\d{2})?)?)?|\d{1,2}[./-]\d{1,2}[./-]\d{4}(?: \d{1,2}:\d{2}(?::\d{2})?)?|-?\d+[.,]\d+")
_CHUNK = 6000


def role_of(name: str):
    if name == labels.STRUCT:
        return labels.STRUCT
    table, _, column = name.rpartition(".")
    return labels.db_role(table, column)


def column_key(doc: Doc, name: str) -> str:
    """Onayın saklandığı ad. SQL'de "tablo.sutun"; CSV ve Excel'de tablo adı olmadığı için başlık satırının özeti eklenir."""
    return f"{doc.sign}:{fold(name)}" if doc.sign else fold(name)


def _shut(v: str, spans: list[Span]) -> str | None:
    """Kapalı sütundaki hücrenin türü. Sayı sayı, tarih tarih kalsın ki kopya yüklenebilsin."""
    v, kind = v.strip(), _whole(v, "CUSTOM")
    if kind != "CUSTOM" or len(v) == 1 and v.isalpha():      # "t" ve "f" gibi tek harfli bayraklar
        return kind if kind == "EMAIL" else None
    if len(spans) == 1 and spans[0].why != "yapay zekâ" and spans[0].end - spans[0].start == len(v):
        return spans[0].kind
    if _TIME.fullmatch(v) and re.search(r"\d[-/.]\d+[-/.]\d", v):
        return "DATE"
    return "ID" if re.fullmatch(r"[\d.,+-]+|[0-9a-fA-F-]{16,}", v) else "CUSTOM"


def _telling(v: str) -> bool:
    """İçinde kişisel veri olabilecek kadar metin ya da uzun numara var mı?"""
    rest = _TIME.sub("", v)
    return sum(c.isalpha() for c in rest) >= 3 and fold(v.strip()) not in _EMPTY or sum(c.isdigit() for c in rest) >= 7


def _whole(value: str, kind: str) -> str | None:
    """Kişisel sütundaki hücrenin türü; kapatılacak bir şey yoksa None."""
    v = value.strip()
    letters = sum(c.isalpha() for c in v)
    if fold(v) in _EMPTY or not letters and not any(c.isdigit() for c in v):
        return None
    if kind == "PERSON" and not letters:
        return None                      # "doktor = 12" başka tablonun anahtarıdır
    if rules.EMAIL.search(v):
        return "EMAIL"
    if kind in ("PHONE", "TCKN", "BIRTH", "CARD") and letters >= 3:
        return "CUSTOM"                  # telefon sütununa yazılmış açıklama
    return kind


def _guess(values: Counter, found: dict[str, list[Span]], is_id: bool) -> str | None:
    """Adı tanınmayan sütunda değerlerin en az yarısı aynı türdense sütunun tamamı o türdendir."""
    kinds, names = Counter(), 0
    for v in values:
        if any(c in "0123456789" for c in v) and rules.valid_tckn(v.strip()):
            kinds["TCKN"] += 1
            continue
        for s in found.get(v, ()):
            if s.why == "yapay zekâ" and " " not in v.strip():
                continue                     # "CREATE", "LOGIN" gibi kodları model ad sanabiliyor
            if s.end - s.start >= len(v.strip()) - 1:
                kinds[s.kind] += 1
                break
        words = v.split()
        names += 2 <= len(words) <= 4 and all(re.fullmatch(r"[^\W\d_][^\W\d_'’.-]*", w) for w in words) and fold(words[0]) in clinical.words("adlar.txt") and not clinical.is_common(words[-1])
    if not is_id and names >= 2:
        kinds["PERSON"] = max(kinds["PERSON"], names)
    if not kinds:
        return None
    kind, n = kinds.most_common(1)[0]
    if is_id and kind not in ("TCKN", "EMAIL"):
        return None
    return kind if n * 2 >= len(values) and (n >= 3 or kind in ("TCKN", "EMAIL", "IBAN") or kind == "PERSON" and n >= 2) else None


def detect(doc: Doc, opt):
    from . import detect as det
    from . import ner

    text = doc.text
    roles = {name: role_of(name) for name in {c[2] for c in doc.cells}}
    keep = {" ".join(fold(w).split()) for w in opt.keep}
    always = [w for w in opt.always if w.strip()]
    columns: dict[str, Counter] = defaultdict(Counter)
    for a, b, name in doc.cells:
        columns[name][text[a:b]] += 1

    for name in roles:
        if fold(name) in doc.fixed:
            roles[name] = "notr"
    choice = {name: opt.columns.get(column_key(doc, name)) for name in roles if name != labels.STRUCT}
    for name, role in roles.items():
        if choice.get(name) and isinstance(role, tuple):
            roles[name] = "serbest"      # açık onaylanan sütunda bile içerik taranır

    # Kişisel sütun dışındaki farklı değerler bir kez incelenir
    # (kapalı çıkacak sütunun uzun metnini modelden geçirmek yalnızca zaman kaybıdır)
    values = list(dict.fromkeys(
        v for name, vs in columns.items() if not isinstance(roles[name], tuple) for v in vs
        if len(v.strip()) > 1 and (len(v) <= 80 or choice.get(name) or roles[name] not in (None, "serbest"))))
    found: dict[str, list[Span]] = {}
    unsure: dict[str, list[Span]] = {}
    ready, batch, size = ner.get() is not None, [], 0

    def flush():
        nonlocal batch, size, ready
        if not batch:
            return
        got = det.detect(Doc("\n\n".join(batch)), replace(opt, skip_kinds=set()))
        ready = ready and got.ner_ready
        for source, target in ((got.spans, found), (got.suspects, unsure)):
            spans, i = sorted(source, key=lambda s: s.start), 0
            at = 0
            for v in batch:
                while i < len(spans) and spans[i].end <= at:
                    i += 1
                j = i
                while j < len(spans) and spans[j].start < at + len(v):
                    s = spans[j]
                    target.setdefault(v, []).append(Span(max(0, s.start - at), min(len(v), s.end - at), s.kind, s.conf, s.why, s.role))
                    j += 1
                at += len(v) + 2
        batch, size = [], 0

    for v in values:
        batch.append(v)
        size += len(v) + 2
        if size > _CHUNK:
            flush()
    flush()

    for name, role in roles.items():
        if role in (None, "id", "serbest") and choice.get(name) is None and (kind := _guess(columns[name], found, role == "id")):
            roles[name] = (kind, "")

    # Başka tabloyu gösteren sütun, gösterdiği sütunla aynı kararı alır; yoksa bağ kopar
    real = {fold(n): n for n in roles}
    parent: dict[str, str] = {}
    for name in roles:
        end, seen = fold(name), set()
        while end in doc.links and end not in seen:
            seen.add(end)
            end = doc.links[end]
        if seen and end != fold(name):
            parent[name] = real.get(end, end)
            roles[name] = roles[real[end]] if end in real else "notr" if end in doc.fixed else role_of(end)
            choice[name] = opt.columns.get(end)

    waiting = [n for n, role in roles.items() if role in (None, "serbest") and choice[n] is None and any(map(_telling, columns[n]))]
    shut = {*waiting, *(n for n, c in choice.items() if c is False and not isinstance(roles[n], tuple))}
    for child, top in parent.items():
        if top in roles:
            (shut.add if top in shut else shut.discard)(child)
            waiting = [n for n in waiting if n != child] + [child] * (top in waiting)

    # Kişisel sütunda geçen değer başka sütunda da aranır
    known: dict[str, str] = {}
    for name, role in roles.items():
        if isinstance(role, tuple):
            for v in columns[name]:
                low, kind = " ".join(fold(v).split()), _whole(v, role[0])
                if kind in ("PERSON", "TCKN", "EMAIL", "PHONE", "IBAN", "CARD", "ID", "ADDRESS") and len(low) >= 6 and (" " in low if kind == "PERSON" else not low.isdigit() or len(low) >= 9):
                    known.setdefault(low, kind)
    longest = min(12, max((k.count(" ") + 1 for k in known), default=0))

    def lookup(v: str) -> list[Span]:
        words, out, i = list(re.finditer(r"[^\s,;:()\"'\[\]{}<>=]+", v)), [], 0
        while i < len(words):
            for n in range(min(longest, len(words) - i), 0, -1):
                a, b = words[i].start(), words[i + n - 1].end()
                while b > a and v[b - 1] in ".!?":
                    b -= 1
                if kind := known.get(" ".join(fold(v[a:b]).split())):
                    out.append(Span(a, b, kind, 0.9, "tabloda tekrar"))
                    i += n - 1
                    break
            i += 1
        return out

    plans: dict[tuple[str, str], tuple[list[Span], list[Span]]] = {}

    def plan(name: str, v: str) -> tuple[list[Span], list[Span]]:
        role = roles[name]
        low = " ".join(fold(v).split())
        if low in keep:
            return [], []
        if name in shut:
            kind, lead = _shut(v, found.get(v, [])), len(v) - len(v.lstrip())
            return [Span(lead, len(v.rstrip()), kind, 1.0, "kapalı sütun")] if kind else [], []
        if isinstance(role, tuple):
            kind = _whole(v, role[0])
            if not kind:
                return [], []
            lead = len(v) - len(v.lstrip())
            return [Span(lead, len(v.rstrip()), kind, 0.95, "sütun başlığından")], []
        spans, doubt = [replace(s) for s in found.get(v, ())], list(unsure.get(v, ()))
        if role == "id" or role == "notr" and v.strip().isdigit():      # anahtar sayılar telefona benzese de değişmez, yoksa tablolar kopar
            spans = [s for s in spans if s.kind in ("EMAIL", "CUSTOM") or s.kind == "TCKN" and rules.valid_tckn(v.strip())]
            doubt = []
        elif role in ("klinik", "notr"):      # şehir, durum, tarih: ad tanıma modelinin tahmini sayılmaz
            spans, doubt = [s for s in spans if s.why != "yapay zekâ"], []
        elif role == labels.STRUCT:      # DEFAULT, ENUM ve yorumlar: yalnızca biçimi belli olan değişir
            doubt = [s for s in doubt + spans if s.kind in ("PERSON", "ORG", "ADDRESS") and "_" not in v[s.start:s.end]]
            spans = [s for s in spans if s.kind not in ("PERSON", "ORG", "ADDRESS")]
        if role != "id" and role != labels.STRUCT and known:
            spans = det._union(v, spans + lookup(v))
        return spans, [s for s in doubt if not any(s.start < x.end and x.start < s.end for x in spans)]

    out, suspects, numbers, count = [], [], {}, Counter()
    for a, b, name in doc.cells:
        v = text[a:b]
        if (got := plans.get((name, v))) is None:
            got = plans[name, v] = plan(name, v)
            got[0][:] = [s for s in got[0] if s.kind not in opt.skip_kinds or name in shut]
        for s in got[0]:
            title = "Kişi" if s.kind == "PERSON" else det.KINDS.get(s.kind, s.kind)
            at = title, " ".join(fold(v[s.start:s.end]).split())
            if at not in numbers:
                count[title] += 1
                numbers[at] = count[title]
            out.append(Span(a + s.start, a + s.end, s.kind, s.conf, s.why, s.role, f"{title} {numbers[at]}"))
        suspects += [Span(a + s.start, a + s.end, s.kind, s.conf, s.why, s.role) for s in got[1]]
    listed = [
        {"name": n, "key": column_key(doc, parent.get(n, n)), "waiting": n in waiting, "open": n not in shut and not isinstance(roles[n], tuple), "chosen": choice[n] is not None,
         "examples": [" ".join(v.split())[:40] for v in list(columns[n])[:3]]}
        for n in columns if n != labels.STRUCT and (doc.sign or "." in n)]
    return det.Found(out, suspects, ready, waiting, columns=sorted(listed, key=lambda c: not c["waiting"]))
