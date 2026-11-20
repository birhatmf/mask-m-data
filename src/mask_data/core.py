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
    mode: str = "redact"  # "redact" | "pseudonymize"
    pseudonym_salt: str = ""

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
TCKN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
PHONE = re.compile(
    r"(?<![\w.])(?:(?:\+?90[ ().-]*)?0?[ (]*[23458]\d{2}[ ).-]*\d{3}[ .-]*\d{2}[ .-]*\d{2}|444[ .-]?\d{2}[ .-]?\d{2})(?!\w)"
)
# Standalone identifiers and narrative ages that appear without a field label.
HOSPITAL_ID = re.compile(r"(?<!\w)(?:HOSP\d{5,}|MRN\d{4,}|BILL\d{4,}|LNI\d{8,})(?!\w)", re.IGNORECASE)
DOCTOR_ID = re.compile(r"(?<!\w)DR\d{3,}[A-Z]?(?!\w)")
NARRATIVE_AGE = re.compile(r"(?<!\d)\d{1,3}-year-old(?!\w)", re.IGNORECASE)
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
OWNER = r"(?:(?:hasta(?:nin)?|sigortali(?:nin)?|alici|verici|donor)\s+)?"
NAME = r"(?:ad[i]?\s*(?:[/,;-]|ve)?\s*soyad[i]?|isim\s*[/,;-]?\s*soyisim|adi|soyadi|ad|soyad|name)"
BIRTH = r"(?:dogum\s*(?:tarihi|tar\.?)|dog\.\s*tar\.?|d\.\s*(?:tarihi|t\.?)|date\s*of\s*birth|dob)"
SEX = r"(?:cinsiyet[i]?|gender|sex)"
AGE = r"(?:yas[i]?|age)"
DEMOGRAPHIC = rf"(?:{BIRTH}|{SEX}|{AGE})"
ID_PREFIX = r"(?:hasta|protokol|dosya|islem|muracaat|basvuru|kabul|tetkik|barkod|barkot|rapor|numune|ornek|biyopsi|sitoloji|erisim|accession|takip|provizyon|arsiv|kayit|istem)"

