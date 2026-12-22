"""Where text may not go on a sheet because of the pictures it wraps around.

A picture's `shape` is a list of horizontal bands from top to bottom, each [left, right] as fractions of
the picture's width (the visible part of that band) or None where the band is fully transparent.

Paragraphs are broken line by line by us and fill every gap wide enough (`gaps`), so text runs on both
sides. Anything else (tables, fields, headings) moves aside as a whole, to the wider side: two staircases,
how far it is pushed in from the left edge of the text area and from the right, at every height. All in
mm, relative to the top-left corner of the text area.
"""

from __future__ import annotations

from typing import Any
from .text import N_

WRAPS = {"front": N_("In front of text"), "box": N_("Wrap text around the box"), "shape": N_("Wrap text around the shape")}
GAP = 3.0          # space kept between a picture and the text
MIN_LINE = 20.0    # narrower than this, text goes below the picture instead
BANDS = 48

Steps = list[tuple[float, float, float]]  # (top, bottom, how far in)


def clean_shape(raw: Any) -> list:
    if not isinstance(raw, list):
        return []
    out = []
    for band in raw[:200]:
        if (isinstance(band, (list, tuple)) and len(band) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and v == v for v in band)):
            left, right = sorted(max(0.0, min(1.0, float(v))) for v in band)
            out.append([round(left, 4), round(right, 4)])
        else:
            out.append(None)
    return out


def _spans(picture: dict) -> list[tuple[float, float, float, float]]:
    """(top, bottom, left, right) of each visible band, in paper mm, grown by the gap."""
    x, y, w, h = picture["x"], picture["y"], picture["w"], picture["h"]
    shape = picture.get("shape") if picture.get("wrap") == "shape" else None
    bands = shape or [[0.0, 1.0]]
    step = h / len(bands)
    pad = picture.get("pad", GAP)
    return [(y + i * step - pad / 2, y + (i + 1) * step + pad / 2, x + band[0] * w - pad, x + band[1] * w + pad)
            for i, band in enumerate(bands) if band is not None]


def blocked(pictures: list[dict], left: float, top: float, width: float, height: float) -> list[tuple]:
    """(top, bottom, left, right) of every stretch of the text area that pictures take up."""
    out = []
    for p in pictures:
        if p.get("wrap", "front") == "front":
            continue
        for a, b, x1, x2 in _spans(p):
            y1, y2, x1, x2 = max(0.0, a - top), min(height, b - top), max(0.0, x1 - left), min(width, x2 - left)
            if y2 > y1 and x2 > x1:
                out.append((round(y1, 2), round(y2, 2), round(x1, 2), round(x2, 2)))
    return out


def gaps(taken: list[tuple], width: float, top: float, bottom: float) -> list[tuple[float, float]]:
    """The free (from, to) stretches, left to right, for a line covering `top`..`bottom`."""
    out, at = [], 0.0
    for x1, x2 in sorted((x1, x2) for a, b, x1, x2 in taken if a < bottom and b > top):
        if x1 > at:
            out.append((at, x1))
        at = max(at, x2)
    return out + [(at, width)] if width > at else out


def _merge(raw: Steps) -> Steps:
    """Overlapping bands become one staircase: at each height, the furthest in of those covering it."""
    edges = sorted({v for top, bottom, _w in raw for v in (top, bottom)})
    out: Steps = []
    for top, bottom in zip(edges, edges[1:]):
        width = max((w for a, b, w in raw if a < bottom - 1e-6 and b > top + 1e-6), default=0.0)
        if width <= 0:
            continue
        if out and abs(out[-1][1] - top) < 1e-6 and abs(out[-1][2] - width) < 0.05:
            out[-1] = (out[-1][0], bottom, out[-1][2])
        else:
            out.append((top, bottom, width))
    return out


def staircases(pictures: list[dict], left: float, top: float, width: float, height: float) -> tuple[Steps, Steps]:
    """(from the left, from the right) for the pictures on one sheet, whose text area starts at (left, top)."""
    from_left: Steps = []
    from_right: Steps = []
    for p in pictures:
        if p.get("wrap", "front") == "front":
            continue
        spans = _spans(p)
        if not spans:
            continue
        # one side for the whole picture: the side its visible middle is nearer to is filled in
        middle = (min(s[2] for s in spans) + max(s[3] for s in spans)) / 2
        on_left = middle <= left + width / 2
        for a, b, x1, x2 in spans:
            y1, y2 = max(0.0, a - top), min(height, b - top)
            reach = (x2 - left) if on_left else (left + width - x1)
            if y2 > y1 and reach > 0:
                (from_left if on_left else from_right).append((round(y1, 2), round(y2, 2), round(min(width, reach), 2)))
    return _merge(from_left), _merge(from_right)


def rows(from_left: Steps, from_right: Steps) -> list[tuple[float, float, float]]:
    """(height, in from the left, in from the right), top to bottom without gaps, for laying out floats."""
    edges = sorted({0.0, *(v for steps in (from_left, from_right) for a, b, _w in steps for v in (a, b))})
    return [(round(b - a, 2), *insets(from_left, from_right, a + 0.001, b - 0.001)) for a, b in zip(edges, edges[1:])]


def insets(from_left: Steps, from_right: Steps, top: float, bottom: float) -> tuple[float, float]:
    """How far in from each side a line covering `top`..`bottom` must keep."""
    return (max((w for a, b, w in from_left if a < bottom and b > top), default=0.0),
            max((w for a, b, w in from_right if a < bottom and b > top), default=0.0))
