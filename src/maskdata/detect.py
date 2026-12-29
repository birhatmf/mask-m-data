"""Üç dedektörü çalıştırır, bulguların birleşimini alır, kişileri numaralar."""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field

import numpy as np

from . import clinical, english, labels, layout, ner, rules
from .model import Doc, Span, fold

KINDS = {
    "PERSON": "Kişi", "TCKN": "T.C. Kimlik No", "BIRTH": "Doğum Tarihi", "BIRTHPLACE": "Doğum Yeri", "PHONE": "Telefon",
    "EMAIL": "E-posta", "ADDRESS": "Adres", "ID": "Kayıt No", "IBAN": "IBAN", "CARD": "Kart No", "PLATE": "Plaka",
    "ORG": "Kurum", "CUSTOM": "Özel", "BARCODE": "Barkod", "DATE": "Tarih",
    "SECRET": "Parola / Anahtar", "IP": "IP Adresi",
}
_RANK = ["CUSTOM", "TCKN", "IBAN", "CARD", "EMAIL", "PHONE", "BIRTH", "ADDRESS", "ID", "PLATE", "ORG", "BIRTHPLACE", "PERSON", "DATE"]
_WORD = re.compile(r"[^\W\d_][\w'’.-]*")
_KIN = re.compile(r"(?:esi|kizi|oglu|annesi|babasi|kardesi|ablasi|abisi|agabeyi|yakini|refakatci\w*|velisi|vasisi|komsusu|torunu|yegeni|gelini|damadi|(?:wife|husband|daughter|mother|father|sister|brother|spouse|partner|(?:his|her|'s) son),?)\s*$")
_DOC = re.compile(r"(?:dr|prof|doktor\w*|hekim\w*|uzm|cerrah\w*|anestezi|operasyonu|konsultan\w*|doctor|physician|surgeon|consultant)\.?\s*$")
_STAFF = re.compile(r"(?:hemsire\w*|teknisyen\w*|ebe|sekreter\w*|nurse)\s*$")
_PATIENT = re.compile(r"(?:hasta(?:miz|nin)?|sayin|sn\.?|patient)\s*:?\s*$")
_TITLES = re.compile(r"^(?:(?:op|uzm|doc|yrd|prof|dr|dt|ecz|sn|sayin|hemsire|hasta|doktor|mr|mrs|ms|miss|mx)\.?\s+|(?:op|uzm|doc|yrd|prof|dr)\.)+")
_DATE = re.compile(r"(?<!\d)(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2})(?!\d)")
THRESHOLD = 0.35


@dataclass
class Options:
    keep: list[str] = field(default_factory=list)          # asla kapatma
    always: list[str] = field(default_factory=list)        # her zaman kapat
    skip_kinds: set[str] = field(default_factory=set)
    all_dates: bool = False
    columns: dict[str, bool] = field(default_factory=dict)  # firmanın sütun kararı: açık mı (tables.column_key)


@dataclass
class Found:
    spans: list[Span]
    suspects: list[Span]
    ner_ready: bool
    open_columns: list[str] = field(default_factory=list)      # tanınmayan sütunlar (veritabanında onay bekler ve kapalı çıkar)
    language: str = ""
    columns: list[dict] = field(default_factory=list)         # veritabanı sütunları: ad, durum, örnekler


def _runs(text: str, score: np.ndarray, bad: bytearray, low: float, high: float, soft: set[int]) -> list[tuple[int, int, float]]:
    """Olasılığı [low, high) olan kelimeleri art arda gelenleri birleştirerek döndürür."""
    out: list[list] = []
    for m in _WORD.finditer(text):
        a, b = m.span()
        while b > a and text[b - 1] in ".-'’":
            b -= 1
        p = float(score[a:b].max()) if b > a else 0.0
        if not low <= p < high or not any(c.isalpha() for c in text[a:b]) or sum(bad[a:b]) * 2 > b - a:
            continue
        gap = text[out[-1][1]:a] if out else "x"
        if out and not gap.strip(" .\n") and len(gap) <= 2 and ("\n" not in gap or text.index("\n", out[-1][1]) in soft):
            out[-1][1], out[-1][2] = b, max(out[-1][2], p)
        else:
            out.append([a, b, p])
    return [tuple(x) for x in out]


