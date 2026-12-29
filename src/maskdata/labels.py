"""Etiket ve değer: "Adı Soyadı: ..." satırları ve sütun başlıkları."""
from __future__ import annotations

import re
from collections import defaultdict

from .model import Doc, Span, fold

_NO = r"(?:numarasi|no\.?|kodu|id)"
_NAME = r"(?:ad[i1l]?\s*(?:ve|[/,-])?\s*soyad[i1l]?|isim\s*[/,-]?\s*soyisim|ad[i1l]|soyad[i1l]|ad|soyad|isim)"
# (tür, rol, desen, serbest metinde ayraçsız kabul)
_LABELS = [
    ("ID", "", rf"(?:hasta|protokol|dosya|basvuru|kabul|barkod|numune|ornek|biyopsi|accession|takip|provizyon|arsiv|kayit|istem|sicil|police|rapor|pasaport|sgk\s*sicil|sgk\s*takip|diploma|dip\.?\s*tes\w*\.?|(?:doktor\s*)?tescil|uzm\.?\s*tes\w*\.?|kart\s*/?\s*musteri|tes\.?|erisim|vergi(?:\s*kimlik)?|mersis|ticaret\s*sicil|h\.?\s*kimlik)\s*{_NO}", True),
    ("ID", "", r"vkn|imei|iccid|rapor\s*tarih\s*ve\s*no", True),
    ("PERSON", "Hasta Yakını", rf"(?:anne|baba|es|esi|veli|vasi|refakatci|hasta\s*yakini)\s*{_NAME}", False),
    ("PERSON", "Doktor", rf"(?:(?:isteyen|sorumlu|onaylayan|gonderen|tedavi\s*eden|raporu\s*yazan)\s+)?(?:doktor|hekim|uzman|tabip)(?:\s*{_NAME})?", False),
    ("PERSON", "Hasta", rf"(?:hasta(?:nin)?\s*)?{_NAME}|hasta|patient\s*name", False),
    ("TCKN", "", rf"(?:hasta\s*)?t\.?\s?c\.?\s*kimlik\s*(?:{_NO})?|tckn|tc\s*no|(?<!vergi )kimlik\s*{_NO}", True),
    ("BIRTH", "", r"dogum\s*tar(?:ihi|\.)|dog\.\s*tar\.?|d\.\s?tarihi", True),
    ("BIRTHPLACE", "", r"dogum\s*yeri", False),
    ("PHONE", "", r"(?:cep|ev|is|irtibat|iletisim)?\s*(?:telefonu?|tel\.?|gsm)(?:\s*no)?|iletisim", False),
    ("EMAIL", "", r"e\s*-?\s*posta(?:\s*adresi)?|e\s*-?\s*mail", False),
    ("ADDRESS", "", r"(?:ev\s*|ikamet(?:gah)?\s*)?adres[i]?(?:\s*[-/]\s*tel(?:efon)?)?|ikametgah", False),
    ("PERSON", "Sağlık Çalışanı", r"kullanici(?:\s*adi)?|hemsire(?:\s*adi)?|uygulayan|kaydeden|teknisyen", False),
    ("PERSON", "", r"(?:kiraya\s*veren|kiraci|alici|satici|vekil|kefil|imza\s*sahibi)", False),
    ("ORG", "", r"sube\s*adi|kurum(?:\s*adi)?|hastane(?:\s*adi)?|gonderen\s*kurum", False),
]
_RX = re.compile(r"(?<!\w)(?:" + "|".join(f"(?P<L{i}>{p})" for i, (_, _, p, _) in enumerate(_LABELS)) + r")(?!\w)")
_VALUE = {
    "TCKN": re.compile(r"[\d*xoil|sbz][\d*xoil|sbz ]{6,14}"),
    "BIRTH": re.compile(r"\d{4}-\d{1,2}-\d{1,2}|[a-z]+\.? \d{1,2},? \d{4}|(?:(?:erkek|kadin|e|k)\s*/\s*)?\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}|\d{1,2}\s+[a-z]+\s+\d{4}|(?:19|20)\d{2}(?!\d)"),
    "PHONE": re.compile(r"\+?[\d(oil|][\doil| ()./-]{6,22}"),
    "EMAIL": re.compile(r"[\w.+-]*\s*@\s*\S+"),
    "ID": re.compile(r"(?:\d{1,2}[./]\d{1,2}[./]\d{4}\s*-\s*)?[a-z]{1,2}\s\d{5,}|(?=[a-z0-9*./_-]*[\d*])[a-z0-9*./_-]{4,30}"),
}
_STOP = set("yok var bilinmiyor belirtilmemis normal tarihi numarasi bilgileri raporu geldi goruldu".split())


