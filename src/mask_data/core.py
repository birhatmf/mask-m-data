from __future__ import annotations

import hashlib
import hmac
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


class MaskingError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Finding:
    start: int
    end: int
    kind: str
    value: str
    confidence: float = 1.0
    source: str = "rule"
    rule_id: str = ""


@dataclass(frozen=True, slots=True)
class MaskPolicy:
    mask_all_dates: bool | None = None
    min_confidence: float = 0.0
    ocr_fuzzy: bool = True
    use_ner: bool = True
    mode: str = "redact"  # "redact" | "pseudonymize"
    pseudonym_salt: str = ""
    preset: str = "medical"
    exclude_kinds: frozenset[str] = frozenset()
    allowlist: tuple[str, ...] = ()
    denylist: tuple[str, ...] = ()
    stamp_labels: bool = False
    pdf_password: str = ""

    @property
    def effective_mask_all_dates(self) -> bool:
        if self.mask_all_dates is not None:
            return self.mask_all_dates
        return os.environ.get("MASK_DATA_MASK_ALL_DATES") == "1"

    @property
    def effective_salt(self) -> str:
        return self.pseudonym_salt or os.environ.get("MASK_DATA_PSEUDONYM_SALT", "mask-data-default-salt")


def pseudonym_token(kind: str, value: str, salt: str) -> str:
    canonical = " ".join(normalize(value).casefold().split())
    digest = hmac.new(salt.encode("utf-8"), f"{kind}:{canonical}".encode("utf-8"), hashlib.sha256).hexdigest()[:6]
    return f"[{kind}_{digest}]"


def confidence_band(confidence: float) -> str:
    if confidence >= 0.85:
        return "high"
    if confidence >= 0.55:
        return "medium"
    return "low"


LOOKALIKE_DIGITS = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "D": "0",
        "I": "1",
        "l": "1",
        "|": "1",
        "İ": "1",
        "ı": "1",
        "S": "5",
        "B": "8",
        "Z": "2",
        "G": "6",
        "b": "6",
    }
)


EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w.-])", re.UNICODE)
OCR_EMAIL_LIKE = re.compile(
    r"(?<![\w.+-])[\w.+-]{2,}\s*@\s*[\w-]{2,}(?:\s*[.,]\s*[\w-]{2,})+(?![\w.-])",
    re.UNICODE,
)
TCKN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
TR_IBAN = re.compile(r"(?<!\w)TR\s*\d{2}(?:[\s-]?\d{4}){5}[\s-]?\d{2}(?!\w)", re.IGNORECASE)
OCR_TR_IBAN_LIKE = re.compile(
    r"(?<!\w)TR\s*[\dOoDIl|İıSBZbG]{2}(?:[\s-]?[\dOoDIl|İıSBZbG]{4}){5}[\s-]?[\dOoDIl|İıSBZbG]{2}(?!\w)",
    re.IGNORECASE,
)
PHONE = re.compile(
    r"(?<![\w.])(?:(?:\+?90[ ().-]*)?0?[ (]*[23458](?:\.?\d{2}|\d{2})[ ).-]*\d{3}[ .-]*\d{2}[ .-]*\d{2}|444[ .-]?\d{2}[ .-]?\d{2})(?!\w)"
)
OCR_PHONE_LIKE = re.compile(
    r"(?<![\w.])(?:(?:\+?9[0Oo][ ().-]*)?[0Oo]?[ (]*[23458SB][\dOoDIl|İıSBZbG]{2}[ ).-]*[\dOoDIl|İıSBZbG]{3}[ .-]*[\dOoDIl|İıSBZbG]{2}[ .-]*[\dOoDIl|İıSBZbG]{2}|444[ .-]?[\dOoDIl|İıSBZbG]{2}[ .-]?[\dOoDIl|İıSBZbG]{2})(?!\w)"
)
# ICAO 9303 MRZ (T.C. Kimlik Kartı / Pasaport makine okunur 2-3 satırlık alt blok)
MRZ_LINE = re.compile(r"(?<!\w)(?=[A-Z0-9<]{18,46}(?!\w))(?:[A-Z0-9<]*<<[A-Z0-9<]*|[A-Z0-9]<[A-Z]{3}[A-Z0-9<]{12,})(?!\w)")
# T.C. Kimlik Kartı (TCKK) Seri Numarası: 1 harf + 2 rakam + 1 harf + 5 rakam (ör. A12B34567)
TR_ID_SERIAL = re.compile(r"(?<!\w)[A-Z]\d{2}[A-Z]\d{5}(?!\w)")
# Kredi kartı (Visa/MC/Amex/Troy/Discover: 4-4-4-4 veya bitişik 15-16 hane, Luhn doğrulamalı)
CREDIT_CARD = re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{3,4}(?!\d)")
# Türkiye araç plakası: 01-81 + 1-3 büyük harf + 2-4 rakam (yalnızca aynı satırda yatay boşluk, tıbbi birim/tahlil kodları hariç)
TR_PLATE = re.compile(r"(?<!\w)(?:0[1-9]|[1-7]\d|8[01])[ \t]+[A-Z]{1,3}[ \t]+\d{2,4}(?!\w)")
PLATE_UNIT_BLOCKERS = frozenset(
    {
        "MG", "ML", "MM", "CM", "KG", "GR", "IU", "DL", "UL", "PG", "NG", "MCG", "MEQ", "MMOL", "SEC", "MIN", "HR", "NO",
        "AST", "ALT", "ALP", "GGT", "LDH", "CRP", "TSH", "ESR", "WBC", "RBC", "HGB", "HCT", "PLT", "MCV", "MCH", "INR", "BUN", "LDL", "HDL", "PSA", "AFP", "CEA", "BNP", "CK",
    }
)
# Araç Şasi No (ISO 3779 VIN: 17 karakter, I/O/Q içermez, hem harf hem rakam içerir)
VEHICLE_VIN = re.compile(r"(?<!\w)(?=[A-HJ-NPR-Z0-9]{17}(?!\w))(?=[A-HJ-NPR-Z0-9]*[A-HJ-NPR-Z])(?=[A-HJ-NPR-Z0-9]*\d)[A-HJ-NPR-Z0-9]{17}(?!\w)")
# Standalone identifiers and narrative ages that appear without a field label.
HOSPITAL_ID = re.compile(r"(?<!\w)(?:HOSP\d{5,}|MRN\d{4,}|BILL\d{4,}|LNI\d{8,})(?!\w)", re.IGNORECASE)
DOCTOR_ID = re.compile(r"(?<!\w)DR\d{3,}[A-Z]?(?!\w)")
NARRATIVE_AGE = re.compile(r"(?<!\d)\d{1,3}-year-old(?!\w)", re.IGNORECASE)
TR_NARRATIVE_AGE = re.compile(
    r"(?<!\d)\d{1,3}\s*(?:yaşında(?:ki)?|yasinda(?:ki)?|yaşlı|yasli|y\.?\s*(?:erkek|kadın|kadin|kız|kiz|hasta))\b",
    re.IGNORECASE | re.UNICODE,
)
DATE_LIKE = re.compile(r"(?<!\d)(?:\d{1,2}[/.]\d{1,2}[/.]\d{2,4}|\d{4}[/.]\d{1,2}[/.]\d{1,2})(?!\d)")
# Full-PHI mode: also mask every standalone date, not only DOB and labelled dates.
MASK_ALL_DATES = os.environ.get("MASK_DATA_MASK_ALL_DATES") == "1"

