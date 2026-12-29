"""Kesin kurallar: biçimi ya da kontrol basamağı belli olan veriler."""
from __future__ import annotations

import re

from .model import Span, fold

_LOOKALIKE = str.maketrans("OoDIl|İıSBZ", "00011111582")
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(
    r"(?<![\w.])(?:(?:\+?90[ ().-]*)?0?[ (]*[2-5]\d{2}[ ).-]*\d{3}[ .-]*\d{2}[ .-]*\d{2}|444[ .-]?\d[ .-]?\d{3}|444[ .-]?\d{2}[ .-]?\d{2})(?!\w)"
)
TCKN = re.compile(r"(?<!\w)[1-9OIl|İıSBZ][\dOoDIl|İıSBZ]{10}(?!\w)")
IBAN = re.compile(r"(?<!\w)TR\s*\d{2}(?:[\s-]?\d{4}){5}[\s-]?\d{2}(?!\w)", re.I)
CARD = re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{3,4}(?!\d)")
MRZ = re.compile(r"(?<!\w)(?=[A-Z0-9<]{18,46}(?!\w))[A-Z0-9<]*<<[A-Z0-9<]*")
SERIAL = re.compile(r"(?<!\w)[A-Z]\d{2}[A-Z]\d{5}(?!\w)")
PLATE = re.compile(r"(?<!\w)(?:0[1-9]|[1-7]\d|8[01])[ ]+([A-Z]{1,3})[ ]+\d{2,4}(?!\w)")
_NOT_PLATE = set("MG ML MM CM KG GR IU DL UL PG NG MCG MEQ AST ALT ALP GGT LDH CRP TSH WBC RBC HGB HCT PLT MCV MCH INR BUN LDL HDL PSA CK NO".split())
_DATE = r"\d{1,2}[./-]\d{1,2}[./-](?:19|20)?\d{2}"
BIRTH = re.compile(rf"(?<!\d)({_DATE}|(?:19|20)\d{{2}})(?='?\s*(?:d\.?\s*lu|dogumlu|tarihinde dogmus|dogum tarihli))")
ADDRESS = re.compile(
    r"(?<!\w)(?:[A-ZÇĞİÖŞÜ][\w'’-]+[ ]+){1,4}(?:Mah(?:allesi|\.)?|Cad(?:desi|\.)?|Sok(?:ak|ağı|\.)?|Bulv(?:arı|\.)?|Sitesi|Apt\.?|MAH(?:ALLESİ|\.)?|CAD(?:DESİ|\.)?|SOK(?:AK|AĞI|\.)?)(?!\w)"
    r"(?:[ ,]*(?:[A-ZÇĞİÖŞÜ][\w'’-]*\.?|No|Kat|Daire)?[ ]*[:.]?[ ]*(?:\d+[A-Z]?(?!\w))?){0,12}(?:[ ]*/[ ]*[A-ZÇĞİÖŞÜ][\wçğıöşü]+)?"
)
ORG = re.compile(
    r"(?<!\w)(?:(?:[A-ZÇĞİÖŞÜ][\w'’&.-]*|\d{1,3})[ ]+){1,6}(?:Hastanes[iİ]|HASTANES[İI]|Tıp[ ]*Merkez[iİ]|T[Iİ]P[ ]*MERKEZ[İI]|Hst\.(?:[ ]+[A-ZÇĞİÖŞÜ]\w+)?|HST\.(?:[ ]+[A-ZÇĞİÖŞÜ]+)?|S[İI]GORTA|Sigorta|Klini[ğg]i|KLİNİĞİ|A[İi][Ll][Ee][ ]+(?:[Hh][Ee][Kk][İi][Mm][Ll][İi][Ğğ][İi][ ]+[Bb][İi][Rr][İi][Mm][İi]|[Ss][Aa][Ğğ][Ll][Iı][Ğğ][Iı][ ]+[Mm][Ee][Rr][Kk][Ee][Zz][İi])|Laboratuvarı|LABORATUVARI)"
)
# Hastane adı satır sonunda bölünmüş: "ÖZEL ÖRNEK\nHASTANESİ"
ORG_WRAP = re.compile(r"(?<![^\n\t])((?:[A-ZÇĞİÖŞÜ]{2,}[ ]?){1,6})\n(?:HASTANES[İI]|[A-ZÇĞİÖŞÜ]*T[Iİ]P[ ]*MERKEZ[İI]|ANAB[İI]L[ ]*DALI)(?!\w)")
_NEAR_CODE = re.compile(r"[^\W_][-/_]$")
_ORG_SKIP = {
    "tetkikler", "tetkik", "hasta", "daha", "once", "raporu", "muayene", "sonuc", "epikriz", "klinik", "ve", "ile", "acil", "bolum",
    "goz", "gogus", "dahiliye", "ortopedi", "noroloji", "kardiyoloji", "genel", "cerrahi", "cocuk", "kadin", "dogum", "tani", "olay",
}
TITLE = re.compile(
    r"(?<!\w)(?:(?:[Aa]ssoc|[Aa]ssist|[Pp]hysio|[Pp]t|[Öö]ğr|[Gg]ör|[Aa]rş|[Oo]p|[Uu]zm|[Dd]oç|[Yy]rd|[Pp]rof|[Dd]r|[Dd]t|[Ee]cz|OP|UZM|DOÇ|PROF|DR)\.?[ ]*)*"
    r"(?P<t>[Dd]r|DR|[Pp]t|[Ff]zt|[Pp]rof|PROF|[Dd]oktor|DOKTOR|[Hh]ekim|[Hh]emşire|HEMŞİRE|[Aa]v|AV|[Ss]ayın|SAYIN|[Ss]n)\b\.?[ ]+(?:(?:[Öö]ğr|[Gg]ör|ÖĞR|GÖR)\.?[ ]*(?:[Üü]yesi|ÜYESİ|[Üü]\.|[Gg]ör\.?)?[ ]*)?(?P<n>[A-ZÇĞİÖŞÜ][\w'’-]+(?:[ ]+[A-ZÇĞİÖŞÜ][\w'’-]+){0,2})"
)


