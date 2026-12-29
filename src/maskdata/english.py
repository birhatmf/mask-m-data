"""İngilizce metin: satırın dilini ayırır, İngilizce modeli ve kuralları yalnızca Türkçe olmayan satırlarda çalıştırır."""
from __future__ import annotations

import re

from . import ner
from .model import Span, fold

_TR = frozenset("ve bir bu ile icin olarak olan da de ne gibi daha cok en ise veya ya hasta hastanin tarafindan sonra once yok var degil edildi yapildi".split())
_EN = frozenset("the of and to in is was for with on that by this are be at from or an as not has have been were patient which it his her a we you i will can".split())
THRESHOLD, DOUBT = 0.35, 0.08

_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
DATE = rf"(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}|\d{{1,2}}(?:st|nd|rd|th)?[ ]+{_MONTH},?[ ]+\d{{4}}|{_MONTH}[ ]+\d{{1,2}}(?:st|nd|rd|th)?,?[ ]+\d{{4}})"
_NAME = r"[^\W\d_][^\W\d_'’.-]*(?:['’.-][^\W\d_]+)*\.?"
_REGION = r"(?:A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY]|[A-Z][a-z]+(?:[ ][A-Z][a-z]+)?)"
_POST = r"(?:[A-Z]{1,2}\d[A-Z\d]?[ ]?\d[A-Z]{2}|[A-Z]\d[A-Z][ ]?\d[A-Z]\d)"
_TOWN = r"[A-Z][a-z.]+(?:[ ][A-Z][a-z.]+){0,2}"
# Sokaktan sonra gelen ", Austin, TX 78701" ya da ", Leeds LS1 4AP"
_TAIL = re.compile(rf"[ ]?,?[ \n]?(?:{_TOWN},?[ ])?(?:{_REGION}[ ]\d{{5}}(?:-\d{{4}})?|(?:[A-Z]{{2}}[ ])?{_POST})(?!\w)")
_RULES = [(kind, role, why, re.compile(rx)) for kind, role, why, rx in (
    ("ID", "", "SSN biçimi", r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])"),
    ("PHONE", "", "telefon biçimi", r"(?<![\w+])\+\d{1,3}(?:[ .-]?\(?\d{1,4}\)?){2,5}(?!\w)|(?<![\w.-])(?:\(\d{3}\)[ ]?|\d{3}[.-])\d{3}[.-]\d{4}(?![\w-])|(?<![\w.-])0\d{2,4}[ ]\d{3,4}[ ]?\d{3,4}(?!\w)"),
    ("ADDRESS", "", "adres biçimi", r"(?<![\w.,/-])\d{1,5}[A-Z]?[ ](?:[A-Z][\w'’.]*[ ]|\d{1,3}(?:st|nd|rd|th)[ ]){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|Court|Ct|Place|Pl|Terrace|Close|Way|Square|Sq|Highway|Hwy|Crescent|Gardens|Parkway|Pkwy)(?!\w)\.?(?:,?[ ](?:Apt|Apartment|Suite|Ste|Unit|Flat|#)\.?[ ]?\w+)?"),
    ("ORG", "", "şirket unvanı", r"(?<!\w)(?:[A-Z][\w&'’.-]*,?[ ]){1,5}(?:LLC|LLP|PLC|Inc|Ltd|Limited|Corp|Corporation|GmbH)(?!\w)\.?"),
    ("ORG", "", "kurum adı", r"(?<!\w)(?:[A-Z][\w'’.-]+[ ]){1,5}(?:Hospital|Medical Cent(?:er|re)|Clinic|Health Cent(?:er|re))(?!\w)"),
)]
_LABELS = [(kind, role, re.compile(rf"(?<!\w)(?:{label})[ ]*[:#]{{1,2}}[ \t]*(?P<v>{value})", re.I)) for kind, role, label, value in (
    ("BIRTH", "", r"date[ ]of[ ]birth|birth[ ]?date|d\.?o\.?b\.?|born", DATE),
    ("ID", "", r"(?:mrn|ssn|(?:nhs|passport|account|acct|policy|member|patient|medical[ ]record|social[ ]security|licen[sc]e|driver'?s[ ]licen[sc]e|national[ ](?:id|insurance)|tax|claim|chart|visit|employee|customer|encounter)(?:[ ](?:no|number|id|record))*)\.?", r"(?=[\w/ -]*\d)[A-Z0-9][A-Z0-9/-]*(?:[ ]\d{2,}[A-Z0-9-]*){0,4}"),
    ("ADDRESS", "", r"(?:home|mailing|billing|shipping|street|postal|delivery)?[ ]?address", r"[^\n\t]*\d[^\n\t]*"),
)]
_NAMED = [(role, re.compile(rf"(?<!\w)(?:{label})[ ]*:[ \t]*(?P<v>{_NAME}(?:[ ]{_NAME}){{0,3}})(?=[ ]*(?:$|[\n\t,;(<|]|[ ][ ]))", re.M)) for role, label in (
    ("Hasta", r"[Pp]atient(?:[ ][Nn]ame)?|PATIENT(?:[ ]NAME)?"),
    ("Doktor", r"(?:[Aa]ttending|[Rr]eferring|[Tt]reating)?[ ]?(?:[Pp]hysician|[Ss]urgeon|[Dd]octor|[Cc]onsultant)|[Aa]ttending|PHYSICIAN|SURGEON|ATTENDING"),
    ("", r"(?:[Ff]ull[ ]|[Ff]irst[ ]|[Ll]ast[ ]|[Cc]ustomer[ ]|[Ee]mployee[ ]|[Cc]ontact[ ])?[Nn]ame|NAME|[Ww]itness|[Tt]enant|[Ll]andlord|[Pp]olicyholder|[Ii]nsured|[Bb]eneficiary|[Ee]mergency [Cc]ontact|[Nn]ext of [Kk]in"),
)]
_BORN = re.compile(rf"(?<!\w)born[ ]+(?:on[ ]+)?(?P<v>{DATE})", re.I)
_TITLE = re.compile(r"(?<!\w)(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof)\.?[ ](?P<v>[A-Z][\w'’-]+(?:[ ][A-Z][\w'’-]+){0,2})")
LABELS = {
    "Kişi": "Person", "Hasta": "Patient", "Doktor": "Doctor", "Hasta Yakını": "Relative", "Sağlık Çalışanı": "Staff", "T.C. Kimlik No": "Turkish ID", "Doğum Tarihi": "Date of Birth",
    "Doğum Yeri": "Place of Birth", "Telefon": "Phone", "E-posta": "Email", "Adres": "Address", "Kayıt No": "ID", "Kart No": "Card", "Plaka": "Plate", "Kurum": "Organization",
    "Özel": "Custom", "Barkod": "Barcode", "Tarih": "Date", "Parola / Anahtar": "Secret", "IP Adresi": "IP Address",
}
TURKISH = {v: k for k, v in LABELS.items()}


