"""Where holes, staples and folds go on a sheet, and how far text must stay from them.

Everything is in millimetres from the top-left corner of the paper.

Sources: two holes follow ISO 838 (6 mm, 80 mm apart, 12 mm from the edge); four holes add one more at
80 mm above and below ("888"); three holes are the North American custom (108 mm apart, 12.7 mm in).
Fold marks "DIN A/B" are the DIN 5008 positions for window envelopes. The distances can all be changed
per template, for punches and staplers that differ.

A folded corner: the paper is folded along a diagonal from (0, c) to (c, 0). The flap lands on the
mirror triangle, so between them the whole c x c square in the corner gets covered and text must stay
out of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from .text import N_

BINDINGS = {  # holes
    "": N_("No holes"),
    "holes2": N_("2 punched holes (ISO 838)"),
    "holes4": N_("4 punched holes (888)"),
    "holes3": N_("3 punched holes (US ring binder)"),
    "spiral": N_("Spiral or comb binding"),
}
STAPLES = {
    "": N_("No staple"),
    "staple": N_("One staple, top left corner"),
    "fold-corner": N_("Corner folded over and stapled"),
    "staple-left": N_("Two staples, left edge"),
    "staple-top": N_("Two staples, top edge"),
}
FOLDS = {
    "": N_("No fold marks"),
    "din-a": N_("Window envelope, DIN A (87 and 192 mm)"),
    "din-b": N_("Window envelope, DIN B (105 and 210 mm)"),
    "half": N_("Fold in half"),
    "thirds": N_("Fold in three"),
    "custom": N_("At a height you choose"),
}

MIN_MARGIN = 5.0  # most printers can't print closer to the edge than this
HOLE_INSET = {"holes2": 12.0, "holes4": 12.0, "holes3": 12.7, "spiral": 6.0}  # edge to hole centre
HOLE_RADIUS = {"holes2": 3.0, "holes4": 3.0, "holes3": 4.0, "spiral": 1.8}
STAPLE_INSET = {"staple": 11.0, "fold-corner": 13.0, "staple-left": 6.0, "staple-top": 6.0}


@dataclass(frozen=True)
class Binding:
    """How a sheet is held together. Zero distances mean "the usual one"."""

    holes: str = ""
    staple: str = ""
    fold: str = ""
    hole_inset: float = 0.0   # edge of the paper to the centre of a hole
    hole_gap: float = 5.0     # edge of a hole to the nearest text
    staple_inset: float = 0.0
    corner: float = 25.0      # how much of the corner folds over (length along each edge)
    fold_at: float = 99.0     # for fold == "custom"

    @property
    def inset(self) -> float:
        return self.hole_inset or HOLE_INSET.get(self.holes, 0.0)

    @property
    def pin(self) -> float:
        return self.staple_inset or STAPLE_INSET.get(self.staple, 0.0)


@dataclass(frozen=True)
class Marks:
    holes: list[tuple[float, float, float]]          # centre x, y, radius
    staples: list[tuple[float, float, float, float]]  # x1, y1, x2, y2
    creases: list[tuple[float, float, float, float]]  # a corner to fold over
    folds: list[float]                                # heights of the fold marks at the left edge


def marks(b: Binding, width: float, height: float) -> Marks:
    mid = height / 2
    x, r = b.inset, HOLE_RADIUS.get(b.holes, 0.0)
    holes: list[tuple[float, float, float]] = []
    staples: list[tuple[float, float, float, float]] = []
    creases: list[tuple[float, float, float, float]] = []
    offsets = {"holes2": (-40, 40), "holes4": (-120, -40, 40, 120), "holes3": (-108, 0, 108)}.get(b.holes)
    if offsets:
        holes = [(x, mid + dy, r) for dy in offsets]
    elif b.holes == "spiral":
        count = int((height - 16) // 8.5)
        start = (height - count * 8.5) / 2 + 4.25
        holes = [(x, start + i * 8.5, r) for i in range(count)]
    p = b.pin
    if b.staple in ("staple", "fold-corner"):  # across the corner, centred `pin` from both edges
        staples = [(p - 4, p + 4, p + 4, p - 4)]
        if b.staple == "fold-corner":
            creases = [(0.0, b.corner, b.corner, 0.0)]
    elif b.staple == "staple-left":
        staples = [(p, height * q - 6, p, height * q + 6) for q in (0.25, 0.75)]
    elif b.staple == "staple-top":
        staples = [(width * q - 6, p, width * q + 6, p) for q in (0.25, 0.75)]
    holes = [h for h in holes if h[2] < h[1] < height - h[2]]  # small paper takes only what fits
    folds = {"din-a": [87.0, 192.0], "din-b": [105.0, 210.0], "half": [mid], "thirds": [height / 3, 2 * height / 3],
             "custom": [b.fold_at]}.get(b.fold, [])
    return Marks(holes, staples, creases, [y for y in folds if 5 < y < height - 5])


def clearance(b: Binding) -> tuple[float, float, float, float]:
    """How far text must stay from each edge: (top, right, bottom, left)."""
    top = left = 0.0
    if b.holes:
        left = b.inset + HOLE_RADIUS[b.holes] + b.hole_gap
    if b.staple == "staple":
        top, left = max(top, b.pin + 7), max(left, b.pin + 4)
    elif b.staple == "fold-corner":
        # the whole corner square gets covered, so text starts below it (or the staple, if that reaches further)
        top = max(top, b.corner + 2, b.pin + 7)
    elif b.staple == "staple-left":
        left = max(left, b.pin + 9)
    elif b.staple == "staple-top":
        top = max(top, b.pin + 9)
    return top, 0.0, 0.0, left


def keep_clear(b: Binding, margins: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """`margins` widened so that text can't sit where holes or staples go, or where printers can't reach."""
    return tuple(max(m, n, MIN_MARGIN) for m, n in zip(margins, clearance(b)))  # type: ignore[return-value]