AFTER_TIME = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?[ ]?([A-ZÇĞİÖŞÜ][^\W\d_]+(?:[ ][A-ZÇĞİÖŞÜ][^\W\d_]+){0,4})")
SYSTEM_ID = re.compile(r"(?<!\w)[A-Z]{2,4}\d{9,}(?!\w)")
BEFORE_NAME = re.compile(r"(?<![\w.,/-])(?:\d{6,10}|[A-Z]{1,2}\d{4,8})(?=[ ]*-?[ ]+[A-ZÇĞİÖŞÜ][^\W\d_]{2,}[ ][A-ZÇĞİÖŞÜ][^\W\d_]+[ ]*(?:$|[\t\n]))", re.M)


MASKED_TCKN = re.compile(r"(?<![\w*])\d{1,4}\*{4,9}\d{2,4}(?![\w*])")
LONG_ID = re.compile(r"(?<![\w.,])(?:\d{15,26}|(?=[0-9a-f]*[a-f])\d{8}[0-9a-f]{8,28})(?![\w.,]*\d)")
MERSIS = re.compile(r"mersis\D{0,8}(\d(?:[ ]?\d){12,15})")
PHONE_GLUED = re.compile(r"(?<=[^\W\d_])0[ ]?5\d{2}[ ]\d{3}[ ]\d{2}[ ]\d{2}(?!\w)")
VKN = re.compile(r"(?<!\w)(?<!\d[.,])\d{3}[ ]?\d{3}[ ]?\d{4}(?![\w])")
# "Vergi dairesi / no: Örnek VD / 1234567890": arada daire adı olabilir, numara alt satıra kayabilir
TAX = re.compile(r"(?<!\w)(?:vergi|v\.?[ ]?d\.?)[ ]*(?:dairesi|d\.)?[ ]*(?:ve|[/,&-])?[ ]*(?:vergi[ ]*)?(?:kimlik[ ]*)?(?:no|numarasi)\b[^\d\n\t]{0,50}[\n\t]?[^\d\n\t]{0,30}(\d{10,11}|\d{3}[ ]\d{3}[ ]\d{4})(?!\w)")
NAME_THEN_TCKN = re.compile(r"((?:[A-ZÇĞİÖŞÜ][^\W\d_]+[ ]+){1,3}[A-ZÇĞİÖŞÜ][^\W\d_]+)[ \t,:(-]*\n?[ \t]*(?=T\.?C\.?(?:KN|[ ]*K[İIi]ML[İIi]K)|\(?T\.?C\.?[ ]*(?:No)?[ .:]*[1-9]\d{10})")
ADDRESS_LOW = re.compile(
    r"(?<!\w)[a-z]+(?:[ ][a-z]+)?[ ]+mah(?:allesi|\.)?[ ,.]+(?:[\w]+[ .]+){0,4}(?:sok(?:ak|agi)?|sk|cad(?:desi)?|cd|yolu)\b[ .,]*"
    r"(?:no[ .:]*\w+(?:[/-]\w+)*)?(?:[ ,]*[a-z]+)?(?:[ ]*/[ ]*[a-z]+)?"
)
_FIRM = re.compile(r"(?<!\w)(?:ltd|limited|l[tl]d)(?:[ .,]*\n?(?:s[tl]i|sirketi|\$ti))?\.?(?!\w)|(?<!\w)(?:a\.[ ]?s\.?|anonim\s+sirketi)(?!\w)")


