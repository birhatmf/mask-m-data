from __future__ import annotations

import hashlib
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


EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w.-])", re.UNICODE)
TCKN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
PHONE = re.compile(
    r"(?<![\w.])(?:\+?90[ ().-]*)?0?[ (]*[23458]\d{2}[ ).-]*\d{3}[ .-]*\d{2}[ .-]*\d{2}(?!\w)"
)
# Standalone identifiers and narrative ages that appear without a field label.
HOSPITAL_ID = re.compile(r"(?<!\w)(?:HOSP\d{5,}|MRN\d{4,}|BILL\d{4,})(?!\w)", re.IGNORECASE)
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
OWNER = r"(?:(?:hasta(?:nin)?|alici|verici|donor)\s+)?"
NAME = r"(?:ad[i]?\s*(?:[/,;-]|ve)?\s*soyad[i]?|isim\s*[/,;-]?\s*soyisim|adi|soyadi|ad|soyad|name)"
BIRTH = r"(?:dogum\s*(?:tarihi|tar\.?)|dog\.\s*tar\.?|d\.\s*(?:tarihi|t\.?)|date\s*of\s*birth|dob)"
SEX = r"(?:cinsiyet[i]?|gender|sex)"
AGE = r"(?:yas[i]?|age)"
DEMOGRAPHIC = rf"(?:{BIRTH}|{SEX}|{AGE})"
ID_PREFIX = r"(?:hasta|protokol|dosya|islem|muracaat|basvuru|kabul|tetkik|barkod|barkot|rapor|numune|ornek|biyopsi|sitoloji|erisim|accession|takip|provizyon|arsiv|kayit|istem)"

# Clinical/administrative headings that stay intact but terminate a preceding value.
BOUNDARY = (
    r"tetkiki?\s*isteyen|raporu\s*onaylayan|laboratuvar\s*ruhsat\s*no|tescil\s*no|"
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
    rf"(?:kurum|hastane|birim|saglik\s*tesisi|laboratuvar|organization|organisation|hospital|"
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
    "IDENTIFIER": rf"(?:yabanci\s*kimlik|pasaport|sgk\s*(?:sicil)?|sigorta|yupass|medula)\s*(?:{NUMBER})?|(?:rapor\s*)?dogrulama\s*(?:kodu|no)|guid|passport(?:\s*{NUMBER})?|billing\s*(?:no|number)|bill\s*no|encounter(?:\s*(?:no|number))?|insurance(?:\s*{NUMBER})?",
    "ADDRESS": rf"{OWNER}(?:ev\s*)?(?:adres[i]?|ikametgah(?:\s*adresi)?|address|street\s*address|location|konum|city|sehir|state|eyalet|country|ulke|zip(?:\s*code)?|postal\s*code|posta\s*kodu|province|ilce)(?:\s*(?:adi|name|no))?",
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
    r"HASTANES[İI]|TIP\s*MERKEZ[İI]|POL[İI]KL[İI]N[İI]Ğ[İI]|LABORATUVAR[I]?|MERKEZ[İI])(?!\w)",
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


def label_kind(text: str) -> str | None:
    match = FIELD_LABEL.fullmatch(normalize(text).strip(" \t\r\n:|-"))
    return match.lastgroup if match and match.lastgroup != "KEEP" else None


def _prefix_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    candidate = normalize(text[start:end])
    pattern = VALUES[kind]
    for cut in range(len(candidate), 0, -1):
        piece = candidate[:cut].rstrip(" \t:|-,")
        if not piece:
            break
        if pattern.fullmatch(piece):
            return Finding(start, start + len(piece), kind, text[start:start + len(piece)])
    return None


def labelled_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    while start < end and (text[start].isspace() or text[start] in ":：|-"):
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] == "|"):
        end -= 1
    if kind == "KEEP" or end <= start or text[start] == "[":
        return None
    if VALUES[kind].fullmatch(normalize(text[start:end])):
        return Finding(start, end, kind, text[start:end])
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


def _matches(pattern: re.Pattern[str], text: str, kind: str) -> list[Finding]:
    return [Finding(match.start(), match.end(), kind, match.group()) for match in pattern.finditer(text)]