def _complete(text: str, run: tuple[int, int, float], bad: bytearray) -> tuple[int, int, float]:
    """Model ad soyadın yalnızca yarısını bulduysa bitişik büyük harfli kelimeyi de alır."""
    a, b, p = run
    caps = text[a:b].isupper()

    def fits(s, e):
        one = " " not in text[a:b].strip()
        return text[s].isupper() and text[s:e].isupper() == caps and not sum(bad[s:e]) and not (clinical.is_common(text[s:e]) if one else clinical.ordinary(text[s:e]))

    while len(text[a:b].split()) < 3:
        if (m := re.match(r"[ ]([^\W\d_]{2,})(?!\w)", text[b:b + 40])) and fits(b + 1, b + m.end()):
            b += m.end()
        elif (m := re.search(r"(?<!\w)([^\W\d_]{2,})[ ]$", text[max(0, a - 40):a])) and fits(a - 1 - len(m.group(1)), a - 1):
            a -= 1 + len(m.group(1))
        else:
            break
    return a, b, p


_PLACE = re.compile(
    r"(?<![a-z.\d])\d|(?<!\w)(?:mah|cad|sok|sk|bulv|blv|apt|blok|daire|site|koy|ilce)\w*|(?<!\w)(?:adana|adiyaman|afyon\w*|amasya|ankara|antalya|artvin|aydin|balikesir|bilecik|bingol|bitlis|bolu|burdur|bursa|"
    r"canakkale|cankiri|corum|denizli|diyarbakir|edirne|elazig|erzincan|erzurum|eskisehir|gaziantep|giresun|gumushane|hakkari|hatay|isparta|mersin|istanbul|izmir|kars|kastamonu|kayseri|"
    r"kirklareli|kirsehir|kocaeli|konya|kutahya|malatya|manisa|kahramanmaras|mardin|mugla|nevsehir|nigde|rize|sakarya|samsun|siirt|sinop|sivas|tekirdag|tokat|trabzon|tunceli|"
    r"sanliurfa|urfa|usak|yozgat|zonguldak|aksaray|bayburt|karaman|kirikkale|batman|sirnak|bartin|ardahan|igdir|yalova|karabuk|kilis|osmaniye|duzce)(?!\w)"
)


def _loose(text: str) -> frozenset[str]:
    """Belgede küçük harfle de geçen sözcükler: "Sürücü" ile "sürücü" aynı belgedeyse ad değildir."""
    return frozenset(fold(w) for w in re.findall(r"(?<![\w@.])[a-zçğıöşü]{3,}(?![\w@])", text))


def _in_prose(text: str, a: int, b: int) -> bool:
    """Tamamı büyük harfli bir klinik cümlenin içinde mi? (Tek başına duran ad satırı değil.)"""
    s = max(text.rfind("\n", 0, a), text.rfind("\t", 0, a)) + 1
    ends = [i for i in (text.find("\n", b), text.find("\t", b)) if i >= 0]
    rest = re.findall(r"[^\W\d_]{3,}", text[s:min(ends, default=len(text))])
    return sum(w.isupper() and clinical.ordinary(w) for w in rest) >= 2


def _named(text: str, a: int, b: int, loose: frozenset[str] = frozenset(), strict: bool = False) -> bool:
    """Yapay zekânın bulduğu parça bir ad olabilir mi? "Ozan Kahraman" gibi baş harfi büyük ikili hep addır."""
    parts = re.findall(r"[^\W\d_]{2,}", text[a:b])
    known = clinical.words("adlar.txt")
    if all(fold(w) in loose for w in parts):
        return False
    if text[a:b].isupper() and not any(fold(w) in known for w in parts) and _in_prose(text, a, b):
        return False
    if not strict and len(parts) > 1 and all(w[0].isupper() and not w.isupper() for w in parts) and not all(clinical.is_common(w) for w in parts):
        return True
    return any(not clinical.ordinary(w) for w in re.findall(r"[^\W\d_]{2,}", text[a:b]))