def valid_vkn(value: str) -> bool:
    d = [int(c) for c in value if c.isdigit()]
    if len(d) != 10 or len(set(d)) < 3:
        return False
    total = 0
    for i in range(9):
        t = (d[i] + 9 - i) % 10
        total += 9 if t == 9 else t * 2 ** (9 - i) % 9
    return (10 - total % 10) % 10 == d[9]


def _firms(text: str, low: str):
    """Şirket unvanı: "Ltd. Şti." ya da "A.Ş." gördüğü yerden geriye, unvanın başına yürür."""
    for m in _FIRM.finditer(low):
        start, count, base = m.start(), 0, max(0, m.start() - 140)
        caps = text[m.start():m.end()].upper() == text[m.start():m.end()]
        for w in reversed(list(re.finditer(r"\S+", text[base:start]))):
            a, raw = base + w.start(), w.group()
            gap = text[a + len(raw):start]
            short = fold(raw).strip(".,") in {"san", "tic", "paz", "ve", "ins", "tur", "gida", "teks", "oto", "ith", "ihr", "ltd"}
            if count >= 11 or "\t" in gap or "\n\n" in gap or raw[-1] in ".,;:)" and not short or caps and not raw[0].isupper() and not short:
                break
            if "\n" in gap and not (caps and raw.isupper()):
                break
            start, count = a, count + 1
            if raw[0] in "(\"“":
                start += 1
                break
        if count >= 2:
            yield start, m.end()


def valid_tckn(value: str) -> bool:
    if len(value) != 11 or not value.isdigit() or value[0] == "0":
        return False
    d = [int(c) for c in value]
    return d[9] == (7 * sum(d[0:9:2]) - sum(d[1:8:2])) % 10 and d[10] == sum(d[:10]) % 10


def valid_iban(value: str) -> bool:
    v = re.sub(r"[\s-]", "", value).upper()
    if len(v) != 26 or not v[2:].isdigit():
        return False
    return int(v[4:] + "2927" + v[2:4]) % 97 == 1


def valid_card(value: str) -> bool:
    d = [int(c) for c in value if c.isdigit()]
    if len(set(d)) < 2 or not (d[0] in (3, 4, 5, 6) or d[:4] == [9, 7, 9, 2] or d[0] == 2):
        return False
    return sum(n if i % 2 == 0 else (n * 2 - 9 if n > 4 else n * 2) for i, n in enumerate(reversed(d))) % 10 == 0


