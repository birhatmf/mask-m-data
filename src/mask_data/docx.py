from __future__ import annotations

from pathlib import Path

from .core import Finding, MaskPolicy, MaskingError, detect, pseudonym_token, repeat_findings, report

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


def _all_paragraphs(document):
    paragraphs = list(_iter_paragraphs(document))
    for section in document.sections:
        for container in (section.header, section.footer):
            paragraphs.extend(_iter_paragraphs(container))
    return paragraphs


def _apply_findings_to_paragraph(
    paragraph,
    findings: list[Finding],
    policy: MaskPolicy | None = None,
) -> list[Finding]:
    if not findings:
        return []
    active_policy = policy or MaskPolicy()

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
                if first_run.get(index) == run_index:
                    replacement = (
                        pseudonym_token(finding.kind, finding.value, active_policy.effective_salt)
                        if active_policy.mode == "pseudonymize"
                        else f"[{finding.kind}]"
                    )
                else:
                    replacement = ""
                edits.append((left - start, right - start, replacement))
        if edits:
            new_text = run.text
            for left, right, replacement in sorted(edits, reverse=True):
                new_text = new_text[:left] + replacement + new_text[right:]
            run.text = new_text
    return findings


def _mask_paragraph(paragraph, extra_seeds: list[Finding] | None = None, policy: MaskPolicy | None = None) -> list[Finding]:
    text = paragraph.text
    if not text.strip():
        return []
    findings = detect(text, policy=policy)
    if extra_seeds:
        findings = repeat_findings(text, findings, extra_seeds=extra_seeds)
    return _apply_findings_to_paragraph(paragraph, findings, policy=policy)


def mask_docx(source: Path, output: Path, policy: MaskPolicy | None = None) -> dict[str, object]:
    from docx import Document

    active_policy = policy or MaskPolicy()
    source, output = source.resolve(), output.resolve()
    if source == output:
        raise MaskingError("Kaynak dosyanın üzerine yazılamaz; farklı bir çıktı yolu seçin.")
    if not source.is_file():
        raise MaskingError("Kaynak dosya bulunamadı.")
    output.parent.mkdir(parents=True, exist_ok=True)

    document = Document(source)
    paragraphs = _all_paragraphs(document)

    # 1. Geçiş: tüm paragraflardan belge geneli varlık hafızasını topla
    per_paragraph_findings: list[tuple[object, str, list[Finding]]] = []
    doc_seeds: list[Finding] = []
    for paragraph in paragraphs:
        text = paragraph.text
        if not text.strip():
            continue
        found = detect(text, policy=active_policy)
        per_paragraph_findings.append((paragraph, text, found))
        doc_seeds.extend(found)

    # 2. Geçiş: başlık/üstbilgide bulunan ad/ID'leri tüm serbest paragraflara yay
    findings: list[Finding] = []
    for paragraph, text, found in per_paragraph_findings:
        propagated = repeat_findings(text, found, extra_seeds=doc_seeds)
        if propagated:
            findings.extend(_apply_findings_to_paragraph(paragraph, propagated, policy=active_policy))

    for name in PROPERTIES:
        try:
            setattr(document.core_properties, name, "")
        except (AttributeError, ValueError):
            pass
    document.save(output)

    check = Document(output)
    remaining = [found for paragraph in _all_paragraphs(check) for found in detect(paragraph.text, policy=active_policy)]
    if remaining:
        output.unlink(missing_ok=True)
        kinds = ", ".join(sorted({found.kind for found in remaining}))
        raise MaskingError(f"Çıktı doğrulaması başarısız ({len(remaining)} alan: {kinds}); güvenli olmayan çıktı silindi.")
    return report("docx", source, output, findings)
