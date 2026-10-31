"""Eski ikili Excel (.xls) maskeleme.

`xlrd` ile okur, `xlwt` ile yazar. Biçimlendirme, birleşik hücreler ve formüller
korunmaz (değerler korunur); bu, paylaşım için maskelenmiş bir kopya üretmek
için yeterlidir. Maskeleme mantığı `xlsx` ile aynıdır.
"""

from __future__ import annotations

from pathlib import Path

import xlrd
import xlwt

from .core import Finding, MaskingError, detect, label_kind, mask_text, report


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


def _neighbour_label(rows: list[list], masked: list[list[bool]], row: int, column: int) -> bool:
    neighbours: list = []
    if column > 0:
        neighbours.append(rows[row][column - 1])
    if row > 0:
        # Tamamlanmış yatay etiket/değer çifti, sonraki satır için başlık sayılmaz.
        right_masked = column + 1 < len(masked[row - 1]) and masked[row - 1][column + 1]
        if not right_masked:
            neighbours.append(rows[row - 1][column])
    return any(isinstance(value, str) and label_kind(value) is not None for value in neighbours)


def mask_xls(source: Path, output: Path) -> dict[str, object]:
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    book = xlrd.open_workbook(str(source), formatting_info=False)
    findings: list[Finding] = []
    dest = xlwt.Workbook(encoding="utf-8")
    date_style = xlwt.easyxf(num_format_str="YYYY-MM-DD HH:MM:SS")

    for sheet in book.sheets():
        rows = [[sheet.cell_value(r, c) for c in range(sheet.ncols)] for r in range(sheet.nrows)]
        masked = [[False] * sheet.ncols for _ in range(sheet.nrows)]
        out = dest.add_sheet(sheet.name[:31] or "Sheet", cell_overwrite_ok=True)
        try:
            out.visibility = sheet.visibility
        except Exception:  # noqa: BLE001
            pass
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
                    detected = detect(text_value)
                    if not detected and _neighbour_label(rows, masked, row, column):
                        detected = [Finding(0, len(text_value), "LABELLED_VALUE", text_value)]
                    if detected:
                        findings.extend(detected)
                        out.write(row, column, mask_text(text_value, detected))
                        masked[row][column] = True
                    else:
                        out.write(row, column, text_value)
                    continue

                detected = detect(text_value)
                if not detected and cell.ctype == xlrd.XL_CELL_DATE and _neighbour_label(rows, masked, row, column):
                    detected = [Finding(0, len(text_value), "LABELLED_VALUE", text_value)]
                if detected:
                    findings.extend(detected)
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
