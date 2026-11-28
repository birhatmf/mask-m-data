from __future__ import annotations

import logging
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .core import MaskPolicy
from .formats import FORMATS
from .logging_setup import describe

logger = logging.getLogger(__name__)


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
    noun = FORMATS[extension].output_noun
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


def _mask_to_output(source: Path, output: Path, policy: MaskPolicy | None = None) -> BatchResult:
    extension = source.suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        return BatchResult(source, None, 0, {}, "Desteklenmeyen dosya biçimi.")

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".mask-data-", suffix=extension, dir=output.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    temporary.unlink()
    try:
        report = fmt.masker(source, temporary, policy=policy) if policy is not None else fmt.masker(source, temporary)
        os.replace(temporary, output)
        return BatchResult(source, output, int(report["redacted"]), dict(report["counts"]))
    except Exception as error:  # noqa: BLE001
        temporary.unlink(missing_ok=True)
        logger.exception("maskeleme başarısız: %s", source)
        return BatchResult(source, None, 0, {}, describe(error))


def mask_next_to_sources(
    sources: Iterable[Path],
    policy: MaskPolicy | None = None,
) -> list[BatchResult]:
    files = list(dict.fromkeys(Path(source).resolve() for source in sources))
    return [_mask_to_output(source, _available_sibling_output(source), policy=policy) for source in files]


def mask_many(
    sources: Iterable[Path],
    output_directory: Path,
    progress: Progress | None = None,
    workers: int = 1,
    policy: MaskPolicy | None = None,
) -> list[BatchResult]:
    files = list(dict.fromkeys(Path(source).resolve() for source in sources))
    output_directory = Path(output_directory).resolve()
    output_directory.mkdir(parents=True, exist_ok=True)

    if workers > 1 and len(files) > 1:
        counters: dict[str, int] = {}
        planned: list[tuple[int, Path, Path | None]] = []
        for index, source in enumerate(files):
            extension = source.suffix.lower()
            if extension in FORMATS:
                seq = counters.get(extension, 0) + 1
                counters[extension] = seq
                output = _available_output(output_directory, extension, seq)
                planned.append((index, source, output))
            else:
                planned.append((index, source, None))
        ordered: list[BatchResult | None] = [None] * len(files)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            future_map = {}
            for index, source, output in planned:
                if progress:
                    progress(index, len(files), None)
                if output is None:
                    res = BatchResult(source, None, 0, {}, "Desteklenmeyen dosya biçimi.")
                    ordered[index] = res
                    if progress:
                        progress(index, len(files), res)
                else:
                    future_map[pool.submit(_mask_to_output, source, output, policy)] = index
            for future in as_completed(future_map):
                idx = future_map[future]
                res = future.result()
                ordered[idx] = res
                if progress:
                    progress(idx, len(files), res)
        return [item for item in ordered if item is not None]

    results: list[BatchResult] = []
    counters = {}
    for index, source in enumerate(files):
        if progress:
            progress(index, len(files), None)
        extension = source.suffix.lower()
        if extension in FORMATS:
            output = _available_output(output_directory, extension, counters.get(extension, 0) + 1)
            result = _mask_to_output(source, output, policy=policy)
            if result.ok:
                counters[extension] = counters.get(extension, 0) + 1
        else:
            result = BatchResult(source, None, 0, {}, "Desteklenmeyen dosya biçimi.")
        results.append(result)
        if progress:
            progress(index, len(files), result)
    return results