# Clinical/administrative headings that stay intact but terminate a preceding value.
BOUNDARY = (
    r"tetkiki?\s*isteyen|raporu\s*onaylayan|laboratuvar\s*ruhsat\s*no|"
    r"(?:tetkik|numune|ornek|uzman|test)\s*(?:istem|alma|alim|kabul|onay)\s*(?:tarih[i]?|zamani)(?:\s*/\s*saat)?|"
    r"(?:rapor|analiz|muayene|yatis|cikis|tani|tani|yazdirma|onay)\s*tarih[i]?|"
    r"(?:numune|ornek|doku)\s*(?:turu|adi)|(?:isteyen|gonderen)\s*(?:servis|klinik)|"
    r"(?:on\s*)?tani|tanisi?|bulgular|klinik\s*(?:bilgi|oyku|tani)|sonuc(?:lar[i]?)?|"
    r"referans(?:\s*araligi)?|tahlil|tetkik\s*adi|birim[i]?|tarih|saat|"
    r"aciklama|yontem|endikasyon|kan\s*grubu|sayfa|web\s*adresi|"
    r"diagnosis|findings|impression|medications?|reference(?:\s*range)?|"
    r"procedure|specimen|method|indication|blood\s*type"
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
    "PERSON": rf"{OWNER}{NAME}|(?:anne|baba|refakatci|hasta\s*yakini)\s*(?:{NAME})|patient\s*name|full\s*name",
    "DEMOGRAPHIC": rf"{OWNER}{DEMOGRAPHIC}(?:\s*[/,;-]\s*{DEMOGRAPHIC})+",
    "BIRTH_DATE": rf"{OWNER}{BIRTH}",
    "BIRTH_PLACE": rf"{OWNER}(?:dogum\s*yeri|place\s*of\s*birth)",
    "SEX": rf"{OWNER}{SEX}",
    "AGE": rf"{OWNER}{AGE}",
    "TCKN": rf"{OWNER}(?:t\.?\s*c\.?\s*(?:kimlik\s*)?(?:{NUMBER})?|tckn|kimlik\s*{NUMBER}|national\s*id)",
    "SSN": r"(?:social\s*security(?:\s*(?:number|no))?|ssn)",
    "PATIENT_ID": rf"{OWNER}(?:(?:hucre|serum)\s+)?{ID_PREFIX}(?:\s*/\s*{ID_PREFIX})*\s*{NUMBER}|patient\s*id|accession\s*number|medical\s*record(?:\s*(?:number|no))?|mrn",
    "IDENTIFIER": rf"(?:yabanci\s*kimlik|pasaport|sgk\s*(?:sicil)?|sigorta\s+{NUMBER}|yupass|medula)\s*(?:{NUMBER})?|(?:dip\.?\s*)?tesc(?:il)?\.?\s*(?:{NUMBER})?|(?:rapor\s*)?dogrulama\s*(?:kodu|no)|guid|passport(?:\s*{NUMBER})?|billing\s*(?:no|number)|bill\s*no|encounter(?:\s*(?:no|number))?|insurance(?:\s*{NUMBER})?",
    "ADDRESS": rf"{OWNER}(?:ev\s*)?(?:adres[i]?(?:\s*[-/]\s*telefon)?|ikametgah(?:\s*adresi)?|address|street\s*address|location|konum|city|sehir|state|eyalet|country|ulke|zip(?:\s*code)?|postal\s*code|posta\s*kodu|province|ilce)(?:\s*(?:adi|name|no))?",
    "PHONE": rf"{OWNER}(?:(?:cep|ev|is|irtibat|gsm)\s*)?(?:telefon[u]?|tel\.?|gsm|phone|contact)(?:\s*{NUMBER})?|cep\s*(?:no|telefonu)?",
    "EMAIL": r"e\s*-?\s*pota(?:\s*adresi)?|e\s*-?\s*mail|email",
    "NATIONALITY": r"uyruk|uyrugu|nationality",
    "MARITAL_STATUS": r"medeni\s*(?:hal[i]?|durum[u]?)|marital\s*status",
}
FIELD_LABEL = re.compile(
    r"(?<!\w)(?:" + "|".join(rf"(?P<{kind}>{pattern})" for kind, pattern in LABEL_SOURCES.items()) + r")(?!\w)",
    re.IGNORECASE,
)
DATE_VALUE = r"(?:\d{4}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{1,2}|\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:\d{4}|\d{2})|\d{1,2}\s+[a-z]+\s+\d{4})(?!\d)"
SEX_VALUE = r"(?:kadin|erkek|bayan|bay|female|male|kiz|cocuk|[ekfm])"
AGE_VALUE = r"\d{1,3}(?:\s*(?:yil|yas|years?[-\s]?old|year[-\s]?old|y|ay|gun|months?|days?))?(?:\s*\d{1,2}\s*(?:ay|gun|months?|days?))?"
VALUE_PATTERNS = {
    "PROVIDER": r"[a-z*][a-z*.'’ -]{0,158}[a-z*)]",
    "ORGANIZATION": r"[a-z0-9*][a-z0-9*&.,'’ /-]{1,158}[a-z0-9.)]",
    "PERSON": r"[a-z*][a-z*.'’ -]{0,158}[a-z*)]",
    "BIRTH_DATE": DATE_VALUE,
    "BIRTH_PLACE": r"[a-z][a-z /'-]{1,99}",
    "SEX": SEX_VALUE,
    "AGE": AGE_VALUE,
    "DEMOGRAPHIC": rf"(?:{DATE_VALUE}|{SEX_VALUE}|{AGE_VALUE}|\d{{1,3}})(?:\s*[/,;-]\s*(?:{DATE_VALUE}|{SEX_VALUE}|{AGE_VALUE}|\d{{1,3}}))*",
    "TCKN": r"[\d*xX•][\d*xX• .-]{3,24}[\d*xX•]",
    "SSN": r"[\d*xX][\d*xX -]{3,20}[\d*xX]",
    "PATIENT_ID": r"[a-z0-9*][a-z0-9* ./_-]{0,119}",
    "IDENTIFIER": r"[a-z0-9*][a-z0-9* ./_-]{0,119}",
    "PHONE": r"\+?[\d(][\d ()./-]{5,30}",
    "EMAIL": EMAIL.pattern,
    "ADDRESS": r"[^\n]{3,200}(?:\n[^\n]{2,200}){0,2}",
    "NATIONALITY": r"[a-z][a-z .'-]{0,49}",
    "MARITAL_STATUS": r"(?:evli|bekar|bosanmis|dul|married|single|divorced|widowed)",
}
VALUES = {kind: re.compile(pattern, re.IGNORECASE) for kind, pattern in VALUE_PATTERNS.items()}

# Structured values tolerate trailing dense-line material via prefix matching.
PREFIX_SEARCH = {"BIRTH_DATE", "TCKN", "SSN", "PATIENT_ID", "IDENTIFIER", "PHONE", "EMAIL", "AGE", "DEMOGRAPHIC"}

# Later entries win overlap only after higher priority is exhausted.
KIND_PRIORITY = {
    "EMAIL": 90, "TCKN": 90, "SSN": 85, "PHONE": 80,
    "PROVIDER": 70, "PERSON": 70, "ORGANIZATION": 65, "ADDRESS": 65,
    "PATIENT_ID": 60, "IDENTIFIER": 60, "BIRTH_DATE": 60, "DEMOGRAPHIC": 55,
    "SSN_HEURISTIC": 50, "SEX": 40, "AGE": 35, "DATE": 20, "NATIONALITY": 30, "MARITAL_STATUS": 30,
}