def _kind(match) -> tuple[str, str, bool]:
    kind, role, _, loose = _LABELS[int(match.lastgroup[1:])]
    return kind, role, loose


# Kişisel veri taşımayan sütunlar. Altları yapay zekâdan korunur, böylece ilaç ve tanı adı kişi sanılmaz.
_CLINICAL = re.compile(
    r"(?:(?:ilac|urun|malzeme|hizmet|islem|tetkik|tahlil|test|etkin madde|tani|ameliyat|bolum|servis|klinik|brans|poliklinik|lab)(?:\s*(?:/|ve)?\s*(?:adi|ismi|kodu|turu|tanimi|aciklamasi|tipi))?"
    r"|tani(?:lar)?|teshis|icd(?:\s*\w+)?|tipi?|turu|dozu?|birimi?|miktari?|adet|fiyati?|tutari?|sonuc(?:lar)?|referans(?:\s*\w+)?|(?:sut|ubb|ttb|hizmet)?\s*kod(?:u|lari)?|barkodu?|kdv(?:\s*%)?|iskonto|%)"
)
_NEUTRAL = re.compile(r"[\w.]+\s*tar\.?|(?:(?:plan|islem|istem|rapor|muayene|baslangic|bitis|hizmet|yatis|cikis|uygulama)\s*)?(?:tarihi?|saati?|zamani?)|sira(?:\s*no)?|no|durumu?|(?:hekim |doktor |hemsire )?notu|aciklama")


def column_role(name: str):
    """'klinik', 'notr', (tür, rol) ya da None"""
    if "_" in name:
        role = db_role("", name)
        return "notr" if role in ("id", "serbest") else role
    low = fold(name).strip(" .:-/")
    if _CLINICAL.fullmatch(low):
        return "klinik"
    if _NEUTRAL.fullmatch(low):
        return "notr"
    if _ENGLISH_PLAIN.fullmatch(low):
        return "klinik" if low in ("diagnosis", "medication", "drug", "dose", "test", "result", "unit") else "notr"
    got = label_of(low)
    return got[:2] if got and got[:2] != ("PERSON", "") else None      # "Satıcı | Alıcı" taraf bloğudur, tablo değil


