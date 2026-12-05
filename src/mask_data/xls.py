"""Eski ikili Excel (.xls) maskeleme (iki geçişli belge hafızası destekli)."""

from __future__ import annotations

from pathlib import Path

from .core import Finding, MaskPolicy, MaskingError, detect, label_kind, mask_text, repeat_findings, report

_NO_NER_POLICY = MaskPolicy(use_ner=False)

# xlrd/xlwt yalnızca eski .xls biçimi için gerekir ve `[office]` ekstrasında gelir.
# Temel kurulumda bunlar yoksa diğer biçimler çalışmaya devam etmeli; bu yüzden tembel yükleme.
xlrd = None
xlwt = None


def _ensure_xlrd():
    global xlrd, xlwt
    if xlrd is not None and xlwt is not None:
        return xlrd, xlwt
    try:
        import xlrd as _xlrd
        import xlwt as _xlwt
    except ImportError as exc:  # pragma: no cover - temel kurulumda .xls yolu kapalı
        raise MaskingError(
            "Eski .xls biçimini maskelemek için xlrd/xlwt gerekir: pip install -e '.[office]'"
        ) from exc
    xlrd, xlwt = _xlrd, _xlwt
    return xlrd, xlwt


def _as_text(cell: xlrd.sheet.Cell, book: xlrd.book.Book) -> str:
    if cell.ctype == xlrd.XL_CELL_TEXT:
        return cell.value
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, book.datemode).isoformat(sep=" ")
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        number = float(cell.value)
        return str(int(number)) if number.is_integer() else str(number)
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "TRUE" if cell.value else "FALSE"
    return str(cell.value)


def _neighbour_label_kind(rows: list[list], masked: list[list[bool]], row: int, column: int) -> str | None:
    neighbours: list = []
    if column > 0:
        neighbours.append(rows[row][column - 1])
    if row > 0:
        right_masked = column + 1 < len(masked[row - 1]) and masked[row - 1][column + 1]
        if not right_masked:
            neighbours.append(rows[row - 1][column])
    for value in neighbours:
        if isinstance(value, str):
            kind = label_kind(value)
            if kind is not None:
                return kind
    return None


def mask_xls(source: Path, output: Path, policy: MaskPolicy | None = None) -> dict[str, object]:
    _ensure_xlrd()
    active_policy = policy or MaskPolicy()
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    book = xlrd.open_workbook(str(source), formatting_info=False)
    findings: list[Finding] = []
    doc_seeds: list[Finding] = []
    # (sheet_index, row, col, ctype, raw_value, rendered_text)
    pending_text_writes: list[tuple[int, int, int, str]] = []
    sheet_outputs: list[tuple[xlwt.Worksheet, list[list], list[list[bool]]]] = []

    dest = xlwt.Workbook(encoding="utf-8")
    date_style = xlwt.easyxf(num_format_str="YYYY-MM-DD HH:MM:SS")

    # 1. Geçiş: tespit + belge geneli tohum toplama
    for sheet_idx, sheet in enumerate(book.sheets()):
        rows = [[sheet.cell_value(r, c) for c in range(sheet.ncols)] for r in range(sheet.nrows)]
        masked = [[False] * sheet.ncols for _ in range(sheet.nrows)]
        out = dest.add_sheet(sheet.name[:31] or "Sheet", cell_overwrite_ok=True)
        try:
            out.visibility = sheet.visibility
        except Exception:  # noqa: BLE001
            pass
        sheet_outputs.append((out, rows, masked))
        for row in range(sheet.nrows):
            for column in range(sheet.ncols):
                cell = sheet.cell(row, column)
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                text_value = _as_text(cell, book)
                if cell.ctype == xlrd.XL_CELL_TEXT:
                    if label_kind(text_value) is not None:
                        out.write(row, column, text_value)
                        continue
                    detected = detect(text_value, policy=active_policy)
                    neighbour_kind = _neighbour_label_kind(rows, masked, row, column) if not detected else None
                    if not detected and neighbour_kind is not None and neighbour_kind not in active_policy.exclude_kinds:
                        detected = [Finding(0, len(text_value), "LABELLED_VALUE", text_value)]
                        if neighbour_kind in {"PERSON", "PROVIDER", "ORGANIZATION", "TCKN", "PATIENT_ID", "IDENTIFIER"}:
                            doc_seeds.append(Finding(0, len(text_value), neighbour_kind, text_value, confidence=0.92, source="label"))
                    if detected:
                        findings.extend(detected)
                        doc_seeds.extend(detected)
                        out.write(row, column, mask_text(text_value, detected, policy=active_policy))
                        masked[row][column] = True
                    else:
                        out.write(row, column, text_value)
                        pending_text_writes.append((sheet_idx, row, column, text_value))
                    continue

                detected = detect(text_value, policy=_NO_NER_POLICY)
                neighbour_kind = _neighbour_label_kind(rows, masked, row, column) if not detected else None
                if not detected and cell.ctype == xlrd.XL_CELL_DATE and neighbour_kind is not None:
                    detected = [Finding(0, len(text_value), "LABELLED_VALUE", text_value)]
                if detected:
                    findings.extend(detected)
                    doc_seeds.extend(detected)
                    out.write(row, column, f"[{detected[0].kind}]")
                    masked[row][column] = True
                elif cell.ctype == xlrd.XL_CELL_DATE:
                    out.write(row, column, xlrd.xldate_as_datetime(cell.value, book.datemode), date_style)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    out.write(row, column, bool(cell.value))
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    continue
                else:
                    out.write(row, column, cell.value)

    # 2. Geçiş: diğer hücre/sayfalardaki etiketsiz ad/ID tekrarlarını temizle
    if doc_seeds and pending_text_writes:
        for sheet_idx, row, column, text_value in pending_text_writes:
            propagated = repeat_findings(text_value, [], extra_seeds=doc_seeds)
            if propagated:
                findings.extend(propagated)
                out, _rows, masked = sheet_outputs[sheet_idx]
                out.write(row, column, mask_text(text_value, propagated))
                masked[row][column] = True

    dest.save(str(output))

    remaining: list[Finding] = []
    check = xlrd.open_workbook(str(output), formatting_info=False)
    for sheet in check.sheets():
        for row in range(sheet.nrows):
            for column in range(sheet.ncols):
                cell = sheet.cell(row, column)
                if cell.ctype == xlrd.XL_CELL_TEXT and cell.value:
                    remaining.extend(detect(cell.value))
    if remaining:
        output.unlink(missing_ok=True)
        kinds = ", ".join(sorted({finding.kind for finding in remaining}))
        raise MaskingError(f"Çıktı doğrulaması başarısız ({len(remaining)} alan: {kinds}); güvenli olmayan çıktı silindi.")
    return report("xls", source, output, findings)