# One character stays one character: match offsets still address the original PDF.
TRANSLATION = str.maketrans(
    "ÇĞİÖŞÜçğıöşüâîûÂÎÛ\u00a0\u202f：’–−",
    "CGIOSUcgiosuaiuAIU  :'--",
)


def normalize(text: str) -> str:
    return text.translate(TRANSLATION)


NUMBER = r"(?:numarasi|numara|number|no\.?|id|kodu)"
OWNER = r"(?:(?:hasta(?:nin)?|ogrenci(?:nin)?|sigortali(?:nin)?|alici|verici|donor)\s+)?"
NAME = (
    r"(?:ad[i1l]?\s*(?:[/,;-]|ve)?\s*soyad[i1l]?|isim\s*[/,;-]?\s*soyisim|"
    r"soyad[i1l]?\s*/\s*surname|ad[i1l]?\s*/\s*given\s*name(?:\(s\))?|"
    r"given\s*name(?:\(s\))?|surname|adi|soyadi|ad|soyad|name)"
)
BIRTH = r"(?:dogum\s*(?:tarihi|tar\.?)|dog\.\s*tar\.?|d\.\s*(?:tarihi|t\.?)|date\s*of\s*birth|dob)"
SEX = r"(?:cinsiyet[i]?|gender|sex)"
AGE = r"(?:yas[i]?|age)"
DEMOGRAPHIC = rf"(?:{BIRTH}|{SEX}|{AGE})"
ID_PREFIX = r"(?:hasta|ogrenci|protokol|dosya|islem|muracaat|basvuru|kabul|tetkik|barkod|barkot|rapor|numune|ornek|biyopsi|sitoloji|erisim|accession|takip|provizyon|arsiv|kayit|istem|vergi|seri|belge|document|sicil|police|hasar|zeyil|ruhsat|sasi|mersis)"

# Clinical/administrative headings that stay intact but terminate a preceding value.
# Yatay boşluk ([ \t]) kullanılır; böylece satır sonundaki bir değer sonraki satırın etiketiyle birleşip KEEP sayılmaz.
BOUNDARY = (
    r"tetkiki?[ \t]*isteyen|raporu[ \t]+onaylayan|laboratuvar[ \t]+ruhsat[ \t]+no|"
    r"veren[ \t]+makam(?:[ \t]*/[ \t]*issued[ \t]+by)?|issued[ \t]+by|imzasi?(?:[ \t]*/[ \t]*signature)?|"
    r"(?:tetkik|numune|ornek|uzman|test|sikayet[ \t]+baslangic)[ \t]*(?:istem|alma|alim|kabul|onay)?[ \t]*(?:tarih[i]?|zamani)(?:[ \t]*/[ \t]*saat)?|"
    r"(?:rapor|analiz|muayene|yatis|cikis|tani|yazdirma|onay|sikayet[ \t]+baslangic)[ \t]+tarih[i]?|"
    r"(?:numune|ornek|doku)[ \t]+(?:turu|adi)|(?:isteyen|gonderen)[ \t]+(?:servis|klinik)|"
    r"(?:ilac|ameliyat|islem|bolum|asi|bakteri|test|tahlil|tetkik|etken[ \t]+madde)[ \t]+adi|"
    r"(?:lezyon|tumor|nodul|kitle|kist|anatomik)[ \t]+konum[u]?|olcum[ \t]+birim[i]?|"
    r"sikayet(?:i|[ \t]+suresi|[ \t]+oykusu)?|fiziki[ \t]+muayene|karar(?:[ \t]*[-/]?[ \t]*tedavi)?|tedavi(?:[ \t]+plani)?|"
    r"anamnez|ozgecmis|soygecmis|oneriler|epikriz|muayene[ \t]+bulgulari|klinik[ \t]+seyir|"
    r"kullandigi[ \t]+ilaclar|alerji(?:ler)?|vital[ \t]+bulgular|detay[ \t]+goruntule|"
    r"(?:on[ \t]+)?tani|tanisi?|bulgular|klinik[ \t]+(?:bilgi|oyku|tani)|sonuc(?:lar[i]?)?|"
    r"referans(?:[ \t]+araligi)?|tahlil|birim[i]?|tarih|saat|"
    r"aciklama|yontem|endikasyon|kan[ \t]+grubu|sayfa|"
    r"(?:web|internet|portal|sistem|eposta)[ \t]+adresi|"
    r"diagnosis|findings|impression|medications?|reference(?:[ \t]+range)?|"
    r"procedure|specimen|method|indication|blood[ \t]+type"
)

