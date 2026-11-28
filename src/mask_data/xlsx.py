from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from .core import Finding, MaskPolicy, MaskingError, detect, label_kind, mask_text, repeat_findings, report

_NO_NER_POLICY = MaskPolicy(use_ner=False)


def _neighbour_label_kind(sheet, row: int, column: int) -> str | None:
    neighbours = []
    if column > 1:
        neighbours.append(sheet.cell(row, column - 1).value)
    if row > 1:
        previous_value = sheet.cell(row - 1, column + 1).value if column < sheet.max_column else None
        horizontal_pair = isinstance(previous_value, str) and previous_value.startswith("[") and previous_value.endswith("]")
        if not horizontal_pair:
            neighbours.append(sheet.cell(row - 1, column).value)
    for value in neighbours:
        if isinstance(value, str):
            kind = label_kind(value)
            if kind is not None:
                return kind
    return None


def _redact_cells(workbook, policy: MaskPolicy | None = None) -> list[Finding]:
    active_policy = policy or MaskPolicy()
    no_ner_policy = MaskPolicy(
        mask_all_dates=active_policy.mask_all_dates,
        min_confidence=active_policy.min_confidence,
        ocr_fuzzy=active_policy.ocr_fuzzy,
        use_ner=False,
        mode=active_policy.mode,
        pseudonym_salt=active_policy.pseudonym_salt,
        preset=active_policy.preset,
        exclude_kinds=active_policy.exclude_kinds,
        allowlist=active_policy.allowlist,
        denylist=active_policy.denylist,
    )
    findings: list[Finding] = []
    doc_seeds: list[Finding] = []
    unmasked_text_cells: list[object] = []

    # 1. Geçiş: hücre bazlı tespit + etiket komşuluğu + belge hafızası tohumlama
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
                # Sayısal/tarih hücrelerinde nöral NER çalıştırmaya gerek yoktur (TCKN/tarih deterministiktir)
                cell_policy = active_policy if isinstance(value, str) else no_ner_policy
                detected = detect(rendered, policy=cell_policy)
                neighbour_kind = _neighbour_label_kind(sheet, cell.row, cell.column) if not detected else None
                if not detected and neighbour_kind is not None and neighbour_kind not in active_policy.exclude_kinds:
                    detected = [Finding(0, len(rendered), "LABELLED_VALUE", rendered)]
                    # Komşu etiket PERSON/PROVIDER/ORGANIZATION ise gerçek değerini 2. geçiş için tohumla
                    if neighbour_kind in {"PERSON", "PROVIDER", "ORGANIZATION", "TCKN", "PATIENT_ID", "IDENTIFIER"}:
                        doc_seeds.append(Finding(0, len(rendered), neighbour_kind, rendered, confidence=0.92, source="label"))
                if not detected:
                    if cell.hyperlink and detect(str(cell.hyperlink.target), policy=no_ner_policy):
                        cell.hyperlink = None
                    if isinstance(value, str) and not value.startswith("="):
                        unmasked_text_cells.append(cell)
                    continue
                findings.extend(detected)
                doc_seeds.extend(detected)
                if isinstance(value, str) and not value.startswith("="):
                    cell.value = mask_text(value, detected, policy=active_policy)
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
                    detected = detect(part.text, policy=active_policy)
                    if detected:
                        findings.extend(detected)
                        doc_seeds.extend(detected)
                        part.text = mask_text(part.text, detected, policy=active_policy)

    # 2. Geçiş: diğer hücre/sayfalarda etiketsiz geçen bilinen ad/ID tekrarlarını temizle
    if doc_seeds and unmasked_text_cells:
        for cell in unmasked_text_cells:
            text_val = cell.value
            if not isinstance(text_val, str) or not text_val.strip():
                continue
            propagated = repeat_findings(text_val, [], extra_seeds=doc_seeds)
            if propagated:
                findings.extend(propagated)
                cell.value = mask_text(text_val, propagated, policy=active_policy)
                cell.hyperlink = None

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


def mask_xlsx(
    source: Path,
    output: Path,
    keep_vba: bool = False,
    kind: str = "xlsx",
    policy: MaskPolicy | None = None,
) -> dict[str, object]:
    active_policy = policy or MaskPolicy()
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    workbook = load_workbook(source, keep_links=False, keep_vba=keep_vba)
    findings = _redact_cells(workbook, policy=active_policy)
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
        for finding in detect(
            str(cell.value),
            policy=active_policy if isinstance(cell.value, str) else _NO_NER_POLICY,
        )
    ]
    check.close()
    if remaining:
        output.unlink(missing_ok=True)
        kinds = ", ".join(sorted({finding.kind for finding in remaining}))
        raise MaskingError(f"Çıktı doğrulaması başarısız ({len(remaining)} alan: {kinds}); güvenli olmayan çıktı silindi.")
    return report(kind, source, output, findings)


def mask_xlsm(source: Path, output: Path, policy: MaskPolicy | None = None) -> dict[str, object]:
    """Makro içerebilen .xlsm dosyası; VBA korunarak maskelenir."""
    return mask_xlsx(source, output, keep_vba=True, kind="xlsm", policy=policy)
