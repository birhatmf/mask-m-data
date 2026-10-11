from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Finding:
    start: int
    end: int
    kind: str
    value: str


EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w.-])", re.UNICODE)
TCKN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
PHONE = re.compile(
    r"(?<![\w.])(?:\+?90[ ().-]*)?0?[ (]*[23458]\d{2}[ ).-]*\d{3}[ .-]*\d{2}[ .-]*\d{2}(?!\w)"
)

# One character stays one character: match offsets still address the original PDF.
TRANSLATION = str.maketrans(
    "ÇĞİÖŞÜçğıöşüâîûÂÎÛ\u00a0\u202f：’–−",
    "CGIOSUcgiosuaiuAIU  :'--",
)


def normalize(text: str) -> str:
    return text.translate(TRANSLATION)


NUMBER = r"(?:numarasi|numara|number|no\.?|id|kodu)"
OWNER = r"(?:(?:hasta(?:nin)?|alici|verici|donor)\s+)?"
NAME = r"(?:ad[i]?\s*(?:[/,;-]|ve)?\s*soyad[i]?|isim\s*[/,;-]?\s*soyisim|adi|soyadi|ad|soyad)"
BIRTH = r"(?:dogum\s*(?:tarihi|tar\.?)|dog\.\s*tar\.?|d\.\s*(?:tarihi|t\.?)|date\s*of\s*birth|dob)"
SEX = r"(?:cinsiyet[i]?|gender|sex)"
AGE = r"(?:yas[i]?|age)"
DEMOGRAPHIC = rf"(?:{BIRTH}|{SEX}|{AGE})"
ID_PREFIX = r"(?:hasta|protokol|dosya|islem|muracaat|basvuru|kabul|tetkik|barkod|barkot|rapor|numune|ornek|biyopsi|sitoloji|erisim|accession|takip|provizyon|arsiv|kayit|istem)"

# Non-patient headings also terminate values, so names do not eat adjacent clinical fields.
PROTECTED = (
    rf"(?:(?:isteyen|sorumlu|onaylayan|gonderen|uzman)\s+)?(?:doktor|hekim|tabip|uzman)(?:\s+{NAME})?|"
    r"tetkiki?\s*isteyen|raporu\s*onaylayan|laboratuvar\s*ruhsat\s*no|tescil\s*no|"
    r"(?:kurum|hastane|birim|saglik\s*tesisi)(?:\s*(?:adi|adresi))?|"
    r"(?:tetkik|numune|ornek|uzman|test)\s*(?:istem|alma|alim|kabul|onay)\s*(?:tarih[i]?|zamani)(?:\s*/\s*saat)?|"
    r"(?:rapor|analiz|muayene|yatis|cikis|tani|yazdirma|onay)\s*tarih[i]?|"
    r"(?:numune|ornek|doku)\s*(?:turu|adi)|(?:isteyen|gonderen)\s*(?:servis|klinik)|"
    r"(?:on\s*)?tani|bulgular|klinik\s*(?:bilgi|oyku|tani)|sonuc(?:lar[i]?)?|"
    r"referans(?:\s*araligi)?|tahlil|tetkik\s*adi|birim[i]?|tarih|saat|"
    r"aciklama|yontem|endikasyon|kan\s*grubu|sayfa|web\s*adresi"
)
LABEL_SOURCES = {
    "KEEP": PROTECTED,
    "PERSON": rf"{OWNER}{NAME}|(?:anne|baba|refakatci|hasta\s*yakini)\s*(?:{NAME})|patient\s*name|full\s*name",
    "DEMOGRAPHIC": rf"{OWNER}{DEMOGRAPHIC}(?:\s*[/,;-]\s*{DEMOGRAPHIC})+",
    "BIRTH_DATE": rf"{OWNER}{BIRTH}",
    "BIRTH_PLACE": rf"{OWNER}dogum\s*yeri",
    "SEX": rf"{OWNER}{SEX}",
    "AGE": rf"{OWNER}{AGE}",
    "TCKN": rf"{OWNER}(?:t\.?\s*c\.?\s*(?:kimlik\s*)?(?:{NUMBER})?|tckn|kimlik\s*{NUMBER}|national\s*id)",
    "PATIENT_ID": rf"{OWNER}(?:(?:hucre|serum)\s+)?{ID_PREFIX}(?:\s*/\s*{ID_PREFIX})*\s*{NUMBER}|patient\s*id|accession\s*number",
    "IDENTIFIER": rf"(?:yabanci\s*kimlik|pasaport|sgk\s*(?:sicil)?|sigorta|yupass|medula)\s*(?:{NUMBER})?|(?:rapor\s*)?dogrulama\s*(?:kodu|no)|guid",
    "ADDRESS": rf"{OWNER}(?:ev\s*)?(?:adres[i]?|ikametgah(?:\s*adresi)?|address)",
    "PHONE": rf"{OWNER}(?:(?:cep|ev|is|irtibat|gsm)\s*)?(?:telefon[u]?|tel\.?|gsm)(?:\s*{NUMBER})?|cep\s*(?:no|telefonu)?",
    "EMAIL": r"e\s*-?\s*posta(?:\s*adresi)?|e\s*-?\s*mail",
    "NATIONALITY": r"uyruk|uyrugu|nationality",
    "MARITAL_STATUS": r"medeni\s*(?:hal[i]?|durum[u]?)",
}
FIELD_LABEL = re.compile(
    r"(?<!\w)(?:" + "|".join(rf"(?P<{kind}>{pattern})" for kind, pattern in LABEL_SOURCES.items()) + r")(?!\w)",
    re.IGNORECASE,
)
DATE_VALUE = r"(?:\d{4}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{1,2}|\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*(?:\d{4}|\d{2})|\d{1,2}\s+[a-z]+\s+\d{4})(?!\d)"
SEX_VALUE = r"(?:kadin|erkek|bayan|bay|female|male|kiz|cocuk|[ekfm])"
VALUE_PATTERNS = {
    "PERSON": r"[a-z*][a-z*.' -]{0,158}[a-z*]",
    "BIRTH_DATE": DATE_VALUE,
    "BIRTH_PLACE": r"[a-z][a-z /'-]{1,99}",
    "SEX": SEX_VALUE,
    "AGE": r"\d{1,3}(?:\s*(?:yil|yas|ay|gun))?(?:\s*\d{1,2}\s*(?:ay|gun))?",
    "DEMOGRAPHIC": rf"(?:{DATE_VALUE}|{SEX_VALUE}|\d{{1,3}})(?:\s*[/,;-]\s*(?:{DATE_VALUE}|{SEX_VALUE}|\d{{1,3}}))*",
    "TCKN": r"[\d*xX•][\d*xX• .-]{3,24}[\d*xX•]",
    "PATIENT_ID": r"[a-z0-9*][a-z0-9* ./_-]{0,119}",
    "IDENTIFIER": r"[a-z0-9*][a-z0-9* ./_-]{0,119}",
    "PHONE": r"\+?[\d(][\d ()./-]{5,30}",
    "EMAIL": EMAIL.pattern,
    "ADDRESS": r"[^\n]{3,200}(?:\n[^\n]{2,200}){0,2}",
    "NATIONALITY": r"[a-z][a-z .'-]{0,49}",
    "MARITAL_STATUS": r"(?:evli|bekar|bosanmis|dul)",
}
VALUES = {kind: re.compile(pattern, re.IGNORECASE) for kind, pattern in VALUE_PATTERNS.items()}