# Provider/staff labels: the label is kept, the following value is masked.
PROVIDER = (
    rf"(?:(?:isteyen|sorumlu|onaylayan|gonderen|uzman|referring|ordering|attending|primary)\s+)?"
    rf"(?:doktor|doctor|provider|physician|surgeon|rgeon)(?:\s+{NAME})?|"
    rf"(?:doktor|hekim|tabip|uzman|doctor|physician|provider|surgeon)\s+{NAME}|"
    rf"(?:dr|prof|doc)\.?\s+{NAME}"
)
ORGANIZATION = (
    rf"(?:kurum|hastane|birim|saglik\s*(?:tesisi|kurulusu)|sigorta\s*sirketi|laboratuvar|organization|organisation|hospital|"
    rf"facility|clinic|institution)(?:\s*(?:adi|adres[i]?|name))?"
)
LABEL_SOURCES = {
    "KEEP": BOUNDARY,
    "PROVIDER": PROVIDER,
    "ORGANIZATION": ORGANIZATION,
    "PERSON": (
        rf"{OWNER}{NAME}|"
        rf"(?:anne|baba|refakatci|hasta\s*yakini)\s*(?:ad[i1ln]?|soyad[i1l]?|{NAME})(?:\s*[/m]\s*(?:mother|father)'?s?\s*(?:name|wame))?|"
        rf"(?:mother|father)'?s?\s*(?:name|wame)|patient\s*name|full\s*name"
    ),
    "DEMOGRAPHIC": rf"{OWNER}{DEMOGRAPHIC}(?:\s*[/,;-]\s*{DEMOGRAPHIC})+",
    "BIRTH_DATE": rf"{OWNER}{BIRTH}|son\s*gecerlilik(?:\s*/\s*valid\s*until)?|valid\s*until",
    "BIRTH_PLACE": rf"{OWNER}(?:dogum\s*yeri|place\s*of\s*birth)",
    "SEX": rf"{OWNER}{SEX}",
    "AGE": rf"{OWNER}{AGE}",
    "TCKN": rf"{OWNER}(?:t\.?\s*c\.?\s*(?:kimlik\s*)?(?:{NUMBER})?|tckn|kimlik\s*{NUMBER}|national\s*id|tr\s*identity\s*no\.?)",
    "SSN": r"(?:social\s*security(?:\s*(?:number|no))?|ssn)",
    "PATIENT_ID": rf"{OWNER}(?:(?:hucre|serum)\s+)?{ID_PREFIX}(?:\s*/\s*{ID_PREFIX})*\s*{NUMBER}|patient\s*id|accession\s*number|medical\s*record(?:\s*(?:number|no))?|mrn",
    "IDENTIFIER": (
        rf"(?:yabanci\s*kimlik|pasaport|sgk\s*sicil|sigorta\s+{NUMBER}|yupass|medula|plaka|iban|vkn|mersis|sasi|vin|police|hasar\s*dosya|provizyon|zeyil|ruhsat\s*seri)\s*(?:{NUMBER})?|"
        rf"(?:seri\s*no|document\s*no)(?:\s*/\s*(?:document\s*no|seri\s*no))?|"
        rf"(?:dip\.?\s*)?tesc(?:il)?\.?\s*(?:{NUMBER})?|(?:rapor\s*)?dogrulama\s*(?:kodu|no)|guid|"
        rf"passport(?:\s*{NUMBER})?|billing\s*(?:no|number)|bill\s*no|encounter(?:\s*(?:no|number))?|insurance\s*{NUMBER}|policy\s*{NUMBER}|claim\s*{NUMBER}"
    ),
    "ADDRESS": rf"{OWNER}(?:ev\s*)?(?:adres[i]?(?:\s*[-/]\s*telefon)?|ikametgah(?:\s*adresi)?|address|street\s*address|location|konum|city|sehir|state|eyalet|country|ulke|zip(?:\s*code)?|postal\s*code|posta\s*kodu|province|ilce)(?:\s*(?:adi|name|no))?",
    "PHONE": rf"{OWNER}(?:(?:cep|ev|is|irtibat|gsm)\s*)?(?:te[li]efon[u]?|tel\.?|gsm|phone|contact)(?:\s*{NUMBER})?|cep\s*(?:no|telefonu)?",
    "EMAIL": r"e\s*-?\s*pota(?:\s*adresi)?|e\s*-?\s*posta(?:\s*adresi)?|e\s*-?\s*mail|email",
    "NATIONALITY": r"uyruk|uyrugu|nationality",
    "MARITAL_STATUS": r"medeni\s*(?:hal[i]?|durum[u]?)|marital\s*status",
}
FIELD_LABEL = re.compile(
    r"(?<!\w)(?:" + "|".join(rf"(?P<{kind}>{pattern})" for kind, pattern in LABEL_SOURCES.items()) + r")(?!\w)",
    re.IGNORECASE,
)
DATE_VALUE = r"(?:\d{4}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{1,2}|\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:\d{4}|\d{2})|\d{1,2}\s+[a-z]+\s+\d{4})(?!\d)"
OCR_DATE_VALUE = r"(?:[\dOoIl|]{4}\s*[./-]\s*[\dOoIl|]{1,2}\s*[./-]\s*[\dOoIl|]{1,2}|[\dOoIl|]{1,2}\s*[./-]\s*[\dOoIl|]{1,2}\s*[./-]\s*(?:[\dOoIl|]{4}|[\dOoIl|]{2}))"
SEX_VALUE = r"(?:kadin|erkek|bayan|bay|female|male|kiz|cocuk|[ekfm])"
AGE_VALUE = r"\d{1,3}(?:\s*(?:yil|yas|years?[-\s]?old|year[-\s]?old|y|ay|gun|months?|days?))?(?:\s*\d{1,2}\s*(?:ay|gun|months?|days?))?"
VALUE_PATTERNS = {
    "PROVIDER": r"[a-z*][a-z*.'’ -]{0,80}[a-z*)]",
    "ORGANIZATION": r"[a-z0-9*][a-z0-9*&.,'’ /-]{1,120}[a-z0-9.)]",
    "PERSON": r"[a-z*][a-z*.'’ -]{0,80}[a-z*)]",
    "BIRTH_DATE": rf"(?:{DATE_VALUE}|{OCR_DATE_VALUE})",
    "BIRTH_PLACE": r"[a-z][a-z /'-]{1,70}",
    "SEX": SEX_VALUE,
    "AGE": AGE_VALUE,
    "DEMOGRAPHIC": rf"(?:{DATE_VALUE}|{SEX_VALUE}|{AGE_VALUE}|\d{{1,3}})(?:\s*[/,;-]\s*(?:{DATE_VALUE}|{SEX_VALUE}|{AGE_VALUE}|\d{{1,3}}))*",
    "TCKN": r"[\d*xX•OoDIl|SBZG][\d*xX•OoDIl|SBZG .-]{3,24}[\d*xX•OoDIl|SBZG]",
    "SSN": r"[\d*xX][\d*xX -]{3,20}[\d*xX]",
    "PATIENT_ID": r"[a-z0-9*][a-z0-9* ./_-]{0,90}",
    "IDENTIFIER": r"[a-z0-9*][a-z0-9* ./_-]{0,90}",
    "PHONE": r"\+?[\d(OoIl|][\dOoIl| ()./-]{5,30}",
    "EMAIL": OCR_EMAIL_LIKE.pattern,
    "ADDRESS": r"[^\n]{3,200}(?:\n[^\n]{2,200}){0,2}",
    "NATIONALITY": r"[a-z][a-z .'-]{0,49}",
    "MARITAL_STATUS": r"(?:evli|bekar|bosanmis|dul|married|single|divorced|widowed)",
}
VALUES = {kind: re.compile(pattern, re.IGNORECASE) for kind, pattern in VALUE_PATTERNS.items()}

# Structured values tolerate trailing dense-line material via prefix matching.
PREFIX_SEARCH = {"BIRTH_DATE", "TCKN", "SSN", "PATIENT_ID", "IDENTIFIER", "PHONE", "EMAIL", "AGE", "DEMOGRAPHIC"}

# Later entries win overlap only after higher priority is exhausted.
KIND_PRIORITY = {
    "MRZ": 94,
    "CREDIT_CARD": 93,
    "IBAN": 92,
    "EMAIL": 90, "TCKN": 90, "SSN": 85, "PHONE": 80, "PLATE": 78, "VIN": 78,
    "PROVIDER": 70, "PERSON": 70, "ORGANIZATION": 65, "ADDRESS": 65,
    "PATIENT_ID": 60, "IDENTIFIER": 60, "BIRTH_DATE": 60, "DEMOGRAPHIC": 55,
    "SSN_HEURISTIC": 50, "SEX": 40, "AGE": 35, "DATE": 20, "NATIONALITY": 30, "MARITAL_STATUS": 30,
    "CUSTOM": 95,
}