def find(text: str) -> list[Span]:
    out: list[Span] = []

    def add(m, kind, conf, why, group=0, role=""):
        out.append(Span(m.start(group), m.end(group), kind, conf, why, role))

    for m in EMAIL.finditer(text):
        add(m, "EMAIL", 0.99, "e-posta biçimi")
    for m in TCKN.finditer(text):
        if sum(c.isdigit() for c in m.group()) >= 7 and valid_tckn(m.group().translate(_LOOKALIKE)):
            add(m, "TCKN", 0.99, "kontrol basamağı tuttu")
    for m in IBAN.finditer(text):
        add(m, "IBAN", 0.99 if valid_iban(m.group()) else 0.8, "IBAN biçimi")
    for m in CARD.finditer(text):
        if valid_card(m.group()):
            add(m, "CARD", 0.95, "kart kontrol basamağı tuttu")
    for m in PHONE.finditer(text):
        if not _NEAR_CODE.search(text[max(0, m.start() - 2):m.start()]):      # "18AB-532..." ürün kodudur
            add(m, "PHONE", 0.92, "telefon biçimi")
    for m in MRZ.finditer(text):
        add(m, "ID", 0.98, "kimlik kartı okuma satırı")
    for m in SERIAL.finditer(text):
        add(m, "ID", 0.9, "kimlik seri no biçimi")
    for m in PLATE.finditer(text):
        if m.group(1) not in _NOT_PLATE:
            add(m, "PLATE", 0.88, "plaka biçimi")
    for m in BIRTH.finditer(fold(text)):
        add(m, "BIRTH", 0.95, "doğum tarihi ifadesi", 1)
    for m in SYSTEM_ID.finditer(text):
        add(m, "ID", 0.9, "sistem kayıt no")
    low = fold(text)
    for m in MASKED_TCKN.finditer(text):
        add(m, "TCKN", 0.9, "yarısı yıldızlı kimlik no")
    for m in LONG_ID.finditer(text):
        add(m, "ID", 0.85, "belge doğrulama no")
    for m in VKN.finditer(text):
        if valid_vkn(m.group()) and re.search(r"(?:(?<!\w)(?:vkn|vn|vergi)(?!\w)|v\.?[ ]?[do0]\b)", low[max(0, m.start() - 45):m.start()]):
            add(m, "ID", 0.95, "vergi no")
    for m in TAX.finditer(low):
        add(m, "ID", 0.95, "vergi no", 1)
    for m in MERSIS.finditer(low):
        add(m, "ID", 0.95, "mersis no", 1)
    for m in PHONE_GLUED.finditer(text):
        add(m, "PHONE", 0.9, "telefon biçimi")
    for m in NAME_THEN_TCKN.finditer(text):
        add(m, "PERSON", 0.9, "kimlik nodan önceki ad", 1)
    for m in ADDRESS_LOW.finditer(low):
        end = m.start() + len(m.group().rstrip(" ,.:/"))
        out.append(Span(m.start(), end, "ADDRESS", 0.9, "adres biçimi"))
    for a, b in _firms(text, low):
        out.append(Span(a, b, "ORG", 0.88, "şirket unvanı"))
    for m in BEFORE_NAME.finditer(text):
        add(m, "ID", 0.85, "addan önceki numara")
        name = re.compile(r"[ ]*-?[ ]+([^\t\n]+?)[ ]*(?=$|[\t\n])", re.M).match(text, m.end())
        if m.group().isdigit() and name and len(name.group(1).split()) <= 4:
            out.append(Span(name.start(1), name.end(1), "PERSON", 0.9, "numaradan sonraki ad", "Hasta"))
    for m in AFTER_TIME.finditer(text):
        add(m, "PERSON", 0.9, "saat damgasından sonra", 1, "Sağlık Çalışanı")
    for m in ADDRESS.finditer(text):
        end = m.start() + len(m.group().rstrip(" ,.:/"))
        out.append(Span(m.start(), end, "ADDRESS", 0.9, "adres biçimi"))
    for m in ORG.finditer(text):
        start = m.start()
        while (w := re.match(r"(\S+)[ ]+", text[start:m.end()])) and fold(w.group(1)).strip(".,:") in _ORG_SKIP:
            start += w.end()
        if len(text[start:m.end()].split()) >= 2:
            out.append(Span(start, m.end(), "ORG", 0.88, "kurum adı"))
    for m in ORG_WRAP.finditer(text):
        add(m, "ORG", 0.88, "kurum adı")
    for m in TITLE.finditer(text):
        title = fold(m.group("t"))
        role = "Doktor" if title in {"dr", "prof", "doktor", "hekim"} else "Sağlık Çalışanı" if title in {"hemsire", "pt", "fzt"} else ""
        out.append(Span(m.start("n"), m.end("n"), "PERSON", 0.9, "unvandan sonra", role))
    return out
