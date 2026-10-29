"""Serbest metin adres tespiti.

Türkiye: tam kapsam — Mah./Sok./Cad./Bulv./No:/Ada/Parsel/P.K./OSB/AVM/...
Uluslararası: çapa-güdümlü "en iyi çaba" — ayırt edici posta kodu veya cadde
türü + numara birlikte bulunursa maskelenir.

Yüksek hassasiyet kuralı: bir adres sayılması için cadde/idari tür VEYA güçlü
posta kodu ile birlikte kapı no/ada/parsel gibi bir sayı bileşeni gerekir.
Laboratuvar değerleri, dozlar ve yalnızca tarih içeren diziler elenir.
"""

from __future__ import annotations

import re

from .core import Finding

# --------------------------------------------------------------- sözlükler

TR_STREET = (
    r"(?:Mah(?:alle(?:si)?|\.)|Sok(?:ak|ağı|\.)|Sk\.|Cad(?:de(?:si)?|\.)|"
    r"Bulv(?:ar(?:ı)?|\.)|Çıkmazı|Mevkii|Küme\s*Evleri|Site(?:si)?|OSB|"
    r"San\.?\s*Sit\.?|Yerleşkesi|Teknopark|AVM|Hanı|Çarşı|Pasaj|"
    r"Marina|İskele|Terminal(?:i)?|Serbest\s*Bölge|Kampüs|Karayolu|"
    r"Otoyol|Binası|Postrestant|Dolap|Tugay|Komutanlı[ğg](?:ı|i)?|"
    r"Kışla|Birlik)"
)
TR_NO = (
    r"(?:No\s*[.:]?\s*\d+[A-Za-z]?|P\.?\s*K\.?\s*\d+|Ada\s*[.:]?\s*\d+|"
    r"Parsel\s*[.:]?\s*\d+|Km\s*[.:]?\s*\d+|\d+\.?\s*Km|Kapı\s*[.:]?\s*\d+|"
    r"\d+\.?\s*Kat|\d+\.?\s*(?:Tugay|Komutanlık|Kışla|Birlik)|"
    r"Dolap\s*[A-Z]?-?\d+)"
)
_TR_LOCATION = re.compile(
    r"[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]+\s*/\s*[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]+"
)

NA_STREET = (
    r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Ln|Lane|"
    r"Ct|Court|Way|Pl|Place|Hwy|Highway|Pkwy|Parkway|Cir|Circle|Ter|"
    r"Terrace|Trail|Trl|Loop|Square|Sq|Close|Crescent|Gardens|Grove|Mews|"
    r"Row|Walk)"
)
DE_STREET = r"(?:stra(?:ß|ss)e|str\.|gasse|weg|allee|platz|ring|damm|ufer)"
FR_STREET = r"(?:rue|avenue|av\.|boulevard|bd|place|chemin|impasse|all[ée]e|quai|cours)"
ES_STREET = r"(?:calle|c/|avenida|avda\.?|paseo|plaza|camino|carretera)"
IT_STREET = r"(?:via|viale|v\.le|corso|piazza|piazzale|strada|vicolo)"
NORDIC_ST = r"(?:gata|gatan|v[äa]g|v[äa]gen|vej|gade|gate|plass|torg)"
PL_STREET = r"(?:ul\.|ulica|aleja|al\.|plac|osiedle)"
PO_BOX = r"(?:P\.?\s*O\.?\s*Box|RR\s+\d+\s+Box|Mile\s+(?:Marker\s+)?\d+|Unit\s+\d+\s+Box)"
NAMED_HOUSE = r"(?:Cottage|House|Lodge|Farm|Manor|Hall)"

_STREET_ANY = re.compile(
    rf"(?i)(?:{TR_STREET}|{NA_STREET}|{DE_STREET}|{FR_STREET}|{ES_STREET}|"
    rf"{IT_STREET}|{NORDIC_ST}|{PL_STREET}|{PO_BOX}|{NAMED_HOUSE})(?!\w)"
)
_TR_STREET_ANCHOR = re.compile(rf"(?i)(?<!\w){TR_STREET}(?!\w)")
_TR_NUMBER = re.compile(rf"(?i){TR_NO}")
_TR_POSTAL_CITY = re.compile(
    r"(?i)(?<!\d)\d{5}(?!\d)\s+[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]{2,}\s*/\s*[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]{2,}"
)

# Posta kodu + büyük harfle başlayan şehir: sokak türü son eki olmayan diller
# (NL/CZ/GR/BE) için yapısal sinyal. Yıl + küçük harfli kelimeyi yakalamaz.
_POSTAL_THEN_CITY = re.compile(
    r"(?<!\d)(?:\d{5}|\d{3}\s\d{2}|\d{4})(?![A-Za-z])[, ]+(?P<city>[A-ZÇĞİÖŞÜΑ-Ω][\w'.-]{2,})"
)
_CITY_STOP = {
    "tl", "try", "usd", "eur", "gbp", "kg", "mg", "ml", "gr", "adet", "kutu",
    "birim", "toplam", "tutar", "fiyat", "kod", "no", "gun", "gün", "saat",
}