# Türkçe serbest cümlelerin PERSON/PROVIDER etiketine yutulmasını önleyen fiil/bağlaç koruması.
PERSON_CLAUSE_BLOCKERS = frozenset(
    {
        "gecen", "alerjisi", "yoktur", "vardir", "edildi", "goruldu", "nedeniyle",
        "olarak", "durumu", "iyidir", "icin", "olan", "ile", "bulundu", "izlendi",
        "onerildi", "uygulandi", "baslandi", "planlandi", "saptandi", "mevcut",
        "normal", "negatif", "pozitif", "sinirlar", "icinde", "ilaclara", "sikayeti",
        "muayenesinde", "tedavisi", "geldi", "gitti", "yapildi", "alindi", "verildi",
        "detay", "goruntule", "yazdir", "indir", "kapat", "duzenle",
        "okulu", "fakultesi", "bolumu", "mudurlugu", "baskanligi", "kurumu",
        "odasi", "sinifi", "subesi", "birimi", "universitesi", "enstitusu",
        "yuksekokulu", "ticaret", "sanayi", "bilgileri", "vardiya", "calisan",
        "tarihi", "numarasi", "adresi", "telefonu", "belirtilmemis", "yok", "var",
        "evet", "hayir", "tumu", "diger",
        "by", "of", "the", "from", "with", "until", "card", "republic",
    }
)

ADDRESS_PROSE_BLOCKERS = frozenset(
    {
        "uzerinden", "0zerinden", "saglayacak", "ulasabilecek", "ulasabilecekleri",
        "girmenizi", "sisteme", "sisterme", "sifreniz", "yapilacak", "yapilacaktir",
        "bulunmaktadir", "gerekmektedir", "hukumleri", "kanunu", "kapsaminda",
        "uyarinca", "duzenlenmistir", "alinmistir", "sozlesme", "isbu", "kvkk",
        "mersis", "vardiya", "calisan", "bilgileri", "ticaret", "ogrenci", "isletmede",
        "mesleki", "egitim", "yoktur", "vardir", "onerildi", "izlendi", "saptandi",
    }
)

ID_PROSE_BLOCKERS = frozenset(
    {
        "ve", "veya", "ile", "tarafindan", "hukumlerine", "vermek", "bilgi",
        "bolum", "programlarinda", "gorevlendirir", "lisans", "kapsaminda",
        "kazasina", "sorumlu", "ogrencinin", "isletmelere", "universitesi",
    }
)

# Yayılım (repeat_findings) sırasında tekil token olarak asla tohumlanmayacak yaygın kelimeler.
COMMON_SEED_STOPWORDS = frozenset(
    {
        "normal", "kontrol", "sonuc", "sonucu", "bulgular", "tedavi", "muayene",
        "raporu", "tarihi", "saati", "doktor", "hekim", "hastane", "klinik",
        "servis", "bolumu", "bilgi", "durumu", "genel", "sistem", "saglik",
        "merkezi", "ozel", "devlet", "pozitif", "negatif", "referans", "araligi",
        "yapildi", "edildi", "goruldu", "onerildi", "yoktur", "vardir", "alerjisi",
        "ilaclara", "iyidir", "olarak", "nedeniyle", "mevcut", "takip", "protokol",
    }
)

TITLE_NAME = re.compile(
    r"(?<![\w.])(?:op\.?\s*|uzm\.?\s*|doç\.?\s*|yrd\.?\s*doç\.?\s*|prof\.?\s*)?"
    r"(?:dr|prof|doktor|hekim|uzman)\.?\s+"
    r"(?P<name>[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]*(?:\s+[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]*){1,3})",
    re.UNICODE,
)
ORG_SUFFIX = re.compile(
    r"(?<!\w)(?:INC|LLC|LTD|CORP|HOSPITAL|CLINIC|CENTER|CENTRE|INSTITUTE|LABORATORY|UNIVERSITY|"
    r"HASTANES[İI]|TIP\s*MERKEZ[İI]|POL[İI]KL[İI]N[İI]Ğ[İI]|LABORATUVAR[I]?|MERKEZ[İI]|SİGORTA\s*A\.?\s*Ş\.?)(?!\w)",
    re.IGNORECASE,
)
ORG_CLINICAL_PREFIX_BLOCKERS = frozenset(
    {
        "SOLUNUM", "SINIR", "SANTRAL", "BEYIN", "KALP", "GORME", "ISITME", "KONUSMA",
        "DENGE", "KUSMA", "ACIL", "AGRI", "DIL", "UYKU", "HAREKET", "MOTOR", "DUYU",
    }
)
STREET_ADDRESS = re.compile(
    r"(?<!\w)\d{1,5}\s+(?:[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]*\s+){0,4}"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Court|Way|Place|Highway|Hwy|"
    r"Sokak|Sok|Cadde|Cad|Mahalle|Mah)(?!\w)",
    re.UNICODE,
)
CITY_STATE_ZIP = re.compile(
    r"(?<!\w)[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]+(?:\s+[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]+)*,\s+"
    r"(?:[A-Z]{2}|[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]+)\s+\d{5}(?:-\d{4})?(?!\d)",
    re.UNICODE,
)
TR_ADDRESS = re.compile(
    r"(?<!\w)(?:[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]+\s+){1,4}"
    r"(?:Mah(?:allesi|\.)?|Cad(?:desi|\.)?|Sok(?:ak|ağı|\.)?|Bulv(?:arı|\.)?|Blv\.?|Sitesi|Apt\.?|Apartmanı)"
    r"(?:[^\n\t]{0,80}(?:(?:No|Kat|Daire|D)\s*[:.]?\s*\d+[^\n\t]{0,40})?)?",
    re.UNICODE,
)
OCR_TCKN_LIKE = re.compile(r"(?<!\w)[1-9OIl|SBZG][\dOoDIl|İıSBZbG]{10}(?!\w)")


def label_kind(text: str) -> str | None:
    cleaned = normalize(text).strip(" \t\r\n:|-")
    if cleaned.casefold() in {"hekim", "doktor", "tabip"}:
        return "PROVIDER"
    match = FIELD_LABEL.fullmatch(cleaned)
    return match.lastgroup if match and match.lastgroup != "KEEP" else None


def _plausible_person_value(value: str) -> bool:
    """Etiket sonrası değerin gerçek bir kişi/doktor adı mı yoksa klinik cümle mi olduğunu denetler."""
    words = [w.strip(".,:;()'") for w in normalize(value).split() if w.strip(".,:;()'")]
    if not words or len(words) > 6:
        return False
    lowered = [w.casefold() for w in words]
    if any(w in PERSON_CLAUSE_BLOCKERS for w in lowered):
        return False
    # 4+ kelimede çoğu tamamen küçük harfliyse bu serbest cümledir
    if len(words) >= 4:
        raw_words = [w for w in value.split() if any(ch.isalpha() for ch in w)]
        lowercase_starts = sum(1 for w in raw_words if w[0].islower())
        if lowercase_starts >= 2:
            return False
    return True