def _trim_clinical(text: str, span: Span, bad: bytearray) -> Span | None:
    """Unvandan sonraki ada karışan ilaç adını ("Hemşire Ali Kaya Parol 500 mg") dışarıda bırakır."""
    for m in re.finditer(r"\S+", text[span.start:span.end]):
        a, b = span.start + m.start(), span.start + m.end()
        if sum(bad[a:b]) * 2 > b - a:
            if a > span.start and " " not in text[span.start:a].strip() and fold(m.group()).strip(".,") in clinical.words("adlar.txt"):
                continue                     # "Dr. Ali Varol Enfeksiyon Hastalıkları": Varol soyadıdır
            span.end = span.start + len(text[span.start:a].rstrip())
            break
    return span if span.end > span.start else None


def _terms(text: str, words: list[str], kind: str, why: str) -> list[Span]:
    low, out = fold(text), []
    for w in {fold(w).strip() for w in words if len(w.strip()) >= 2}:
        rx = r"(?<!\w)" + r"\s+".join(map(re.escape, w.split())) + r"(?!\w)"
        out += [Span(m.start(), m.end(), kind, 1.0, why) for m in re.finditer(rx, low)]
    return out


def _union(text: str, spans: list[Span]) -> list[Span]:
    out: list[Span] = []
    for s in sorted(spans, key=lambda x: (x.start, -x.end)):
        if out and s.start < out[-1].end:
            top = out[-1]
            if {top.kind, s.kind} == {"PHONE", "ADDRESS"} and "\n" not in text[top.start:s.start]:
                top.kind = s.kind = "ADDRESS"
            best = min((top, s), key=lambda x: _RANK.index(x.kind) if x.kind in _RANK else 99)
            role = top.role or s.role
            out[-1] = Span(top.start, max(top.end, s.end), best.kind, max(top.conf, s.conf), best.why, role)
        else:
            out.append(Span(s.start, s.end, s.kind, s.conf, s.why, s.role))
    for s in out:
        if s.kind == "PERSON":
            m = _TITLES.match(fold(text[s.start:s.end]) + " ")
            if m and m.end() < s.end - s.start:
                s.start += m.end()
            cut = re.search(r"['’]", text[s.start:s.end])
            if cut and s.end - s.start - cut.start() <= 6 and not re.search(r"(?<!\w)\w['’]", text[s.start:s.end]):      # "O'Brien" ek değildir        # "Yılmaz'ın" ekini açıkta bırak
                s.end = s.start + cut.start()

    def real(s: Span) -> bool:
        words = re.findall(r"[^\W_]+", text[s.start:s.end])
        return bool(words) and not (s.kind == "PERSON" and all(clinical.is_common(w) for w in words))

    return [s for s in out if real(s)]


