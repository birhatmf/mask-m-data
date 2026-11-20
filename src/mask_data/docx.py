from __future__ import annotations

from pathlib import Path

from .core import Finding, MaskingError, detect, report

PROPERTIES = (
    "author",
    "last_modified_by",
    "title",
    "subject",
    "comments",
    "keywords",
    "category",
    "content_status",
    "identifier",
    "version",
)


def _iter_paragraphs(container):
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph

    for paragraph in getattr(container, "paragraphs", []):
        yield paragraph
    for table in getattr(container, "tables", []):
        for row in table.rows:
            for cell in row.cells:
                yield from _iter_paragraphs(cell)
    element = getattr(container, "_element", None)
    if element is not None:
        for txbx in element.findall(f".//{qn('w:txbxContent')}"):
            for p_elem in txbx.findall(f".//{qn('w:p')}"):
                yield Paragraph(p_elem, container)


def _mask_paragraph(paragraph) -> list[Finding]:
    text = paragraph.text
    if not text.strip():
        return []
    findings = detect(text)
    if not findings:
        return []

    runs = list(paragraph.runs)
    offsets: list[tuple[object, int]] = []
    position = 0
    for run in runs:
        offsets.append((run, position))
        position += len(run.text)

    first_run: dict[int, int] = {}
    for index, finding in enumerate(findings):
        for run_index, (run, start) in enumerate(offsets):
            if start < finding.end and finding.start < start + len(run.text):
                first_run[index] = run_index
                break

    for run_index, (run, start) in enumerate(offsets):
        end = start + len(run.text)
        edits = []
        for index, finding in enumerate(findings):
            left, right = max(finding.start, start), min(finding.end, end)
            if left < right:
                replacement = f"[{finding.kind}]" if first_run.get(index) == run_index else ""
                edits.append((left - start, right - start, replacement))
        if edits:
            new_text = run.text
            for left, right, replacement in sorted(edits, reverse=True):
                new_text = new_text[:left] + replacement + new_text[right:]
            run.text = new_text
    return findings


def mask_docx(source: Path, output: Path) -> dict[str, object]:
    from docx import Document

    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    document = Document(source)
    findings: list[Finding] = []
    for paragraph in _iter_paragraphs(document):
        findings.extend(_mask_paragraph(paragraph))
    for section in document.sections:
        for container in (section.header, section.footer):
            for paragraph in _iter_paragraphs(container):
                findings.extend(_mask_paragraph(paragraph))
    for name in PROPERTIES:
        try:
            setattr(document.core_properties, name, "")
        except (AttributeError, ValueError):
            pass
    document.save(output)

    check = Document(output)
    remaining = [found for paragraph in _iter_paragraphs(check) for found in detect(paragraph.text)]
    if remaining:
        output.unlink(missing_ok=True)
        kinds = ", ".join(sorted({found.kind for found in remaining}))
        raise MaskingError(f"Çıktı doğrulaması başarısız ({len(remaining)} alan: {kinds}); güvenli olmayan çıktı silindi.")
    return report("docx", source, output, findings)
