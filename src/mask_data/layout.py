from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

Rect = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class TextBox:
    start: int
    end: int
    page: int
    rect: Rect
    row: int
    conf: float = -1.0


def group_by_row(boxes: list[TextBox]) -> dict[tuple[int, int], list[TextBox]]:
    rows: dict[tuple[int, int], list[TextBox]] = defaultdict(list)
    for box in boxes:
        rows[box.page, box.row].append(box)
    return rows


def group_rectangles(finding, boxes: list[TextBox], mode: str = "inset") -> list[tuple[int, Rect]]:
    grouped: dict[tuple[int, int], list[Rect]] = defaultdict(list)
    for box in boxes:
        if finding.start < box.end and box.start < finding.end:
            grouped[box.page, box.row].append(box.rect)
    result = []
    for (page, _row), rects in grouped.items():
        if mode == "pad":
            # Raster redaction must cover the whole glyph: pad outward, never inset.
            y0 = min(rect[1] - (rect[3] - rect[1]) * 0.25 for rect in rects)
            y1 = max(rect[3] + (rect[3] - rect[1]) * 0.25 for rect in rects)
        else:
            y0 = min(rect[1] + (rect[3] - rect[1]) * 0.15 for rect in rects)
            y1 = max(rect[3] - (rect[3] - rect[1]) * 0.15 for rect in rects)
        result.append((page, (min(rect[0] for rect in rects), y0, max(rect[2] for rect in rects), y1)))
    return result
