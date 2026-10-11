from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .pdf import mask_pdf
from .xlsx import mask_xlsx


MASKERS = {".pdf": mask_pdf, ".xlsx": mask_xlsx}


@dataclass(frozen=True, slots=True)
class BatchResult:
    source: Path
    output: Path | None
    redacted: int
    counts: dict[str, int]
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


Progress = Callable[[int, int, BatchResult | None], None]


def _available_output(directory: Path, extension: str, sequence: int) -> Path:
    noun = "rapor" if extension == ".pdf" else "veri"
    candidate = directory / f"maskelenmis-{noun}-{sequence:03d}{extension}"
    while candidate.exists():
        sequence += 1
        candidate = directory / f"maskelenmis-{noun}-{sequence:03d}{extension}"
    return candidate


def _available_sibling_output(source: Path) -> Path:
    candidate = source.with_name(f"masked-{source.name}")
    sequence = 2
    while candidate.exists():
        candidate = source.with_name(f"masked-{source.stem}-{sequence}{source.suffix}")
        sequence += 1
    return candidate


def _mask_to_output(source: Path, output: Path) -> BatchResult:
    extension = source.suffix.lower()
    masker = MASKERS.get(extension)
    if masker is None:
        return BatchResult(source, None, 0, {}, "Yalnızca PDF ve XLSX destekleniyor.")

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".mask-data-", suffix=extension, dir=output.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    temporary.unlink()
    try:
        report = masker(source, temporary)
        os.replace(temporary, output)
        return BatchResult(source, output, int(report["redacted"]), dict(report["counts"]))
    except Exception as error:
        temporary.unlink(missing_ok=True)
        return BatchResult(source, None, 0, {}, str(error) or type(error).__name__)


def mask_next_to_sources(sources: Iterable[Path]) -> list[BatchResult]:
    files = list(dict.fromkeys(Path(source).resolve() for source in sources))
    return [_mask_to_output(source, _available_sibling_output(source)) for source in files]


def mask_many(
    sources: Iterable[Path], output_directory: Path, progress: Progress | None = None
) -> list[BatchResult]:
    files = list(dict.fromkeys(Path(source).resolve() for source in sources))
    output_directory = Path(output_directory).resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    results: list[BatchResult] = []
    counters = {".pdf": 0, ".xlsx": 0}

    for index, source in enumerate(files):
        if progress:
            progress(index, len(files), None)
        extension = source.suffix.lower()
        if extension in MASKERS:
            output = _available_output(output_directory, extension, counters[extension] + 1)
            result = _mask_to_output(source, output)
            if result.ok:
                counters[extension] += 1
        else:
            result = BatchResult(source, None, 0, {}, "Yalnızca PDF ve XLSX destekleniyor.")
        results.append(result)
        if progress:
            progress(index, len(files), result)
    return results