def _heuristic_findings(text: str) -> list[Finding]:
    """Offline, dependency-free free-text person/organization candidates."""
    findings: list[Finding] = []
    for match in TITLE_NAME.finditer(text):
        start, end = match.span("name")
        findings.append(Finding(start, end, "PROVIDER", text[start:end]))
    for match in ORG_SUFFIX.finditer(text):
        start, end = match.start(), match.end()
        for _ in range(7):
            head = re.search(r"([A-ZÇĞİÖŞÜ][\wçğıöşü&.,'’/-]*)\s*$", text[:start])
            if not head or "\n" in text[head.end():start] or text[head.end():start].count(" ") > 1:
                break
            start = head.start()
        if len(text[start:end].split()) >= 2 and "\n" not in text[start:end]:
            findings.append(Finding(start, end, "ORGANIZATION", text[start:end]))
    for pattern in (STREET_ADDRESS, CITY_STATE_ZIP):
        for match in pattern.finditer(text):
            findings.append(Finding(match.start(), match.end(), "ADDRESS", match.group()))
    return findings


def _policy_merge(findings: list[Finding]) -> list[Finding]:
    chosen: list[Finding] = []
    ranked = sorted(
        findings,
        key=lambda item: (-KIND_PRIORITY.get(item.kind, 10), -(item.end - item.start), item.start),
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
    known_full: set[tuple[str, str]] = set()
    known_tokens: set[tuple[str, str]] = set()
    for item in findings:
        value = item.value.strip()
        if item.kind in {"PERSON", "PROVIDER"}:
            if len(value.split()) >= 2 or len(value) >= 4:
                known_full.add((item.kind, value))
            for token in normalize(value).split():
                if len(token) >= 6:
                    known_tokens.add((item.kind, token))
        elif item.kind == "ORGANIZATION" and len(value.split()) >= 2:
            known_full.add((item.kind, value))
        elif item.kind in {"TCKN", "SSN", "PATIENT_ID", "IDENTIFIER"} and len(value) >= 6 and any(char.isdigit() for char in value):
            known_full.add((item.kind, value))

    normalized = normalize(text)
    for kind, value in known_full:
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(value).split()) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(normalized):
            findings.append(Finding(match.start(), match.end(), kind, text[match.start():match.end()]))
    for kind, token in known_tokens:
        pattern = re.compile(r"(?<!\w)" + re.escape(token) + r"(?!\w)")
        for match in pattern.finditer(normalized):
            findings.append(Finding(match.start(), match.end(), kind, text[match.start():match.end()]))
    return _policy_merge(findings)


def detect(text: str) -> list[Finding]:
    findings = _labelled_findings(text) + _matches(EMAIL, text, "EMAIL")
    findings += [
        Finding(match.start(), match.end(), "TCKN", match.group())
        for match in TCKN.finditer(text)
        if valid_tckn(match.group())
    ]
    findings += _matches(SSN, text, "SSN")
    findings += _matches(HOSPITAL_ID, text, "IDENTIFIER")
    findings += _matches(DOCTOR_ID, text, "IDENTIFIER")
    findings += _matches(NARRATIVE_AGE, text, "AGE")
    if MASK_ALL_DATES:
        findings += _matches(DATE_LIKE, text, "DATE")
    findings += _heuristic_findings(text)
    from .names import find_caps_names, find_names

    findings += find_names(text)
    findings += find_caps_names(text)
    # A labelled ID may look like a phone number; its explicit field wins.
    findings += [item for item in _matches(PHONE, text, "PHONE") if not any(item.start < other.end and other.start < item.end for other in findings)]
    return repeat_findings(text, _policy_merge(findings))


def mask_text(text: str, findings: list[Finding] | None = None) -> str:
    masked = text
    for item in reversed(findings if findings is not None else detect(text)):
        masked = masked[: item.start] + f"[{item.kind}]" + masked[item.end :]
    return masked


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def report(format_name: str, source: Path, output: Path, findings: list[Finding]) -> dict[str, object]:
    counts = Counter(item.kind for item in findings)
    detectors = Counter(
        "pattern" if item.kind in {"EMAIL", "TCKN", "SSN", "PHONE"} else "label_or_heuristic"
        for item in findings
    )
    return {
        "format": format_name,
        "input_sha256": fingerprint(source),
        "output_sha256": fingerprint(output),
        "redacted": len(findings),
        "counts": dict(sorted(counts.items())),
        "detector_sources": dict(sorted(detectors.items())),
        "manual_review_required": True,
    }
