"""Find ruled lines (table borders, underlines) in a bitmap, using only byte operations.

Rows are scanned with regular expressions over the raw bytes (C speed), so no numpy or OpenCV is needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Iterator

from .image import Bitmap

MAX_THICKNESS = 14  # px: thicker dark areas are shapes or text, not rules


@dataclass
class Seg:
    """A straight rule. For horizontal ones pos=y and a..b is the x range; for vertical ones pos=x and a..b is y."""

    pos: float
    a: int
    b: int
    thick: int

    @property
    def length(self) -> int:
        return self.b - self.a


def _runs(lines: Iterable[bytes], min_len: int, gap: int) -> list[Seg]:
    close = re.compile(rb"(?<=\x00)\xff{1,%d}(?=\x00)" % gap)
    run = re.compile(rb"\x00{%d,}" % min_len)
    open_: list[list] = []           # [y_last, a, b, y_first] for segments still growing
    done: list[Seg] = []
    for y, row in enumerate(lines):
        row = close.sub(lambda m: b"\x00" * len(m.group()), row)
        found = [(m.start(), m.end()) for m in run.finditer(row)]
        still: list[list] = []
        used = set()
        for a, b in found:
            for seg in open_:
                if seg[0] == y - 1 and id(seg) not in used and min(b, seg[2]) - max(a, seg[1]) >= 0.7 * min(b - a, seg[2] - seg[1]):
                    seg[0], seg[1], seg[2] = y, min(a, seg[1]), max(b, seg[2])
                    used.add(id(seg))
                    still.append(seg)
                    break
            else:
                still.append([y, a, b, y])
        for seg in open_:
            if id(seg) not in used:
                done.append(Seg((seg[3] + seg[0]) / 2, seg[1], seg[2], seg[0] - seg[3] + 1))
        open_ = still
    for seg in open_:
        done.append(Seg((seg[3] + seg[0]) / 2, seg[1], seg[2], seg[0] - seg[3] + 1))
    return [s for s in done if s.thick <= MAX_THICKNESS]


def horizontal(bitmap: Bitmap, min_len: int | None = None, gap: int = 3) -> list[Seg]:
    # (strict ink: with the loose threshold, dense text rows produce false horizontal rules)
    w, h, ink = bitmap.width, bitmap.height, bitmap.ink
    min_len = min_len or max(30, w // 28)
    return _runs((ink[y * w:(y + 1) * w] for y in range(h)), min_len, gap)


def vertical(bitmap: Bitmap, min_len: int | None = None, gap: int = 6) -> list[Seg]:
    w, h, ink = bitmap.width, bitmap.height, bitmap.line_ink or bitmap.ink
    min_len = min_len or max(30, h // 40)
    return _runs((ink[x::w] for x in range(w)), min_len, gap)


def line_rects(h: list[Seg], v: list[Seg]) -> Iterator[tuple[int, int, int, int]]:
    """Pixel rectangles covering each rule, for masking before OCR."""
    for s in h:
        t = max(1, s.thick) / 2
        yield (s.a, int(s.pos - t), s.b, int(s.pos + t) + 1)
    for s in v:
        t = max(1, s.thick) / 2
        yield (int(s.pos - t), s.a, int(s.pos + t) + 1, s.b)