TITLE_NAME = re.compile(
    r"(?<![\w.])(?:op\.?\s*|uzm\.?\s*|doç\.?\s*)?(?:dr|prof|doktor|hekim|uzman)\.?\s+"
    r"(?P<name>[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]*(?:\s+[A-ZÇĞİÖŞÜ][\wçğıöşü'’-]*){1,3})",
    re.UNICODE,
)
ORG_SUFFIX = re.compile(
    r"(?<!\w)(?:INC|LLC|LTD|CORP|HOSPITAL|CLINIC|CENTER|CENTRE|INSTITUTE|LABORATORY|UNIVERSITY|"
    r"HASTANES[İI]|TIP\s*MERKEZ[İI]|POL[İI]KL[İI]N[İI]Ğ[İI]|LABORATUVAR[I]?|MERKEZ[İI]|SİGORTA\s*A\.?\s*Ş\.?)(?!\w)",
    re.IGNORECASE,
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
    r"(?:Mah(?:allesi|\.)?|Cad(?:desi|\.)?|Sok(?:ak|ağı|\.)?|Bulv(?:arı|\.)?|Blv\.?)"
    r"(?:[^\n]{0,80}(?:No\s*[:.]?\s*\d+[^\n]{0,40})?)?",
    re.UNICODE,
)
OCR_TCKN_LIKE = re.compile(r"(?<!\w)[1-9OIl|SBZG][\dOoDIl|İıSBZbG]{10}(?!\w)")


def label_kind(text: str) -> str | None:
    cleaned = normalize(text).strip(" \t\r\n:|-")
    if cleaned.casefold() in {"hekim", "doktor", "tabip"}:
        return "PROVIDER"
    match = FIELD_LABEL.fullmatch(cleaned)
    return match.lastgroup if match and match.lastgroup != "KEEP" else None


def _prefix_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    candidate = normalize(text[start:end])
    pattern = VALUES[kind]
    for cut in range(len(candidate), 0, -1):
        piece = candidate[:cut].rstrip(" \t:|-,")
        if not piece:
            break
        if pattern.fullmatch(piece):
            return Finding(
                start,
                start + len(piece),
                kind,
                text[start:start + len(piece)],
                confidence=0.90,
                source="label",
                rule_id=f"label_prefix_{kind.lower()}",
            )
    return None


def labelled_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    while start < end and (text[start].isspace() or text[start] in ":：|-"):
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] == "|"):
        end -= 1
    if kind == "KEEP" or end <= start or text[start] == "[":
        return None
    if VALUES[kind].fullmatch(normalize(text[start:end])):
        return Finding(
            start,
            end,
            kind,
            text[start:end],
            confidence=0.94,
            source="label",
            rule_id=f"label_{kind.lower()}",
        )
    if kind in PREFIX_SEARCH:
        return _prefix_value(kind, text, start, end)
    return None


def _labelled_findings(text: str) -> list[Finding]:
    labels = list(FIELD_LABEL.finditer(normalize(text)))
    findings = []
    for index, label in enumerate(labels):
        kind = label.lastgroup
        if kind == "KEEP":
            continue
        stop = labels[index + 1].start() if index + 1 < len(labels) else len(text)
        start = label.end()
        # At most one next line for a detached value. Never cross an empty line/page.
        separator = re.match(r"[ \t:|-]*(?:\r?\n[ \t:|-]*)?", normalize(text[start:stop]))
        start += separator.end()
        chunk = text[start:stop]
        delimiter = r"\n\s*\n|[\t|]" if kind == "ADDRESS" else r"[\r\n\t|]"
        boundary = re.search(delimiter, chunk)
        end = start + (boundary.start() if boundary else len(chunk))
        if kind == "ADDRESS":
            end = min(end, start + len("".join(text[start:end].splitlines(keepends=True)[:3])))
        found = labelled_value(kind, text, start, end)
        if found:
            findings.append(found)
    return findings