# ---------- veritabanı sütunları: ad_soyad, customerPhone, birth_date ----------
STRUCT = "\0"          # veri satırı değil, tablo yapısındaki ya da yorumdaki metin
_WHO = r"(?:musteri|uye|personel|calisan|kullanici|hasta|doktor|hekim|ogrenci|ogretmen|veli|yetkili|alici|satici|gonderen|teslim alan|anne|baba|es|kisi|yakin|sahibi|temsilci|sofor|surucu|customer|client|user|employee|staff|patient|doctor|student|teacher|contact|person|member|owner|driver|recipient|sender|mother|father|spouse|author|billing|shipping)"
_DB = [(kind, re.compile(rf"(?:.* )?(?:{rx})")) for kind, rx in (
    ("SECRET", r"password|passwd|pwd|parola(?:si)?|sifre(?:si)?|secret|token|api ?key|salt|private ?key|cvv|cvc|pin|(?:password|parola|sifre|pass)(?:_| )?hash|pin ?kodu|(?:secret|access) ?key"),
    ("TCKN", r"tckn|tc|tc ?kimlik(?: ?no)?|tc ?no|kimlik(?: ?no)?|national ?id|identity ?(?:no|number)|citizen(?:ship)? ?(?:id|no|number)|ssn"),
    ("ID", r"vkn|vergi ?(?:kimlik ?)?(?:no|numarasi)|tax ?(?:id|no|number)|vat ?(?:no|number)|passport(?: ?(?:id|no|number))?|pasaport(?: ?no)?|license ?(?:no|number)|ehliyet(?: ?no)?|sicil(?: ?no)?|account ?(?:no|number)|hesap ?no|user ?name|kullanici ?adi|login|nick ?name|auth ?code|provizyon ?kodu|imei|device ?id|cihaz ?id"),
    ("EMAIL", r"e ?mail(?: ?(?:address|adresi))?|mail|e ?posta(?: ?adresi)?|mail ?adresi"),
    ("PHONE", r"(?:tele)?phone(?: ?(?:no|number))?|mobile(?: ?(?:no|number|phone))?|cell(?: ?phone)?|fax|faks|gsm(?: ?no)?|tel(?: ?no)?|cep(?: ?(?:no|tel|telefonu?))?|telefonu?(?: ?(?:no|numarasi))?|whatsapp"),
    ("BIRTH", r"birth ?date|birth ?day|dob|date of birth|born(?: ?(?:at|on))?|dogum ?(?:tarihi?|gunu)|d ?tarihi"),
    ("BIRTHPLACE", r"birth ?place|place of birth|dogum ?yeri"),
    ("IBAN", r"iban(?: ?(?:no|number))?"),
    ("CARD", r"(?:credit ?)?card ?(?:no|number)|(?:kredi ?)?kart(?:i)? ?(?:no|numarasi)|pan"),
    ("PLATE", r"plaka(?:si)?|plate(?: ?(?:no|number))?"),
    ("IP", r"ip|ip ?(?:adresi?|address)|(?:remote|client) ?addr"),
    ("ADDRESS", r"adresi?|address(?: ?line)?|street(?: ?address)?|(?:ev|is|fatura|teslimat) ?adresi|sokak|street ?name"),
    ("ORG", r"company(?: ?name)?|firma(?: ?(?:adi|unvani))?|sirket(?: ?(?:adi|unvani))?|ticari ?unvan"),
    ("PERSON", r"(?:ad|adi|isim) ?(?:ve )?(?:soyad|soyadi|soyisim)|soyad|soyadi|soyisim|(?:full|first|last|middle|given|family|maiden|sur) ?name|contact ?person|kizlik ?soyadi|yetkili(?: ?kisi)?"),
)]
_ANY_NAME = re.compile(r"(?:ad|adi|ismi?|name)")
_WHO_NAME = re.compile(rf"{_WHO} (?:ad|adi|ismi?|name)")
_NOT_PEOPLE = re.compile(
    r"\b(?:urun|kategori|marka|model|sehir|il|iller|ilce|ulke|bolum|departman|rol|roller|yetki|menu|sayfa|ayar|birim|depo|sube|hizmet|ilac|proje|gorev|durum|tur|tip|etiket|dosya|"
    r"product|categor|brand|cit(?:y|ies)|countr|region|department|role|permission|setting|page|tag|file|item|project|task|status|type|unit|warehouse|branch|service|plan|migration)\w*")
_DB_NEUTRAL = re.compile(
    r"(?:.* )?(?:at|date|time|timestamp|zamani?|tarihi?|status|state|city|country|sehir|il|ilce|ulke|currency|para birimi|type|quantity|qty|price|amount|total|tutar|fiyat|adet|stok|stock|gender|cinsiyet|role|rol|"
    r"category|kategori|language|dil|locale|slug|version|active|aktif|enabled|deleted|silindi|sort|order|sira|count|sayisi|maas|salary)")
_FREE = re.compile(r"(?:.* )?(?:not|notu|notlar|notlari|note|notes|aciklama|aciklamasi|description|comment|comments|yorum|mesaj|message|body|icerik|content|remark|remarks)")


def plain(column: str) -> str:
    """musteriAdi ve MUSTERI_ADI1: "musteri adi"."""
    name = re.sub(r"(?<=[a-zçğıöşü0-9])(?=[A-ZÇĞİÖŞÜ])", " ", column)
    return " ".join(re.sub(r"\d+$", "", fold(name).replace("_", " ").replace("-", " ").strip()).split())