def _plausible_id_value(value: str) -> bool:
    """PATIENT_ID / IDENTIFIER değerinin gerçek bir numara/kod mu yoksa düz cümle mi olduğunu denetler."""
    words = [w for w in normalize(value).split() if w]
    if not words or len(words) > 4:
        return False
    # Gerçek bir kimlik/protokol/seri/vergi/öğrenci numarası en az 1 rakam veya maske '*' içerir
    if not any(ch.isdigit() or ch == "*" for ch in value):
        return False
    # "43 12" gibi parçalı kısa 2+2 rakam gürültülerini ele; gerçek ID'ler en az 5 karakter (veya maskeli) olur
    compact = re.sub(r"[\s./_-]+", "", value)
    if "*" not in compact and len(compact) < 5:
        return False
    if any(w.strip(".,:;()").casefold() in ID_PROSE_BLOCKERS for w in words):
        return False
    return True


def _plausible_address_value(value: str) -> bool:
    """ADDRESS etiket değerinin boş kutu taşması (form başlığı) veya düz cümle olmamasını denetler."""
    folded = normalize(value).casefold()
    words = [w.strip(".,:;()\"'/-") for w in folded.split() if w.strip(".,:;()\"'/-")]
    if not words:
        return False
    has_addr_cue = bool(
        re.search(
            r"\b(?:mah(?:alle|allesi)?|cad(?:de|desi)?|sok(?:ak|agi)?|bulv(?:ar|ari)?|blv|"
            r"apt|apartman[i]?|sitesi|posta\s*kodu|koyu|street|ave|road|blvd)\b"
            r"|\b(?:no|kat|daire)\s*[:.]?\s*\d",
            folded,
        )
        or re.search(r"\b\d{5}\b", folded)
        or "/" in value
    )
    if not has_addr_cue:
        # Adres göstergesi yoksa ve başka bir form başlığı / düz cümle fiili içeriyorsa ele
        if any(w in ADDRESS_PROSE_BLOCKERS for w in words):
            return False
        # Adres göstergesi olmayan 12+ kelimelik uzun metin bloğu düz paragraftır
        if len(words) >= 12:
            return False
        # İlk satırın kendisi başka bir etiket/başlık gibi ("MERSİS No", "Ticaret") ise boş adres taşmasıdır
        first_line = value.splitlines()[0].strip()
        if label_kind(first_line) is not None:
            return False
    return True


def _plausible_org_value(value: str) -> bool:
    """ORGANIZATION etiket değerinin küçük harfli düz Türkçe cümle olmamasını denetler."""
    words = [w.strip(".,:;()'") for w in value.split() if w.strip(".,:;()'")]
    if not words:
        return False
    if not any(w[0].isupper() or w[0].isdigit() for w in words):
        return False
    lowered = [normalize(w).casefold() for w in words]
    if any(w in ID_PROSE_BLOCKERS for w in lowered):
        return False
    return True


def _prefix_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    candidate = normalize(text[start:end])
    pattern = VALUES[kind]
    for cut in range(len(candidate), 0, -1):
        piece = candidate[:cut].rstrip(" \t:|-,")
        if not piece:
            break
        if pattern.fullmatch(piece):
            raw_piece = text[start : start + len(piece)]
            if kind in {"PATIENT_ID", "IDENTIFIER"} and not _plausible_id_value(raw_piece):
                continue
            return Finding(
                start,
                start + len(piece),
                kind,
                raw_piece,
                confidence=0.90,
                source="label",
                rule_id=f"label_prefix_{kind.lower()}",
            )
    return None


def labelled_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    while start < end and (text[start].isspace() or text[start] in ":：|-"):
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] in "|/"):
        end -= 1
    if kind == "KEEP" or end <= start or text[start] == "[":
        return None
    raw_value = text[start:end]
    if kind in {"PERSON", "PROVIDER"} and not _plausible_person_value(raw_value):
        return None
    if kind == "ORGANIZATION" and not _plausible_org_value(raw_value):
        return None
    if kind == "ADDRESS" and not _plausible_address_value(raw_value):
        return None
    if kind in {"PATIENT_ID", "IDENTIFIER"} and not _plausible_id_value(raw_value):
        if kind in PREFIX_SEARCH:
            return _prefix_value(kind, text, start, end)
        return None
    if VALUES[kind].fullmatch(normalize(raw_value)):
        return Finding(
            start,
            end,
            kind,
            raw_value,
            confidence=0.94,
            source="label",
            rule_id=f"label_{kind.lower()}",
        )
    if kind in PREFIX_SEARCH:
        return _prefix_value(kind, text, start, end)
    return None


def _labelled_findings(text: str) -> list[Finding]:
    norm_text = normalize(text)
    labels = list(FIELD_LABEL.finditer(norm_text))
    findings = []
    # Serbest metinde sık geçen tek kelimelik etiketler yalnızca form ayracıyla (: | \t \n) tetiklenir
    bare_form_only = frozenset(
        {
            "ad", "adi", "soyad", "soyadi", "name", "konum", "location",
            "birim", "kurum", "hastane", "klinik", "laboratuvar",
            "hastanin adi", "hasta adi", "adres", "adresi", "ikametgah",
            "sehir", "ilce", "ulke", "city", "state", "country", "province",
            "telefon", "tel", "yas", "cinsiyet",
        }
    )
    for index, label in enumerate(labels):
        kind = label.lastgroup
        if kind == "KEEP":
            continue
        stop = labels[index + 1].start() if index + 1 < len(labels) else len(text)
        start = label.end()
        matched_label = label.group().strip().casefold()
        sep_slice = norm_text[start:stop]
        if matched_label in bare_form_only:
            if not re.match(r"[ \t]*[:|\t\r\n]", sep_slice):
                continue

        # At most one next line for a detached value. Never cross an empty line/page.
        separator = re.match(r"[ \t:|-]*(?:\r?\n[ \t:|-]*)?", sep_slice)
        start += separator.end()
        chunk = text[start:stop]
        delimiter = r"\n\s*\n|[\t|]" if kind == "ADDRESS" else r"[\r\n\t|]"
        boundary = re.search(delimiter, chunk)
        end = start + (boundary.start() if boundary else len(chunk))
        if kind == "ADDRESS":
            # Adres devam satırları yeni bir "BAŞLIK : ..." klinik/idari alanına veya
            # hukuki/klinik düz cümle paragrafına rastlayınca durmalı
            # (No:, Kat:, Daire:, Blok:, Apt: gibi adres alt etiketleri hariç).
            addr_lines = text[start:end].splitlines(keepends=True)[:3]
            kept_len = 0
            for line_idx, raw_line in enumerate(addr_lines):
                if line_idx > 0:
                    norm_line = normalize(raw_line)
                    heading_m = re.match(r"^\s*([A-Za-z][A-Za-z\s/-]{2,35})\s*:", norm_line)
                    if heading_m:
                        hkey = heading_m.group(1).strip().casefold()
                        last_word = hkey.split()[-1] if hkey.split() else ""
                        is_addr_subkey = (
                            last_word in {"no", "kat", "daire", "d", "blok", "apt", "apartman", "kodu"}
                            or any(kw in hkey for kw in ("mah", "cad", "sok", "bulv", "blv", "adres"))
                        )
                        if not is_addr_subkey:
                            break
                    # Düz cümle / mevzuat / klinik paragraf satırını adresin devamı sanma
                    folded_line = norm_line.strip().casefold()
                    line_words = [w.strip(".,:;()'") for w in folded_line.split() if w.strip(".,:;()'")]
                    has_addr_cue = any(
                        kw in folded_line
                        for kw in ("mah", "cad", "sok", "bulv", "blv", "no:", "no ", "kat", "daire", "apt", "sitesi", "posta", "/")
                    )
                    looks_like_prose = (
                        not has_addr_cue
                        and (
                            (len(line_words) >= 5 and norm_line.strip().endswith("."))
                            or any(
                                w in {
                                    "kanunu", "hukumleri", "kapsaminda", "uyarinca", "duzenlenmistir",
                                    "alinmistir", "sozlesme", "isbu", "kvkk", "kurumu", "yoktur",
                                    "vardir", "onerildi", "izlendi", "saptandi", "edildi",
                                }
                                for w in line_words
                            )
                        )
                    )
                    if looks_like_prose:
                        break
                kept_len += len(raw_line)
            end = min(end, start + kept_len)
        found = labelled_value(kind, text, start, end)
        if found:
            findings.append(found)
    return findings