def distinctive_value(item: Finding) -> bool:
    """Whether a leftover copy of this value in the output is a real miss.

    Short, low-entropy values (a two-letter token, an age, a sex marker) recur
    legitimately elsewhere in a report, so re-finding them is not evidence that a
    redaction failed. Only structured or long values are worth a global re-scan;
    the specific redacted regions are verified separately.
    """
    if item.kind in {"EMAIL", "PHONE", "TCKN", "SSN"}:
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
                if newline_hops >= 1 or gap.count("\n") > 1:
                    break
                newline_hops += 1
            elif gap.count(" ") > 1:
                break
            start = head.start()
        if len(text[start:end].split()) >= 2:
            findings.append(
                Finding(start, end, "ORGANIZATION", text[start:end], confidence=0.82, source="heuristic", rule_id="org_suffix")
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


def _policy_merge(findings: list[Finding]) -> list[Finding]:
    chosen: list[Finding] = []
    ranked = sorted(
        findings,
        key=lambda item: (-KIND_PRIORITY.get(item.kind, 10), -item.confidence, -(item.end - item.start), item.start),
    )
    for item in ranked:
        if not any(item.start < other.end and other.start < item.end for other in chosen):
            chosen.append(item)
    return sorted(chosen, key=lambda item: item.start)


def repeat_findings(text: str, findings: list[Finding]) -> list[Finding]:
    """Also redact known full names/orgs/IDs in repeated headers and free text.

    Person names also seed their individual tokens (>= 6 chars) so wrapped
    surname continuations like "Girgin" are covered too. Full values are matched
    case-insensitively; single tokens are matched case-sensitively so a surname
    that is also a common word ("Sağlam") is not over-redacted in lowercase form.
    """
    known_full: dict[tuple[str, str], float] = {}
    known_tokens: dict[tuple[str, str], float] = {}
    for item in findings:
        value = item.value.strip()
        if item.kind in {"PERSON", "PROVIDER"}:
            if len(value.split()) >= 2 or len(value) >= 4:
                key = (item.kind, value)
                known_full[key] = max(known_full.get(key, 0.0), item.confidence)
            for token in normalize(value).split():
                if len(token) >= 6:
                    tkey = (item.kind, token)
                    known_tokens[tkey] = max(known_tokens.get(tkey, 0.0), item.confidence)
        elif item.kind == "ORGANIZATION" and len(value.split()) >= 2:
            key = (item.kind, value)
            known_full[key] = max(known_full.get(key, 0.0), item.confidence)
        elif item.kind in {"TCKN", "SSN", "PATIENT_ID", "IDENTIFIER"} and len(value) >= 6 and any(char.isdigit() for char in value):
            key = (item.kind, value)
            known_full[key] = max(known_full.get(key, 0.0), item.confidence)

    normalized = normalize(text)
    for (kind, value), orig_conf in known_full.items():
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(value).split()) + r"(?!\w)", re.IGNORECASE)
        conf = round(min(0.95, max(0.75, orig_conf)), 2)
        for match in pattern.finditer(normalized):
            findings.append(
                Finding(match.start(), match.end(), kind, text[match.start():match.end()], confidence=conf, source="repeat", rule_id="repeat_full")
            )
    for (kind, token), orig_conf in known_tokens.items():
        pattern = re.compile(r"(?<!\w)" + re.escape(token) + r"(?!\w)")
        conf = round(min(0.78, max(0.62, orig_conf * 0.8)), 2)
        for match in pattern.finditer(normalized):
            findings.append(
                Finding(match.start(), match.end(), kind, text[match.start():match.end()], confidence=conf, source="repeat", rule_id="repeat_token")
            )
    return _policy_merge(findings)


def detect(text: str, policy: MaskPolicy | None = None) -> list[Finding]:
    active_policy = policy or MaskPolicy()
    findings = _labelled_findings(text) + _matches(EMAIL, text, "EMAIL", confidence=0.97, rule_id="email")
    findings += [
        Finding(match.start(), match.end(), "TCKN", match.group(), confidence=0.98, source="checksum", rule_id="tckn_checksum")
        for match in TCKN.finditer(text)
        if valid_tckn(match.group())
    ]
    if active_policy.ocr_fuzzy:
        findings += _ocr_fuzzy_tckn_findings(text)
    findings += _matches(SSN, text, "SSN", confidence=0.90, rule_id="ssn")
    findings += _matches(HOSPITAL_ID, text, "IDENTIFIER", confidence=0.91, rule_id="hospital_id")
    findings += _matches(DOCTOR_ID, text, "IDENTIFIER", confidence=0.91, rule_id="doctor_id")
    findings += _matches(NARRATIVE_AGE, text, "AGE", confidence=0.86, rule_id="narrative_age")
    if MASK_ALL_DATES or active_policy.effective_mask_all_dates:
        findings += _matches(DATE_LIKE, text, "DATE", confidence=0.85, rule_id="date_like")
    findings += _heuristic_findings(text)
    from .names import find_caps_names, find_names

    findings += find_names(text)
    findings += find_caps_names(text)
    # A labelled ID may look like a phone number; its explicit field wins.
    findings += [
        item
        for item in _matches(PHONE, text, "PHONE", confidence=0.88, rule_id="phone")
        if not any(item.start < other.end and other.start < item.end for other in findings)
    ]
    merged = repeat_findings(text, _policy_merge(findings))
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