def db_role(table: str, column: str):
    """'klinik', 'notr', 'id' (tablolar arası anahtar), 'serbest' (serbest metin), (tür, rol) ya da None"""
    low = plain(column)
    for kind, rx in _DB:
        if rx.fullmatch(low):
            return kind, ""
    if re.fullmatch(r"(?:last|next|son|sonraki) (?:no|number|numara)", low):
        return "notr"                    # sayaç
    if re.fullmatch(r"(?:.* )?(?:id|uuid|guid)", low):
        return "id"
    if _FREE.fullmatch(low):
        return "serbest"
    if _WHO_NAME.fullmatch(low):
        return "PERSON", ""
    if _ANY_NAME.fullmatch(low):
        return "notr" if _NOT_PEOPLE.search(plain(table)) else ("PERSON", "")
    role = column_role(low)
    return role or ("notr" if _DB_NEUTRAL.fullmatch(low) else None)


# "... no" ile biten her etiket kişiye ait bir numara sayılır; kişiyi göstermeyen numaralar burada elenir.
_NOT_PERSONAL = set("""sayfa sira oda yatak kat daire kapi bina blok ada parsel pafta mah mahalle mahallesi sok sk sokak sokagi cad cd cadde caddesi
bulv blv bulvar bulvari apt apartmani site sitesi evler evleri yolu koyu mevkii lot parti madde kalem stok urun ilac malzeme hizmet tetkik test tahlil
model rev revizyon dokuman form kanun yonetmelik teblig genelge gazete standart surum versiyon tablo sekil ek bolum fikra bent grup telefon telefonu
tel gsm faks fax cep masa salon poliklinik kabin cihaz icd sut ubb ttb kod kodu doz numune tup""".split())
_NUMBER = re.compile(r"(?<![\w.])([a-z][a-z.]*(?:[ ]?[ /-][ ]?[a-z][a-z.]*){0,3}?)[ ]*[/-]?[ ]*(?<!\w)(?:no|nosu|numarasi|numara)\.?(?!\w)")
_NUMBER_VALUE = re.compile(r"(?:[a-z]{1,3}[ ](?=\d))?(?=[a-z0-9*./_-]*\d)[a-z0-9][a-z0-9*./_-]{2,34}")


def _personal(words: str) -> bool:
    return not any(w in _NOT_PERSONAL for w in re.findall(r"[a-z]+", words))


_ENGLISH = [(kind, role, re.compile(rx)) for kind, role, rx in (
    ("PERSON", "Hasta", r"patient(?: name)?"),
    ("PERSON", "Doktor", r"(?:attending |referring )?(?:doctor|physician|surgeon)(?: name)?"),
    ("PERSON", "", r"(?:(?:full|first|last|middle|family|given|employee|customer|contact|client|member|student) ?)?name|surname|employee|customer|contact person|emergency contact"),
    ("BIRTH", "", r"date of birth|birth ?date|d\.?o\.?b"),
    ("PHONE", "", r"(?:(?:home|work|cell|mobile|contact) )?(?:tele)?phone(?: (?:no|number))?|mobile|cell"),
    ("EMAIL", "", r"e-?mail(?: address)?"),
    ("ADDRESS", "", r"(?:(?:home|mailing|billing|shipping|street|postal) )?address"),
    ("ID", "", r"ssn|mrn|(?:social security|passport|nhs|national id|medical record|account|policy|member|patient|employee|tax|driver'?s licen[sc]e)(?: (?:no|number|id))+"),
)]
_ENGLISH_PLAIN = re.compile(r"department|position|title|job title|status|city|country|state|gender|sex|age|amount|price|total|quantity|qty|currency|type|category|diagnosis|medication|drug|dose|test|result|unit|notes?|description|(?:(?!birth)[a-z]+ )?date")


def label_of(cell: str):
    low = fold(cell).strip(" \t:|-.")
    for kind, role, rx in _ENGLISH:
        if rx.fullmatch(low):
            return kind, role, False
    if m := _RX.fullmatch(low):
        return _kind(m)
    m = _NUMBER.fullmatch(low)
    return ("ID", "", False) if m and _personal(m.group(1)) else None


