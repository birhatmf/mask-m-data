from __future__ import annotations

import csv
import html
import io
import json
import re
from pathlib import Path

from .core import Finding, MaskPolicy, MaskingError, detect, label_kind, mask_text, repeat_findings, report


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1254"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _neighbour_label(rows: list[list[str]], row: int, column: int) -> bool:
    for row_index, column_index in ((row, column - 1), (row - 1, column)):
        if row_index < 0 or column_index < 0 or row_index >= len(rows) or column_index >= len(rows[row_index]):
            continue
        if label_kind(rows[row_index][column_index]) is not None:
            return True
    return False


def _mask_delimited(text: str, delimiter: str, policy: MaskPolicy | None = None) -> tuple[list[Finding], str]:
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    findings: list[Finding] = []
    for row_index, row in enumerate(rows):
        for column_index, cell in enumerate(row):
            if not cell or label_kind(cell) is not None:
                continue
            detected = detect(cell, policy=policy)
            if not detected and _neighbour_label(rows, row_index, column_index):
                detected = [Finding(0, len(cell), "LABELLED_VALUE", cell)]
            if detected:
                findings.extend(detected)
                row[column_index] = mask_text(cell, detected, policy=policy)
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter, lineterminator="\n").writerows(rows)
    return findings, buffer.getvalue()


def _mask_json(text: str, policy: MaskPolicy | None = None) -> tuple[list[Finding], str]:
    findings: list[Finding] = []

    def walk(value, key: str | None = None):
        if isinstance(value, dict):
            return {item_key: walk(item, item_key) for item_key, item in value.items()}
        if isinstance(value, list):
            return [walk(item, key) for item in value]
        if isinstance(value, str):
            if key is not None and label_kind(key) is not None:
                findings.append(Finding(0, len(value), "LABELLED_VALUE", value))
                return "[LABELLED_VALUE]"
            detected = detect(value, policy=policy)
            if detected:
                findings.extend(detected)
                return mask_text(value, detected, policy=policy)
        return value

    masked = json.dumps(walk(json.loads(text)), ensure_ascii=False, indent=2)
    return findings, masked + "\n"


def _mask_markup(text: str, policy: MaskPolicy | None = None) -> tuple[list[Finding], str]:
    findings: list[Finding] = []
    parts = re.split(r"(<[^>]+>)", text)
    out: list[str] = []
    for part in parts:
        if not part or part.startswith("<"):
            out.append(part)
            continue
        decoded = html.unescape(part)
        detected = detect(decoded, policy=policy)
        if detected:
            findings.extend(detected)
            out.append(mask_text(decoded, detected, policy=policy))
        else:
            out.append(part)
    return findings, "".join(out)


def _mask_rtf(text: str, policy: MaskPolicy | None = None) -> tuple[list[Finding], str]:
    def _decode_hex(match: re.Match[str]) -> str:
        return bytes.fromhex(match.group(1)).decode("cp1254", errors="replace")

    normalized_rtf = re.sub(r"\\'([0-9a-fA-F]{2})", _decode_hex, text)
    findings = repeat_findings(normalized_rtf, detect(normalized_rtf, policy=policy))
    return findings, mask_text(normalized_rtf, findings, policy=policy)


def mask_text_file(source: Path, output: Path, policy: MaskPolicy | None = None) -> dict[str, object]:
    active_policy = policy or MaskPolicy()
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    extension = source.suffix.lower()
    text = _decode(source.read_bytes())
    if extension in {".csv", ".tsv"}:
        findings, masked = _mask_delimited(text, "\t" if extension == ".tsv" else ",", policy=active_policy)
    elif extension == ".json":
        findings, masked = _mask_json(text, policy=active_policy)
    elif extension in {".html", ".xml"}:
        findings, masked = _mask_markup(text, policy=active_policy)
    elif extension == ".rtf":
        findings, masked = _mask_rtf(text, policy=active_policy)
    else:
        findings = repeat_findings(text, detect(text, policy=active_policy))
        masked = mask_text(text, findings, policy=active_policy)
    output.write_text(masked, encoding="utf-8")

    remaining = detect(output.read_text(encoding="utf-8", errors="replace"), policy=active_policy)
    if remaining:
        output.unlink(missing_ok=True)
        kinds = ", ".join(sorted({found.kind for found in remaining}))
        raise MaskingError(f"Çıktı doğrulaması başarısız ({len(remaining)} alan: {kinds}); güvenli olmayan çıktı silindi.")
    return report("text", source, output, findings)