def label_kind(text: str) -> str | None:
    match = FIELD_LABEL.fullmatch(normalize(text).strip(" \t\r\n:|-"))
    return match.lastgroup if match and match.lastgroup != "KEEP" else None


def labelled_value(kind: str, text: str, start: int, end: int) -> Finding | None:
    while start < end and (text[start].isspace() or text[start] in ":：|-"):
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] == "|"):
        end -= 1
    if kind == "KEEP" or end <= start or text[start] == "[":
        return None
    match = VALUES[kind].fullmatch(normalize(text[start:end]))
    if not match:
        return None
    return Finding(start, end, kind, text[start:end])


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


def valid_tckn(value: str) -> bool:
    if len(value) != 11 or not value.isdigit() or value[0] == "0":
        return False
    digits = [int(char) for char in value]
    tenth = (7 * sum(digits[0:9:2]) - sum(digits[1:8:2])) % 10
    return digits[9] == tenth and digits[10] == sum(digits[:10]) % 10


def _matches(pattern: re.Pattern[str], text: str, kind: str) -> list[Finding]:
    return [Finding(match.start(), match.end(), kind, match.group()) for match in pattern.finditer(text)]


def _dedupe(findings: list[Finding]) -> list[Finding]:
    chosen: list[Finding] = []
    for item in sorted(findings, key=lambda finding: (-(finding.end - finding.start), finding.start)):
        if not any(item.start < other.end and other.start < item.end for other in chosen):
            chosen.append(item)
    return sorted(chosen, key=lambda finding: finding.start)


def repeat_findings(text: str, findings: list[Finding]) -> list[Finding]:
    """Also redact known full names/IDs in repeated headers and free text."""
    known = {
        (item.kind, item.value)
        for item in findings
        if (item.kind == "PERSON" and len(item.value.split()) >= 2)
        or (item.kind in {"TCKN", "PATIENT_ID", "IDENTIFIER"} and len(item.value) >= 6 and any(c.isdigit() for c in item.value))
    }
    normalized = normalize(text)
    for kind, value in known:
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalize(value).split()) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(normalized):
            findings.append(Finding(match.start(), match.end(), kind, text[match.start():match.end()]))
    return _dedupe(findings)


def detect(text: str) -> list[Finding]:
    findings = _labelled_findings(text) + _matches(EMAIL, text, "EMAIL")
    findings += [
        Finding(match.start(), match.end(), "TCKN", match.group())
        for match in TCKN.finditer(text)
        if valid_tckn(match.group())
    ]
    # A labelled ID may look like a phone number; its explicit field wins.
    findings += [item for item in _matches(PHONE, text, "PHONE") if not any(item.start < other.end and other.start < item.end for other in findings)]
    return repeat_findings(text, findings)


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
    return {
        "format": format_name,
        "input_sha256": fingerprint(source),
        "output_sha256": fingerprint(output),
        "redacted": len(findings),
        "counts": dict(sorted(counts.items())),
        "manual_review_required": True,
    }