def _numbers(text: str, low: str) -> list[Span]:
    """Etiketi listede olmayan numaralar: "Abone No: ...", "Şasi No ...", "Dosya / Esas No: 2024/118"."""
    out = []
    for m in _NUMBER.finditer(low):
        if not _personal(m.group(1)):
            continue
        sep = re.compile(r"[ ]*[:|\t][ \t]*\n?|[ ]*\n|[ ]+").match(low, m.end())
        got = _NUMBER_VALUE.match(low, sep.end()) if sep else None
        if not got:
            continue
        value = got.group().rstrip(".-/")
        digits = sum(c.isdigit() for c in value)
        sure = any(c in sep.group() for c in ":|\t")      # ayraç yoksa yalnızca uzun numara kabul edilir
        if digits < (3 if sure else 5) or re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d+\.\d{1,2}", value):
            continue
        out.append(Span(got.start(), got.start() + len(value), "ID", 0.93, "numara etiketinden"))
    return out


def _value(text: str, low: str, start: int, end: int, kind: str) -> tuple[int, int] | None:
    while start < end and text[start] in " \t:|-.":
        start += 1
    while end > start and text[end - 1] in " \t|,;":
        end -= 1
    if start >= end:
        return None
    if kind in _VALUE:
        m = _VALUE[kind].match(low, start, end)
        if not m or kind == "ID" and re.fullmatch(r"\d{1,2}[./]\d{1,2}[./]\d{4}", m.group().strip(" .-")):
            return None
        return start, start + len(m.group().rstrip(" .-/("))
    if kind == "PERSON" and (m := re.match(r"[A-Z]{0,3}\d{3,}[ ]*-?[ ]*(?=[^\W\d_])", text[start:end])):
        start += m.end()                     # "X12345 - Ad Soyad"
    words = list(re.finditer(r"\S+", text[start:end]))
    if kind == "PERSON":
        last = 0
        for w in words[:6]:
            raw = w.group().strip(".,;()")
            if not raw or any(c.isdigit() for c in raw) or not raw[0].isupper() or fold(raw) in _STOP:
                break
            last = w.end()
            if w.group()[-1] in ",;(":
                break
        return (start, start + len(text[start:start + last].rstrip(" ,;("))) if last else None
    if kind == "BIRTHPLACE":
        m = re.match(r"[^\W\d_]+(?:\s*/\s*[^\W\d_]+)?", text[start:end])
        return (start, start + m.end()) if m else None
    if kind == "ORG" and not text[start].isupper():
        return None
    if len(words) > 25 or (kind == "ADDRESS" and not (re.search(r"\d|/|mah|sok|cad", low[start:end]) or len(words) <= 4 and text[start].isupper())):
        return None
    return start, end


def find(doc: Doc) -> list[Span]:
    text, low = doc.text, fold(doc.text)
    out: list[Span] = []
    hits = list(_RX.finditer(low))
    for i, m in enumerate(hits):
        kind, role, loose = _kind(m)
        if kind == "PERSON" and re.search(r"[^\W\d_][ ]{1,2}$", low[max(0, m.start() - 12):m.start()]):
            continue                         # "Şube Adı", "İlaç Adı" kişi etiketi değildir
        nxt = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        line_end = text.find("\n", m.end())
        line_end = len(text) if line_end < 0 else line_end
        sep = re.match(r"[ ]*[:|\t][ \t]*", text[m.end():line_end])
        if not sep and not (loose and text[m.end():m.end() + 1] == " "):
            # Değer bir alt satırda: yalnızca etiket satırın sonundaysa ve satır tek etiketse
            alone = not text[m.end():line_end].strip() and not text[text.rfind("\n", 0, m.start()) + 1:m.start()].strip()
            if not alone or line_end >= len(text):
                continue
            start, end = line_end + 1, text.find("\n", line_end + 1)
            end = len(text) if end < 0 else end
            if label_of(text[start:end]):
                continue
        else:
            start, end = m.end() + (sep.end() if sep else 1), line_end
            tab = text.find("\t", start, end)
            end = tab if tab >= 0 else end
            if m.end() <= nxt < end and re.match(r"[ ]*[:]", low[hits[i + 1].end():]):
                end = nxt
            if kind in ("ID", "TCKN") and not text[start:end].strip() and line_end < len(text):
                start, end = line_end + 1, text.find("\n", line_end + 1)      # "Takip No :" değeri alt satırda
                end = len(text) if end < 0 else end
        got = _value(text, low, start, end, kind)
        if not got or label_of(text[got[0]:got[1]]):
            continue
        s, e = got
        if kind == "ADDRESS" and e == line_end:      # adres en fazla bir satır daha sürebilir
            stop = text.find("\n", line_end + 1)
            stop = len(text) if stop < 0 else stop
            extra = low[line_end + 1:stop]
            if ":" not in extra.replace("no:", "").replace("daire:", "").replace("kat:", "") and re.search(r"\b(?:mah|sok|cad|no|daire|kat)\b|/", extra) and len(extra) < 90:
                e = stop
        out.append(Span(s, e, kind, 0.95, "etiketten", role))
    for start, end, name in doc.cells:
        role = column_role(name)
        if isinstance(role, tuple):
            got = _value(text, low, start, end, role[0])
            if got:
                # Kişi sütununda hücrenin tamamı addır; alt satıra kayan soyadı da kapanır
                got = (got[0], end) if role[0] == "PERSON" and not re.search(r"\d", text[got[0]:end]) else got
                out.append(Span(*got, role[0], 0.95, "sütun başlığından", role[1]))
    return out + _numbers(text, low) + ([] if doc.cells else _columns(doc))