def _spread(text: str, spans: list[Span], bad: bytearray, loose: frozenset[str] = frozenset(), ocr: bool = False, mark: bytearray = b"", person=None) -> list[Span]:
    """Bulunan adları belgenin tamamına yayar (Türkçe ekler dahil)."""
    toks = {
        w for s in spans if s.kind == "PERSON" and s.conf >= 0.6 for m in re.finditer(r"[^\W\d_]{3,}", text[s.start:s.end])
        if (w := m.group())[0].isupper() and not clinical.is_common(w) and not (s.why == "yapay zekâ" and (fold(w) in loose or clinical.ordinary(w))) and not any(bad[s.start + m.start():s.start + m.end()])
    }
    full = {
        text[s.start:s.end] for s in spans
        if s.kind in {"ORG", "ID"} and s.end - s.start >= 5 or s.kind == "ADDRESS" and any(c.isdigit() for c in text[s.start:s.end])
        or s.kind == "PERSON" and len(text[s.start:s.end].split()) > 1
    }
    out = []
    if toks:
        forms = {w for t in toks for w in (t, t.replace("i", "İ").upper().replace("I", "I"), _title(t))}
        rx = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(forms, key=len, reverse=True))) + r")(?=(?:['’]?[a-zçğıöşü]{1,4})?(?!\w))")
        for m in rx.finditer(text):
            if not any(bad[m.start():m.end()]):
                end = re.compile(r"[a-zçğıöşü]{0,4}").match(text, m.end()).end()
                if mark and mark[m.start()] == 2:      # İngilizcede ek yok; "Will", "Price", "Mark" cümlede sözcük de olabilir
                    if end > m.end() or person is not None and float(person[m.start():m.end()].max()) < 0.02:
                        continue
                out.append(Span(m.start(), end, "PERSON", 0.8, "belgede geçen ad"))
    if ocr:              # el yazısı ve kaşede bir harfi yanlış okunan ad: "Örnek" -> "Omek"
        sure = {_same(w) for s in spans if s.kind == "PERSON" and s.why != "yapay zekâ" for w in re.findall(r"[^\W\d_]{4,}", text[s.start:s.end])}
        for m in re.finditer(r"[^\W\d_]{4,}", text):
            w = _same(m.group())
            if w in sure and not m.group().islower() or len(w) >= 6 and not clinical.ordinary(m.group()) and any(
                abs(len(w) - len(t)) <= 1 and difflib.SequenceMatcher(None, w, t).ratio() >= 0.83 for t in sure if len(t) >= 6
            ):
                if not any(bad[m.start():m.end()]):
                    out.append(Span(m.start(), m.end(), "PERSON", 0.7, "belgede geçen ada benziyor"))
    for value in full:
        kind = next(s.kind for s in spans if text[s.start:s.end] == value)
        out += _terms(text, [value], kind, "belgede tekrar")
    # yan yana ad ve soyadı tek kişi yap
    out.sort(key=lambda s: s.start)
    joined: list[Span] = []
    for s in out:
        if joined and s.kind == joined[-1].kind == "PERSON" and text[joined[-1].end:s.start] == " ":
            joined[-1].end = s.end
        else:
            joined.append(s)
    return joined


def _title(word: str) -> str:
    low = word.replace("I", "ı").replace("İ", "i").lower()
    return {"i": "İ", "ı": "I"}.get(low[0], low[0].upper()) + low[1:]


def _same(word: str) -> str:
    """OCR'ın karıştırdığı harfleri tekleştirir: SELİM, SELIM, SELlM aynı kişidir."""
    word = unicodedata.normalize("NFKD", fold(word))
    word = "".join(c for c in word if not unicodedata.combining(c)).strip(".,;:()-'’")
    return word.translate(str.maketrans("ı1l|§$0", "iiiisso"))