def language(text: str) -> str:
    """'tr', 'en' ya da '' (belirsiz)"""
    words = re.findall(r"[^\W\d_]+", text)
    low = [fold(w) for w in words]
    tr = sum(w in _TR for w in low) + sum(bool(re.search("[çğışöüÇĞİŞÖÜ]", w)) for w in words) / 2
    en = sum(w in _EN for w in low)
    return "tr" if tr >= 2 and tr > 3 * en else "en" if en >= 2 and en > 3 * tr else ""


def areas(text: str, table: bool = False) -> tuple[str, bytearray]:
    """Belgenin dili ve her karakter için: 0 Türkçe, 1 belirsiz (iki model de bakar), 2 İngilizce."""
    whole, mark, pos = language(text), bytearray(len(text)), 0
    for line in text.split("\n"):
        lang = language(line)
        if not lang and (whole == "en" or whole == "tr" and (table or len(line) < 40)):
            lang = whole                 # Türkçe belgedeki kısa satır ve tablo hücresi Türkçedir
        mark[pos:pos + len(line) + 1] = bytes([{"tr": 0, "": 1, "en": 2}[lang]]) * len(text[pos:pos + len(line) + 1])
        pos += len(line) + 1
    return whole, mark


def _blocks(mark: bytearray):
    for m in re.finditer(rb"[\1\2]+", bytes(mark)):
        yield m.span()


def find(text: str, mark: bytearray) -> list[Span]:
    """Biçimi ya da etiketi belli olan veriler."""
    out: list[Span] = []
    for a, b in _blocks(mark):
        part = text[a:b]
        for kind, role, why, rx in _RULES:
            out += [Span(a + m.start(), a + m.end(), kind, 0.9, why, role) for m in rx.finditer(part)]
        for kind, role, rx in _LABELS:
            out += [Span(a + m.start("v"), a + m.end("v"), kind, 0.95, "etiketten", role) for m in rx.finditer(part)]
        for role, rx in _NAMED:
            out += [Span(a + m.start("v"), a + m.end("v"), "PERSON", 0.95, "etiketten", role) for m in rx.finditer(part) if m["v"][0].isupper()]
        out += [Span(a + m.start("v"), a + m.end("v"), "BIRTH", 0.95, "doğum tarihi ifadesi") for m in _BORN.finditer(part)]
        out += [Span(a + m.start("v"), a + m.end("v"), "PERSON", 0.9, "unvandan sonra") for m in _TITLE.finditer(part)]
    return out


def runs(text: str, score: dict, mark: bytearray, low: float, high: float) -> list[Span]:
    """Modelin bulduğu sözcükleri türüne göre birleştirir."""
    out: list[Span] = []
    for x, y in _blocks(mark):
        for m in re.finditer(r"[^\s,;|<>]+", text[x:y]):
            a, b = x + m.start(), x + m.end()
            while a < b and not text[a].isalnum() and text[a] not in "(+#":
                a += 1
            while b > a and not text[b - 1].isalnum():
                b -= 1
            if a >= b:
                continue
            kind, p = max(((k, float(v[a:b].max())) for k, v in score.items()), key=lambda q: q[1])
            if not low <= p < high:
                continue
            gap = text[out[-1].end:a] if out else "x"
            if out and out[-1].kind == kind and len(gap) <= 2 and "\t" not in gap and not gap.strip(" ,.\n" if kind == "ADDRESS" else " .") and (kind == "ADDRESS" or "\n" not in gap):
                out[-1].end, out[-1].conf = b, max(out[-1].conf, p)
            else:
                out.append(Span(a, b, kind, round(p, 2), "yapay zekâ"))
    return out


def extend(text: str, spans: list[Span], mark: bytearray) -> None:
    """Adresin açıkta kalan şehir ve posta kodunu ekler."""
    for s in spans:
        if s.kind == "ADDRESS" and mark[s.start] and (m := _TAIL.match(text, s.end)):
            s.end = m.end()


def scores(text: str, mark: bytearray):
    """Model puanları; Türkçe olmayan satır yoksa ya da model kurulu değilse None."""
    blocks = [(a, b) for a, b in _blocks(mark) if sum(c.isalnum() for c in text[a:b]) >= 3]
    engine = ner.english() if blocks else None
    return engine.score(text, blocks) if engine else None