def clinical_cells(doc: Doc) -> list[tuple[int, int]]:
    return [(a, b) for a, b, name in doc.cells if column_role(name) == "klinik"]


def _columns(doc: Doc) -> list[Span]:
    """Başlığı kişisel veri olan sütunun altındaki hücreler."""
    rows: list[list[tuple[int, int, float, float]]] = []
    if doc.boxes:
        by_row = defaultdict(list)
        for b in doc.boxes:
            by_row[b.page, b.row].append(b)
        for key in sorted(by_row):
            cells: list[list] = []
            for b in sorted(by_row[key], key=lambda x: x.start):
                if cells and "\t" not in doc.text[cells[-1][1]:b.start]:
                    cells[-1][1], cells[-1][3] = b.end, max(cells[-1][3], b.x1)
                else:
                    cells.append([b.start, b.end, b.x0, b.x1])
            rows.append([tuple(c) for c in cells])
    else:
        pos = 0
        for line in doc.text.split("\n"):
            cells, p = [], pos
            for i, cell in enumerate(line.split("\t")):
                cells.append((p, p + len(cell), float(i), i + 0.9))
                p += len(cell) + 1
            rows.append(cells)
            pos += len(line) + 1
    out, low = [], fold(doc.text)
    active: list[tuple[str, str, float, float]] = []
    for cells in rows:
        kinds = [label_of(doc.text[c[0]:c[1]]) for c in cells]
        filled = [c for c in cells if doc.text[c[0]:c[1]].strip()]
        header = len(filled) >= 2 and any(kinds) and not any(
            any(ch.isdigit() for ch in doc.text[c[0]:c[1]]) or ":" in doc.text[c[0]:c[1]] for c in filled
        )
        if header and sum(k is not None for k in kinds) * 2 >= len(filled) or (header and len(filled) >= 3):
            active = [
                (k[0], k[1], c[2] - 4, cells[i + 1][2] - 4 if i + 1 < len(cells) else c[3] + 160)
                for i, (c, k) in enumerate(zip(cells, kinds)) if k
            ]
            if not doc.boxes:
                active = [(a, b, l + 4, l + 4.95) for a, b, l, _ in active]
            continue
        if len(filled) < 2:
            active = []
            continue
        for kind, role, left, right in active:
            for c in cells:
                if left <= c[2] + min(c[3] - c[2], right - left) / 2 < right and label_of(doc.text[c[0]:c[1]]) is None:
                    got = _value(doc.text, low, c[0], c[1], kind)
                    if got:
                        out.append(Span(*got, kind, 0.93, "sütun başlığından", role))
        # "Satıcı | Alıcı" tablo değil, taraf bloğudur: yalnızca ilk satırı addır, altı adres ve vergi bilgisidir
        active = [x for x in active if x[:2] != ("PERSON", "")]
    return out