def _alike(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    """Boşluğu yutulmuş ya da son harfi okunamamış aynı ad"""
    x, y = "".join(a), "".join(b)
    return min(len(x), len(y)) >= 8 and (x == y or abs(len(x) - len(y)) == 1 and (x.startswith(y) or y.startswith(x)))


def number(text: str, spans: list[Span]) -> None:
    """Hasta 1, Doktor 1, Telefon 1... Aynı kişi belgede hep aynı etiketi alır."""
    low = fold(text)
    people: list[dict] = []
    values: dict[tuple[str, str], int] = {}
    count: dict[str, int] = {}
    persons = sorted((s for s in spans if s.kind == "PERSON"), key=lambda s: (-len(text[s.start:s.end].split()), s.start))
    owner: dict[int, dict] = {}
    for s in persons:
        name = tuple(t for t in (_same(w) for w in low[s.start:s.end].split()) if t)
        hit = [p for p in people if set(name) <= p["set"]] or [
            p for p in people if len(name) == len(p["name"]) and all(a.startswith(b) and len(a) - len(b) <= 4 for a, b in zip(name, p["name"]))
        ]
        hit = hit or [p for p in people if _alike(name, p["name"])]
        role = s.role
        if not role:
            before = low[max(0, low.rfind("\n", 0, s.start) + 1, s.start - 40):s.start]
            role = "Hasta Yakını" if _KIN.search(before) else "Doktor" if _DOC.search(before) else "Sağlık Çalışanı" if _STAFF.search(before) else "Hasta" if _PATIENT.search(before) else ""
            line_end = low.find("\n", s.end)
            near = min(s.end + 45, line_end if line_end >= 0 else len(low))
            if not role and any(o.kind in ("BIRTH", "TCKN") and s.start - 45 <= o.start < near and "\n" not in low[min(o.start, s.start):s.start] for o in spans):
                role = "Hasta"
        if len(hit) == 1:
            person = hit[0]
        else:
            person = {"name": name, "set": set(name), "roles": [], "first": s.start}
            people.append(person)
        person["first"] = min(person["first"], s.start)
        if role:
            person["roles"].append((s.start, role, bool(s.role)))
        owner[id(s)] = person
    for p in sorted(people, key=lambda p: p["first"]):
        strong = [r for r in p["roles"] if r[2]] or p["roles"]
        role = min(strong)[1] if strong else "Kişi"
        count[role] = count.get(role, 0) + 1
        p["label"] = f"{role} {count[role]}"
    for s in sorted(spans, key=lambda s: s.start):
        if s.kind == "PERSON":
            s.label = owner[id(s)]["label"]
        else:
            key = (s.kind, re.sub(r"[\s().-]+", "", low[s.start:s.end]))
            if key not in values:
                count[s.kind] = count.get(s.kind, 0) + 1
                values[key] = count[s.kind]
            s.label = f"{KINDS.get(s.kind, s.kind)} {values[key]}"


def _by_column(doc: Doc) -> list[Span]:
    """Kuralları yan yana sütunların her birinde ayrıca çalıştırır. Yalnızca ekler, ana okumadan bir şey eksiltmez."""
    out = []
    for text, parts in layout.columns(doc):
        numbers = {"ID", "TCKN", "IBAN"}
        for s in [s for s in rules.find(text) if s.kind in numbers | {"ADDRESS", "ORG"}] + [s for s in labels.find(Doc(text)) if s.kind in numbers]:
            for at, real, size in parts:             # satıra bölünen bulgu her satırda ayrı kapanır
                a, b = max(s.start, at), min(s.end, at + size)
                if a < b:
                    out.append(Span(real + a - at, real + b - at, s.kind, s.conf, s.why, s.role))
    return out


def detect(doc: Doc, opt: Options | None = None) -> Found:
    opt = opt or Options()
    if doc.database:
        from . import tables

        return tables.detect(doc, opt)
    text = doc.text
    engine = ner.get()
    bad = clinical.protected(text)
    for a, b in labels.clinical_cells(doc):
        bad[a:b] = b"\1" * (b - a)
    soft = {i for a, b in ner.segments(text) for i in range(a, b) if text[i] == "\n"}
    spans = [
        t for s in rules.find(text)
        if (t := _trim_clinical(text, s, bad) if s.why == "unvandan sonra" else s) and (s.why != "unvandan sonra" or _named(text, t.start, t.end) or s.role != "Doktor" or re.search(r"(?:dr|prof)\b\W*$", fold(text[max(0, s.start - 6):s.start])))
    ] + labels.find(doc) + _by_column(doc)
    named = [s for s in spans if s.why == "numara etiketinden"]      # "Abone No: 444..." telefon değildir
    spans = [s for s in spans if s.kind != "PHONE" or not any(n.start <= s.start and s.end <= n.end for n in named)]
    whole, mark = english.areas(text, bool(doc.cells))
    foreign = english.scores(text, mark)
    spans += english.find(text, mark)
    suspects: list[Span] = []
    doubt: list[Span] = []
    low, loose = fold(text), _loose(text)
    spans = [s for s in spans if s.why != "saat damgasından sonra" or _named(text, s.start, s.end, strict=True)]
    if engine and text.strip():
        score = engine.score(text, bool(doc.cells))
        person = np.where(score["HEALTH"] > score["PERSON"], 0, score["PERSON"])
        for a, b, p in (_complete(text, r, bad) for r in _runs(text, person, bad, THRESHOLD, 9, soft)):
            if b - a > 2:
                # Tamamı günlük sözcükse kapatılmaz ama gözden geçirme listesine düşer
                (spans if _named(text, a, b, loose) else doubt).append(Span(a, b, "PERSON", round(p, 2), "yapay zekâ"))
        spans += [Span(a, b, "ADDRESS", round(p, 2), "yapay zekâ") for a, b, p in _runs(text, score["ADDRESS"], bad, 0.6, 9, soft) if b - a > 8 and _PLACE.search(low[a:b])]
        suspects = doubt + [
            Span(a, b, "PERSON", round(p, 2), "emin değil") for a, b, p in _runs(text, person, bad, 0.08, THRESHOLD, soft)
            if b - a > 2 and text[a].isupper()
        ]
        if whole != "tr" or any(mark):          # Türkçe modelin İngilizce satırdaki kuşkusu, İngilizce model de kuşkuluysa sorulur
            suspects = [s for s in suspects if mark[s.start] != 2 or foreign is None or float(foreign["PERSON"][s.start:s.end].max()) >= 0.05]
    if foreign:
        for s in english.runs(text, foreign, mark, english.THRESHOLD, 9):
            if s.kind != "PERSON" and mark[s.start] != 2:      # dili belirsiz kısa satırda model Türkçeyi adres ya da numara sanabiliyor
                continue
            if s.kind == "PERSON" and (all(bad[s.start:s.end]) or mark[s.start] != 2 and (any(bad[s.start:s.end]) or not _named(text, s.start, s.end, loose))):
                continue
            spans.append(s)
        suspects += [s for s in english.runs(text, {"PERSON": foreign["PERSON"]}, mark, english.DOUBT, english.THRESHOLD)
                     if mark[s.start] == 2 and text[s.start].isupper() and s.end - s.start > 2 and not any(bad[s.start:s.end]) and not any(s.start < d.end and d.start < s.end for d in suspects)]
    english.extend(text, spans, mark)
    if opt.all_dates:
        spans += [Span(m.start(), m.end(), "DATE", 0.9, "tüm tarihler") for m in _DATE.finditer(text)]
    # Kurum adının parçası ("... Hst. Ankara" -> "ANKARA") kişi değil kurumdur, her yerde kapanır
    parts = {w for s in spans if s.kind == "ORG" for w in re.findall(r"[^\W\d_]{4,}", low[s.start:s.end]) if not clinical.is_common(w)}
    for s in spans + doubt:
        if s.why == "yapay zekâ" and set(re.findall(r"[^\W\d_]{2,}", low[s.start:s.end])) <= parts:
            s.kind = "ORG"
    spans += [s for s in doubt if s.kind == "ORG"]
    suspects = [s for s in suspects if s.kind != "ORG"]
    spans = _union(text, spans)
    spans = _union(text, spans + _spread(text, spans, bad, loose, any(b.ocr for b in doc.boxes), mark, foreign and foreign["PERSON"]))
    keep = _terms(text, opt.keep, "KEEP", "")
    spans = [s for s in spans if s.kind not in opt.skip_kinds and not any(k.start <= s.start and s.end <= k.end or s.start <= k.start and k.end <= s.end for k in keep)]
    spans = _union(text, spans + _terms(text, opt.always, "CUSTOM", "her zaman kapat listesinden"))
    suspects = [x for x in suspects if not any(x.start < s.end and s.start < x.end for s in spans)]
    number(text, spans)
    if whole == "en":
        for s in spans:
            name, _, n = s.label.rpartition(" ")
            s.label = f"{english.LABELS.get(name, name)} {n}"
    ready = engine is not None and (foreign is not None or 2 not in mark)      # İngilizce satır var ama modeli yoksa çıktı hazır sayılmaz
    return Found(spans, suspects, ready, [] if doc.boxes else _open_columns(doc, spans), whole)


def _open_columns(doc: Doc, spans: list[Span]) -> list[str]:
    """Başlığı tanınmayan ve içinde metin ya da uzun numara açık kalan sütunlar."""
    shut = bytearray(len(doc.text))
    for s in spans:
        shut[s.start:s.end] = b"\1" * (s.end - s.start)
    left = {}
    for a, b, name in doc.cells:
        if name not in left and labels.column_role(name) is None:
            rest = [c for i, c in enumerate(doc.text[a:b], a) if not shut[i]]
            if sum(c.isalpha() for c in rest) >= 3 or sum(c.isdigit() for c in rest) >= 7 and not _DATE.search(doc.text[a:b]):
                left[name] = None
    return list(left)


def replace(text: str, spans: list[Span], base: int = 0) -> str:
    out, pos = [], base
    for s in sorted(spans, key=lambda s: s.start):
        out += [text[pos - base:s.start - base], f"[{s.label}]"]
        pos = s.end
    return "".join(out) + text[pos - base:]
