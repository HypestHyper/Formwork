"""Lay the text of drawn shapes out, line by line, inside their outlines.

One layout for the screen and the PDF: both get the same lines at the same places. Units are CSS pixels
(96 per inch), measured from the paper's top-left corner.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import gi

gi.require_version("Pango", "1.0")
from gi.repository import Pango  # noqa: E402

from ..core.pages import box_of, spans_at
from .linebreak import Line, lay_out

PX = 96 / 25.4  # per mm
PAD_MM = 1.5    # between the outline and the text
_GENERIC = {"sans-serif": "Sans", "serif": "Serif", "monospace": "Monospace"}


@dataclass
class Laid:
    frame: dict
    lines: list[Line] = field(default_factory=list)  # x, y relative to the paper, in px
    size_px: float = 14.0
    family: str = "sans-serif"
    overflow: str = ""  # text that didn't fit anywhere
    runs: list = field(default_factory=list)  # bold/italic/underlined words of the text laid out here


def _inside(points, left: float, width: float, top: float, pad: float = PAD_MM):
    """gaps(a, b) for a line covering a..b below `top` (all px): the widest stretch inside the shape."""
    def gaps(a: float, b: float) -> list[tuple[float, float]]:
        spans = [(left, left + width)]
        for y in (a + 0.5, (a + b) / 2, b - 0.5):
            here = [(x1 * PX, x2 * PX) for x1, x2 in spans_at(points, (top + y) / PX)]
            spans = [(max(p, r), min(q, s)) for p, q in spans for r, s in here if min(q, s) > max(p, r)]
        x1, x2 = max(spans, key=lambda s: s[1] - s[0], default=(left, left))
        x1, x2 = x1 + pad * PX, x2 - pad * PX
        return [(x1 - left, x2 - left)] if x2 > x1 else []

    return gaps


def lay_frame(frame: dict, text: str, family: str, runs: list) -> tuple[Laid, str]:
    """(what fits in this shape, what is left over)."""
    x, y, w, h = box_of(frame["points"])
    left, top, width, height = x * PX, y * PX, w * PX, h * PX
    size = frame["size"] * 96 / 72
    first = (frame["font"] or family).split(",")[0].strip().strip('"')
    font = Pango.FontDescription()
    font.set_family(_GENERIC.get(first, first))
    font.set_absolute_size(size * Pango.SCALE)
    if frame["bold"]:
        font.set_weight(Pango.Weight.BOLD)
    if frame["italic"]:
        font.set_style(Pango.Style.ITALIC)
    line_h = size * 1.3
    pad = frame["pad_in"]
    narrow = min(size * 3, width * 0.4)

    def run(offset: float):
        at = _inside(frame["points"], left, width, top + offset, pad)
        return lay_out(text, font, runs, frame["align"], width, narrow, at, line_h=line_h,
                       limit=height - offset - pad * PX / 2)

    offset = 0.0
    lines, used, cut = run(offset)
    if frame["valign"] == "middle" and cut is None and lines:
        # a shape's width depends on the height, so move down and lay out again until it sits in the middle
        for _ in range(4):
            want = max(0.0, (height - (lines[-1].y + line_h - lines[0].y)) / 2)
            tried = run(want)
            if tried[2] is not None:  # too low to hold it all: not as far down
                want = (offset + want) / 2
                tried = run(want)
            if tried[2] is not None:
                break
            offset, (lines, used, cut) = want, tried
    for line in lines:
        line.x += left
        line.y += top + offset
    rest = "" if cut is None else text[cut:]
    return Laid(frame, lines if text.strip() else [], size, frame["font"] or family, runs=runs), rest


def lay_frames(frames: list[dict], family: str = "sans-serif") -> list[Laid]:
    """All the shapes of one sheet; text a shape can't hold goes on into the next one if it says so."""
    out: list[Laid] = []
    carried, carried_runs = "", []
    for frame in frames:
        text, runs = frame["text"], frame["runs"]
        if carried:
            shift = len(carried) + 1
            runs = carried_runs + ([[a + shift, b + shift, k] for a, b, k in runs] if text.strip() else [])
            text = carried + ("\n" + text if text.strip() else "")
        laid, rest = lay_frame(frame, text, family, runs)
        carried = rest if frame["continues"] else ""
        cut = len(text) - len(carried)
        carried_runs = [[max(0, a - cut), b - cut, k] for a, b, k in runs if carried and b > cut]
        laid.overflow = "" if frame["continues"] else rest
        out.append(laid)
    if carried and out:
        out[-1].overflow = carried
    return out