def distinctive_value(item: Finding) -> bool:
    if item.kind in {"EMAIL", "PHONE", "TCKN", "SSN", "IBAN", "CREDIT_CARD", "PLATE", "VIN", "CUSTOM"}:
        return len(item.value.strip()) >= 6
    if item.kind == "PERSON":
        return len(item.value.split()) >= 2 or len(item.value.strip()) >= 4
    if item.kind in {"PATIENT_ID", "IDENTIFIER"}:
        return len(item.value.strip()) >= 6 and any(char.isdigit() for char in item.value)
    return False


def valid_tckn(value: str) -> bool:
    if len(value) != 11 or not value.isdigit() or value[0] == "0":
        return False
    digits = [int(char) for char in value]
    tenth = (7 * sum(digits[0:9:2]) - sum(digits[1:8:2])) % 10
    return digits[9] == tenth and digits[10] == sum(digits[:10]) % 10


def valid_tr_iban(value: str) -> bool:
    compact = re.sub(r"[\s-]+", "", value).upper()
    if len(compact) != 26 or not compact.startswith("TR") or not compact[2:].isdigit():
        return False
    rearranged = compact[4:] + compact[:4]
    numeric = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    return int(numeric) % 97 == 1


def valid_luhn_card(value: str) -> bool:
    """Bilinen kart BIN önekleri (Visa/MC/Amex/Troy/Discover) + Luhn kontrol basamağı doğrulaması."""
    digits = re.sub(r"[\s-]+", "", value)
    if not digits.isdigit() or not (15 <= len(digits) <= 16):
        return False
    if len(set(digits)) == 1:
        return False
    # Bilinen ödeme ağı önekleri (rastgele 16 haneli protokol/barkod numaralarını dışlar)
    valid_prefix = (
        digits.startswith("4")
        or digits.startswith("9792")  # Troy
        or digits.startswith(("34", "37", "6011", "65"))
        or (51 <= int(digits[:2]) <= 55)
        or (2221 <= int(digits[:4]) <= 2720)
    )
    if not valid_prefix:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def valid_vkn(value: str) -> bool:
    """GİB 10 haneli Türkiye Vergi Kimlik Numarası (VKN) kontrol basamağı doğrulaması."""
    digits = re.sub(r"\s+", "", value)
    if len(digits) != 10 or not digits.isdigit():
        return False
    total = 0
    for i in range(9):
        v1 = (int(digits[i]) + 9 - i) % 10
        v2 = (v1 * (2 ** (9 - i))) % 9
        if v1 != 0 and v2 == 0:
            v2 = 9
        total += v2
    expected = (10 - (total % 10)) % 10
    return int(digits[9]) == expected


def find_leftover_matches(output_text: str, findings: list[Finding]) -> list[Finding]:
    """Çıktıda kalmış olabilecek ayırt edici PII değerlerini yeniden konumlandırır (PDF ve görüntü ortak)."""
    norm_out = normalize(output_text)
    leftovers: list[Finding] = []
    seen_values: set[str] = set()
    for item in findings:
        if not distinctive_value(item):
            continue
        parts = normalize(item.value).split()
        if not parts:
            continue
        key = " ".join(parts).casefold()
        if key in seen_values:
            continue
        seen_values.add(key)
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(p) for p in parts) + r"(?!\w)", re.IGNORECASE)
        for m in pattern.finditer(norm_out):
            leftovers.append(Finding(m.start(), m.end(), item.kind, output_text[m.start() : m.end()], source="verify_heal"))
    return leftovers


def _matches(
    pattern: re.Pattern[str],
    text: str,
    kind: str,
    confidence: float = 0.90,
    source: str = "regex",
    rule_id: str = "",
) -> list[Finding]:
    return [
        Finding(match.start(), match.end(), kind, match.group(), confidence=confidence, source=source, rule_id=rule_id)
        for match in pattern.finditer(text)
    ]