# (ad, regex, güç) — güç: "strong" / "weak"
_POSTAL_ANCHORS: list[tuple[str, re.Pattern[str], str]] = [
    ("UK", re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}(?![A-Za-z])"), "strong"),
    ("IE", re.compile(r"(?<![A-Za-z0-9])[A-Z]\d{2}\s?[A-Z0-9]{4}(?![A-Za-z0-9])"), "strong"),
    ("CA", re.compile(r"(?<![A-Za-z0-9])[A-Z]\d[A-Z]\s?\d[A-Z]\d(?![A-Za-z0-9])"), "strong"),
    ("NL", re.compile(r"(?<!\d)\d{4}\s?[A-Z]{2}(?![A-Za-z])"), "strong"),
    ("PL", re.compile(r"(?<!\d)\d{2}-\d{3}(?!\d)"), "strong"),
    ("US4", re.compile(r"(?<!\d)\d{5}-\d{4}(?!\d)"), "strong"),
    ("AU_NZ", re.compile(r"(?i)\b(?:NSW|VIC|QLD|WA|SA|TAS|ACT|NT)\s+\d{4}\b|\bRD\s*\d+\b"), "strong"),
    ("FIVE", re.compile(r"(?<!\d)\d{3}\s?\d{2}(?!\d)"), "weak"),
    ("FOUR", re.compile(r"(?<!\d)\d{4}(?!\d)"), "weak"),
]

# --------------------------------------------------------------- guard'lar

_LAB = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mg|ml|mcg|µg|g/l|u/l|mmol|meq|iu|%)\b", re.I)
_DATE_ONLY = re.compile(r"^\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s*$")


def _bad_span(span: str) -> bool:
    if _LAB.search(span):
        return True
    if _DATE_ONLY.match(span):
        return True
    if span.count("\n") > 2 or len(span) > 220:
        return True
    if "[ADDRESS]" in span or "[PERSON]" in span or "[PROVIDER]" in span:
        return True
    return False


def _expand(text: str, start: int, end: int, back: int = 140, fwd_lines: int = 0, fwd_chars: int = 120) -> tuple[int, int]:
    """Çapanın çevresini satır/hücre sınırlarına doğru genişletir (uluslararası)."""
    s = max(0, start - back)
    tab = text.rfind("\t", s, start)
    if tab != -1:
        s = tab + 1
    pos = end
    newlines = 0
    limit = min(len(text), end + fwd_chars)
    while pos < limit:
        char = text[pos]
        if char == "\t":
            break
        if char == "\n":
            newlines += 1
            if newlines > fwd_lines:
                break
        pos += 1
    return s, pos


_COLON_LABEL = re.compile(r"^\s*[A-ZÇĞİÖŞÜ][\wçğıöşü ]{1,25}\s*:\s*(.*)$")


def _address_line(line: str) -> bool:
    """Bir satırın adresin devamı olup olmadığı (lab/tanı satırlarını dışlar)."""
    if _LAB.search(line):
        return False
    label = _COLON_LABEL.match(line)
    if label and not re.match(r"\s*\d", label.group(1)) and not _TR_STREET_ANCHOR.search(line):
        return False
    return bool(
        _TR_STREET_ANCHOR.search(line)
        or _TR_NUMBER.search(line)
        or re.search(r"(?<!\d)\d{5}(?!\d)", line)
        or _TR_LOCATION.search(line)
    )


def _expand_tr(text: str, start: int, end: int) -> tuple[int, int]:
    """TR adresi: satır başından başlar, yalnızca adres-benzeri satırları ekler."""
    line_start = text.rfind("\n", 0, start) + 1
    tab = text.rfind("\t", line_start, start)
    s = (tab + 1) if tab != -1 else line_start
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    pos = line_end
    included = 0
    while included < 2 and pos < len(text):
        nxt = text.find("\n", pos + 1)
        if nxt == -1:
            nxt = len(text)
        if not _address_line(text[pos + 1 : nxt]):
            break
        pos = nxt
        included += 1
    return s, pos


def _tr_span(text: str, start: int, end: int) -> Finding | None:
    s, e = _expand_tr(text, start, end)
    span = text[s:e]
    if _bad_span(span):
        return None
    has_number = bool(_TR_NUMBER.search(span) or _TR_POSTAL_CITY.search(span))
    if not has_number and not (
        re.search(r"(?i)(?<!\w)(?:Postrestant|Marina|İskele|Terminal(?:i)?|Binası|Tugay|Komutanlı|Kışla|Birlik|Dolap)(?!\w)", span)
        and _TR_LOCATION.search(span)
    ):
        return None
    return Finding(s, e, "ADDRESS", span)


def _intl_span(text: str, start: int, end: int, strength: str) -> Finding | None:
    s, e = _expand(text, start, end, back=140, fwd_lines=1, fwd_chars=120)
    span = text[s:e]
    if _bad_span(span):
        return None
    if strength == "weak":
        # 5/4 haneli posta kodu tek başına zayıf: cadde türü ya da "posta + Şehir" gerekir.
        city = _POSTAL_THEN_CITY.search(span)
        postal_city = bool(city) and city.group("city").casefold() not in _CITY_STOP
        if not (_STREET_ANY.search(span) or postal_city):
            return None
    return Finding(s, e, "ADDRESS", span)


def _merge(text: str, findings: list[Finding]) -> list[Finding]:
    if not findings:
        return []
    findings.sort(key=lambda item: (item.start, item.end))
    merged: list[tuple[int, int]] = []
    for item in findings:
        if merged and item.start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], item.end))
        else:
            merged.append((item.start, item.end))
    return [Finding(start, end, "ADDRESS", text[start:end]) for start, end in merged]


def find_addresses(text: str) -> list[Finding]:
    """Metindeki net adresleri `ADDRESS` bulgusu olarak döndürür."""
    findings: list[Finding] = []

    for match in _TR_STREET_ANCHOR.finditer(text):
        found = _tr_span(text, match.start(), match.end())
        if found:
            findings.append(found)
    for match in _TR_POSTAL_CITY.finditer(text):
        found = _tr_span(text, match.start(), match.end())
        if found:
            findings.append(found)
    for _name, pattern, strength in _POSTAL_ANCHORS:
        for match in pattern.finditer(text):
            found = _intl_span(text, match.start(), match.end(), strength)
            if found:
                findings.append(found)

    return _merge(text, findings)
