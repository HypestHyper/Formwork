"""Printing something big on ordinary paper: how large it must be, and how to cut it into sheets.

The size comes from the picture itself: mark two points, say how far apart they are in reality, and the
whole picture is scaled to match. Sheets overlap by a strip to glue on. All lengths in millimetres.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
MAX_SHEETS = 600


class PosterError(ValueError):
    pass


def to_mm(value: float, unit: str) -> float:
    return value * UNITS[unit]


def scale_from(a: tuple[float, float], b: tuple[float, float], length_mm: float) -> float:
    """Millimetres of reality per picture unit, from two points `length_mm` apart."""
    apart = math.dist(a, b)
    if apart < 1 or length_mm <= 0:
        raise PosterError("Pick two points that are apart, and a length above zero.")
    return length_mm / apart


@dataclass(frozen=True)
class Tile:
    number: int   # 1 = top left, then left to right, row by row
    row: int
    col: int
    x: float      # what part of the poster this sheet shows
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Plan:
    width: float          # of the whole poster
    height: float
    paper: tuple[float, float]  # as it will be printed (landscape already swapped)
    margin: float         # blank border the printer can't print
    overlap: float        # strip repeated on the neighbouring sheet, to glue on
    cols: int
    rows: int
    tiles: list[Tile]

    @property
    def landscape(self) -> bool:
        return self.paper[0] > self.paper[1]


def _count(length: float, usable: float, overlap: float) -> int:
    if length <= usable + 0.05:
        return 1
    return 1 + math.ceil((length - usable - 0.05) / (usable - overlap))


def plan(width: float, height: float, paper: tuple[float, float], margin: float = 7.0, overlap: float = 10.0,
         orientation: str = "auto") -> Plan:
    """Cut a `width` x `height` mm poster into sheets of `paper`. "auto" picks the way up with fewer sheets."""
    if not (width > 0 and height > 0 and math.isfinite(width) and math.isfinite(height)):
        raise PosterError("The size must be above zero.")
    short, long = min(paper), max(paper)
    ways = {"portrait": (short, long), "landscape": (long, short)}
    chosen = [ways[orientation]] if orientation in ways else list(ways.values())
    best = None
    for sheet in chosen:
        usable_w, usable_h = sheet[0] - 2 * margin, sheet[1] - 2 * margin
        if min(usable_w, usable_h) <= overlap + 10:
            raise PosterError("The margins and overlap leave no room on this paper.")
        cols, rows = _count(width, usable_w, overlap), _count(height, usable_h, overlap)
        if best is None or cols * rows < best[0] * best[1]:
            best = (cols, rows, sheet, usable_w, usable_h)
    cols, rows, sheet, usable_w, usable_h = best
    if cols * rows > MAX_SHEETS:
        raise PosterError(f"That would take {cols * rows} sheets (the limit is {MAX_SHEETS}). Check the length and unit.")
    tiles = []
    for r in range(rows):
        for c in range(cols):
            x, y = c * (usable_w - overlap), r * (usable_h - overlap)
            tiles.append(Tile(r * cols + c + 1, r, c, x, y, min(usable_w, width - x), min(usable_h, height - y)))
    return Plan(width, height, sheet, margin, overlap, cols, rows, tiles)


def describe(width: float, height: float) -> str:
    """"1.20 x 0.80 m" or "45.0 x 30.0 cm"."""
    if max(width, height) >= 1000:
        return f"{width / 1000:.2f} × {height / 1000:.2f} m"
    return f"{width / 10:.1f} × {height / 10:.1f} cm"