def _ocr_fuzzy_tckn_findings(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in OCR_TCKN_LIKE.finditer(text):
        raw = match.group()
        if raw.isdigit():
            continue
        repaired = raw.translate(LOOKALIKE_DIGITS)
        if valid_tckn(repaired):
            findings.append(
                Finding(
                    match.start(),
                    match.end(),
                    "TCKN",
                    raw,
                    confidence=0.78,
                    source="ocr_fuzzy",
                    rule_id="tckn_ocr_fuzzy",
                )
            )
    return findings


def _ocr_fuzzy_iban_findings(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in OCR_TR_IBAN_LIKE.finditer(text):
        raw = match.group()
        compact = re.sub(r"[\s-]+", "", raw)
        if compact[2:].isdigit():
            continue
        repaired = "TR" + compact[2:].translate(LOOKALIKE_DIGITS)
        if valid_tr_iban(repaired):
            findings.append(
                Finding(
                    match.start(),
                    match.end(),
                    "IBAN",
                    raw,
                    confidence=0.86,
                    source="ocr_fuzzy",
                    rule_id="iban_ocr_fuzzy",
                )
            )
    return findings


def _ocr_fuzzy_phone_findings(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in OCR_PHONE_LIKE.finditer(text):
        raw = match.group()
        # Saf rakam telefonlar zaten PHONE regex'i ile yakalanır
        if not any(ch.isalpha() or ch == "|" for ch in raw):
            continue
        # En az 6 gerçek rakam içersin ki düz kelimeler yanlış eşleşmesin
        if sum(1 for ch in raw if ch.isdigit()) < 6:
            continue
        repaired = raw.translate(LOOKALIKE_DIGITS)
        if PHONE.fullmatch(repaired):
            findings.append(
                Finding(
                    match.start(),
                    match.end(),
                    "PHONE",
                    raw,
                    confidence=0.76,
                    source="ocr_fuzzy",
                    rule_id="phone_ocr_fuzzy",
                )
            )
    return findings


def _ocr_fuzzy_email_findings(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in OCR_EMAIL_LIKE.finditer(text):
        raw = match.group()
        if EMAIL.fullmatch(raw):
            continue
        repaired = re.sub(r"\s+", "", raw).replace(",", ".")
        if EMAIL.fullmatch(repaired):
            findings.append(
                Finding(
                    match.start(),
                    match.end(),
                    "EMAIL",
                    raw,
                    confidence=0.84,
                    source="ocr_fuzzy",
                    rule_id="email_ocr_fuzzy",
                )
            )
    return findings


def _heuristic_findings(text: str) -> list[Finding]:
    """Offline, dependency-free free-text person/organization candidates."""
    findings: list[Finding] = []
    for match in TITLE_NAME.finditer(text):
        start, end = match.span("name")
        findings.append(
            Finding(start, end, "PROVIDER", text[start:end], confidence=0.86, source="heuristic", rule_id="title_name")
        )
    for match in ORG_SUFFIX.finditer(text):
        start, end = match.start(), match.end()
        newline_hops = 0
        for _ in range(7):
            head = re.search(r"([A-ZÇĞİÖŞÜ][\wçğıöşü&.,'’/-]*)(\s*)$", text[:start])
            if not head:
                break
            word, gap = head.group(1), head.group(2)
            if any(ch.isdigit() for ch in word) or label_kind(word) is not None:
                break
            if "\n" in gap:
                # Önceki satır cümle/alan sonu noktalama (., !, ?, :, ;) ile bitiyorsa satır atlama
                if newline_hops >= 1 or gap.count("\n") > 1 or word.endswith((".", "!", "?", ":", ";")):
                    break
                newline_hops += 1
            elif gap.count(" ") > 1:
                break
            start = head.start()
        candidate = text[start:end]
        tokens = candidate.split()
        if len(tokens) >= 2:
            norm_upper_tokens = {normalize(t).upper() for t in tokens[:-1]}
            # "SOLUNUM MERKEZİ", "SANTRAL SİNİR SİSTEMİ MERKEZİ" gibi anatomik/klinik ifadeleri koru
            if normalize(match.group()).upper().startswith("MERKEZ") and (norm_upper_tokens & ORG_CLINICAL_PREFIX_BLOCKERS):
                continue
            # "ACİL TIP POLİKLİNİĞİ" gibi özel kurum adı içermeyen çıplak branş polikliniklerini koru
            if normalize(match.group()).upper().startswith("POLIKLINI"):
                prefix_folded = " ".join(normalize(t).casefold() for t in tokens[:-1])
                if prefix_folded in {"acil", "acil tip", "dahiliye", "kbb", "goz", "ortopedi", "kardiyoloji", "noroloji", "psikiyatri", "cildiye", "dermatoloji", "uroloji", "genel cerrahi", "cocuk", "kadin dogum"}:
                    continue
            findings.append(
                Finding(start, end, "ORGANIZATION", candidate, confidence=0.82, source="heuristic", rule_id="org_suffix")
            )
    for pattern, rule_id in (
        (STREET_ADDRESS, "street_address"),
        (CITY_STATE_ZIP, "city_state_zip"),
        (TR_ADDRESS, "tr_address"),
    ):
        for match in pattern.finditer(text):
            findings.append(
                Finding(match.start(), match.end(), "ADDRESS", match.group(), confidence=0.80, source="heuristic", rule_id=rule_id)
            )
    return findings


SOURCE_TIER = {
    "checksum": 2,
    "label": 2,
    "spatial_kv": 2,
    "regex": 2,
    "ocr_fuzzy": 2,
    "heuristic": 1,
    "gazetteer": 1,
    "ner": 1,
    "rule": 1,
    "repeat": 0,
}


def _policy_merge(findings: list[Finding]) -> list[Finding]:
    chosen: list[Finding] = []
    ranked = sorted(
        findings,
        key=lambda item: (
            -SOURCE_TIER.get(item.source, 1),
            -KIND_PRIORITY.get(item.kind, 10),
            -(item.end - item.start),
            -item.confidence,
            item.start,
        ),
    )
    for item in ranked:
        if not any(item.start < other.end and other.start < item.end for other in chosen):
            chosen.append(item)
    return sorted(chosen, key=lambda item: item.start)


def repeat_findings(
    text: str,
    findings: list[Finding],
    extra_seeds: list[Finding] | None = None,
) -> list[Finding]:
    """Bilinen tam ad/kurum/kimlikleri belge genelinde (Türkçe çekim ekleri dahil) yayar.

    - Tam ad ve kurumlarda Türkçe iyelik/hal ekleri (`Ahmet Yılmaza`, `Ahmet Yılmaz'ın`)
      kesme işareti OCR'da düşse bile yakalanır.
    - Tekil token yayılımı yalnızca yüksek güvenli (`>= 0.78`) ve genel/tıbbi sözlükte
      olmayan uzun soyad/ad token'ları için çalışır (anti-cascade kilidi).
    """
    all_seeds = list(findings) + (list(extra_seeds) if extra_seeds else [])
    known_full: dict[tuple[str, str], float] = {}
    known_tokens: dict[tuple[str, str], float] = {}

    for item in all_seeds:
        value = item.value.strip()
        if not value:
            continue
        if item.kind in {"PERSON", "PROVIDER"}:
            if len(value.split()) >= 2 or len(value) >= 4:
                key = (item.kind, value)
                known_full[key] = max(known_full.get(key, 0.0), item.confidence)
            # Anti-cascade: yalnızca yüksek güvenli bulgulardan tekil token tohumla
            if item.confidence >= 0.78:
                for token in normalize(value).split():
                    clean_tok = token.strip(".,:;()'\"-")
                    if len(clean_tok) >= 6 and clean_tok.casefold() not in COMMON_SEED_STOPWORDS:
                        tkey = (item.kind, clean_tok)
                        known_tokens[tkey] = max(known_tokens.get(tkey, 0.0), item.confidence)
        elif item.kind == "ORGANIZATION" and len(value.split()) >= 2:
            key = (item.kind, value)
            known_full[key] = max(known_full.get(key, 0.0), item.confidence)
        elif item.kind in {"TCKN", "SSN", "IBAN", "PATIENT_ID", "IDENTIFIER"} and len(value) >= 6 and any(char.isdigit() for char in value):
            key = (item.kind, value)
            known_full[key] = max(known_full.get(key, 0.0), item.confidence)

    normalized = normalize(text)
    extended = list(findings)

    # Türkçe çekim eki sonu: kesme işaretli veya bitişik 1-5 harfli ek (ör. 'a, 'ın, in, dan, ye)
    tr_suffix = r"(?:'[a-z]{1,5}|(?:in|un|nin|nun|ya|ye|yi|yu|da|de|ta|te|dan|den|tan|ten|la|le|a|e|i|u))?"

    for (kind, value), orig_conf in known_full.items():
        parts = normalize(value).split()
        if not parts:
            continue
        suffix = tr_suffix if kind in {"PERSON", "PROVIDER", "ORGANIZATION"} else ""
        pattern = re.compile(
            r"(?<!\w)" + r"\s+".join(re.escape(part) for part in parts) + suffix + r"(?!\w)",
            re.IGNORECASE,
        )
        conf = round(min(0.95, max(0.75, orig_conf)), 2)
        for match in pattern.finditer(normalized):
            extended.append(
                Finding(
                    match.start(),
                    match.end(),
                    kind,
                    text[match.start() : match.end()],
                    confidence=conf,
                    source="repeat",
                    rule_id="repeat_full",
                )
            )
    for (kind, token), orig_conf in known_tokens.items():
        # Tekil token yalnızca baş harfi büyük / tamamı büyükse eşleşsin (cins isim koruması)
        pattern = re.compile(r"(?<!\w)" + re.escape(token) + tr_suffix + r"(?!\w)")
        conf = round(min(0.78, max(0.62, orig_conf * 0.8)), 2)
        for match in pattern.finditer(normalized):
            extended.append(
                Finding(
                    match.start(),
                    match.end(),
                    kind,
                    text[match.start() : match.end()],
                    confidence=conf,
                    source="repeat",
                    rule_id="repeat_token",
                )
            )
    return _policy_merge(extended)


def detect(text: str, policy: MaskPolicy | None = None) -> list[Finding]:
    active_policy = policy or MaskPolicy()
    findings = _labelled_findings(text) + _matches(EMAIL, text, "EMAIL", confidence=0.97, rule_id="email")
    findings += _matches(MRZ_LINE, text, "MRZ", confidence=0.98, rule_id="icao_mrz")
    findings += _matches(TR_ID_SERIAL, text, "IDENTIFIER", confidence=0.94, rule_id="tr_id_serial")
    findings += [
        Finding(match.start(), match.end(), "TCKN", match.group(), confidence=0.98, source="checksum", rule_id="tckn_checksum")
        for match in TCKN.finditer(text)
        if valid_tckn(match.group())
    ]
    findings += [
        Finding(match.start(), match.end(), "IBAN", match.group(), confidence=0.98, source="checksum", rule_id="tr_iban_checksum")
        for match in TR_IBAN.finditer(text)
        if valid_tr_iban(match.group())
    ]
    findings += [
        Finding(match.start(), match.end(), "CREDIT_CARD", match.group(), confidence=0.96, source="checksum", rule_id="credit_card_luhn")
        for match in CREDIT_CARD.finditer(text)
        if valid_luhn_card(match.group())
    ]
    findings += [
        Finding(match.start(), match.end(), "PLATE", match.group(), confidence=0.90, source="regex", rule_id="tr_plate")
        for match in TR_PLATE.finditer(text)
        if match.group().split()[1] not in PLATE_UNIT_BLOCKERS
    ]
    findings += [
        Finding(match.start(), match.end(), "VIN", match.group(), confidence=0.90, source="regex", rule_id="vehicle_vin")
        for match in VEHICLE_VIN.finditer(text)
    ]
    # Kuruma özel zorunlu maskeleme listesi (Denylist)
    for term in active_policy.denylist:
        pattern = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(text):
            findings.append(
                Finding(match.start(), match.end(), "CUSTOM", match.group(), confidence=0.99, source="regex", rule_id="policy_denylist")
            )
    if active_policy.ocr_fuzzy:
        findings += _ocr_fuzzy_tckn_findings(text)
        findings += _ocr_fuzzy_iban_findings(text)
        findings += _ocr_fuzzy_phone_findings(text)
        findings += _ocr_fuzzy_email_findings(text)
    findings += _matches(SSN, text, "SSN", confidence=0.90, rule_id="ssn")
    findings += _matches(HOSPITAL_ID, text, "IDENTIFIER", confidence=0.91, rule_id="hospital_id")
    findings += _matches(DOCTOR_ID, text, "IDENTIFIER", confidence=0.91, rule_id="doctor_id")
    findings += _matches(NARRATIVE_AGE, text, "AGE", confidence=0.86, rule_id="narrative_age")
    findings += _matches(TR_NARRATIVE_AGE, text, "AGE", confidence=0.86, rule_id="tr_narrative_age")
    if MASK_ALL_DATES or active_policy.effective_mask_all_dates:
        findings += _matches(DATE_LIKE, text, "DATE", confidence=0.85, rule_id="date_like")
    findings += _heuristic_findings(text)

    from .names import find_caps_names, find_names

    findings += find_names(text)
    findings += find_caps_names(text)

    clinical_spans: list[tuple[int, int, str, float]] = []
    if active_policy.use_ner:
        from . import ner

        ner_res = ner.detect_ner(text)
        findings += ner_res.findings
        clinical_spans = ner_res.clinical_spans

    # A labelled ID may look like a phone number; its explicit field wins.
    # Ayrıca "251011.2026" gibi yıl noktasıyla biten bozuk OCR tarihlerini telefon sanma.
    findings += [
        item
        for item in _matches(PHONE, text, "PHONE", confidence=0.88, rule_id="phone")
        if not re.fullmatch(r"\d{5,8}\.(?:19|20)\d{2}", item.value.strip())
        and not any(item.start < other.end and other.start < item.end for other in findings)
    ]

    from .scoring import calibrate_findings

    calibrated = calibrate_findings(text, findings, clinical_spans)
    merged = repeat_findings(text, _policy_merge(calibrated))
    if active_policy.exclude_kinds:
        merged = [item for item in merged if item.kind not in active_policy.exclude_kinds]
    if active_policy.allowlist:
        allowed_folded = [normalize(term).casefold() for term in active_policy.allowlist if term.strip()]
        merged = [
            item
            for item in merged
            if not any(
                allow in normalize(item.value).casefold() or normalize(item.value).casefold() in allow
                for allow in allowed_folded
            )
        ]
    if active_policy.min_confidence > 0:
        merged = [item for item in merged if item.confidence >= active_policy.min_confidence]
    return merged


def mask_text(
    text: str,
    findings: list[Finding] | None = None,
    policy: MaskPolicy | None = None,
) -> str:
    active_policy = policy or MaskPolicy()
    items = findings if findings is not None else detect(text, policy=active_policy)
    masked = text
    for item in reversed(items):
        if active_policy.mode == "pseudonymize":
            replacement = pseudonym_token(item.kind, item.value, active_policy.effective_salt)
        else:
            replacement = f"[{item.kind}]"
        masked = masked[: item.start] + replacement + masked[item.end :]
    return masked


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def report(format_name: str, source: Path, output: Path, findings: list[Finding]) -> dict[str, object]:
    counts = Counter(item.kind for item in findings)
    detectors = Counter(item.source or "rule" for item in findings)
    audit_events = [
        {
            "kind": item.kind,
            "confidence": round(item.confidence, 2),
            "band": confidence_band(item.confidence),
            "source": item.source,
            "rule_id": item.rule_id,
        }
        for item in findings
    ]
    return {
        "format": format_name,
        "input_sha256": fingerprint(source),
        "output_sha256": fingerprint(output),
        "redacted": len(findings),
        "counts": dict(sorted(counts.items())),
        "detector_sources": dict(sorted(detectors.items())),
        "audit_events": audit_events,
        "manual_review_required": True,
    }
