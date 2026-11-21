from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from .core import Finding, MaskingError, detect, label_kind, mask_text, report


def _labelled(sheet, row: int, column: int) -> bool:
    neighbours = []
    if column > 1:
        neighbours.append(sheet.cell(row, column - 1).value)
    if row > 1:
        previous_value = sheet.cell(row - 1, column + 1).value if column < sheet.max_column else None
        # A completed horizontal label/value pair is not a header for the next row.
        horizontal_pair = isinstance(previous_value, str) and previous_value.startswith("[") and previous_value.endswith("]")
        if not horizontal_pair:
            neighbours.append(sheet.cell(row - 1, column).value)
    return any(
        isinstance(value, str)
        and label_kind(value) is not None
        for value in neighbours
    )


def _redact_cells(workbook) -> list[Finding]:
    findings: list[Finding] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.comment is not None:
                    cell.comment = None
                value = cell.value
                if value is None:
                    continue
                if isinstance(value, str) and label_kind(value) is not None:
                    continue
                rendered = value.isoformat() if isinstance(value, (date, datetime)) else str(value)
                detected = detect(rendered)
                if not detected and _labelled(sheet, cell.row, cell.column):
                    detected = [Finding(0, len(rendered), "LABELLED_VALUE", rendered)]
                if not detected:
                    if cell.hyperlink and detect(str(cell.hyperlink.target)):
                        cell.hyperlink = None
                    continue
                findings.extend(detected)
                if isinstance(value, str) and not value.startswith("="):
                    cell.value = mask_text(value, detected)
                else:
                    cell.value = f"[{detected[0].kind}]"
                cell.hyperlink = None
        for hf_name in ("oddHeader", "evenHeader", "firstHeader", "oddFooter", "evenFooter", "firstFooter"):
            hf = getattr(sheet, hf_name, None)
            if hf is None:
                continue
            for part_name in ("left", "center", "right"):
                part = getattr(hf, part_name, None)
                if part is not None and part.text:
                    detected = detect(part.text)
                    if detected:
                        findings.extend(detected)
                        part.text = mask_text(part.text, detected)
    return findings


def _clear_properties(workbook) -> None:
    properties = workbook.properties
    for field in (
        "creator",
        "lastModifiedBy",
        "title",
        "subject",
        "description",
        "keywords",
        "category",
        "identifier",
        "language",
    ):
        setattr(properties, field, "")


def mask_xlsx(source: Path, output: Path, keep_vba: bool = False, kind: str = "xlsx") -> dict[str, object]:
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    workbook = load_workbook(source, keep_links=False, keep_vba=keep_vba)
    findings = _redact_cells(workbook)
    _clear_properties(workbook)
    workbook.save(output)
    workbook.close()

    check = load_workbook(output, read_only=True, data_only=False, keep_links=False)
    remaining = [
        finding
        for sheet in check.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
        for finding in detect(str(cell.value))
    ]
    check.close()
    if remaining:
        output.unlink(missing_ok=True)
        kinds = ", ".join(sorted({finding.kind for finding in remaining}))
        raise MaskingError(f"Çıktı doğrulaması başarısız ({len(remaining)} alan: {kinds}); güvenli olmayan çıktı silindi.")
    return report(kind, source, output, findings)


def mask_xlsm(source: Path, output: Path) -> dict[str, object]:
    """Makro içerebilen .xlsm dosyası; VBA korunarak maskelenir."""
    return mask_xlsx(source, output, keep_vba=True, kind="xlsm")
