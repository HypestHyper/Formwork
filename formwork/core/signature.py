"""A drawn signature: the pen strokes as they were drawn, plus how to smooth and how thick to ink them.

The strokes are kept (so the sliders can be changed later) and turned into SVG for printing and export.
"""

from __future__ import annotations

from typing import Any

MAX_STROKES = 400
MAX_POINTS = 12_000  # in total
SMOOTH_MAX = 10
THICKNESS = (0.6, 10.0)


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return float(min(hi, max(lo, v)))


def clean_drawing(raw: Any) -> dict[str, Any] | None:
    """A drawing from a file we don't trust; None if there is nothing in it."""
    if not isinstance(raw, dict) or not isinstance(raw.get("strokes"), list):
        return None
    strokes, total = [], 0
    for stroke in raw["strokes"][:MAX_STROKES]:
        if not isinstance(stroke, list):
            continue
        points = [[round(_num(p[0], -5000, 5000, 0), 1), round(_num(p[1], -5000, 5000, 0), 1)]
                  for p in stroke[: MAX_POINTS - total] if isinstance(p, (list, tuple)) and len(p) == 2]
        if points:
            strokes.append(points)
            total += len(points)
    if not strokes:
        return None
    return {"strokes": strokes, "smooth": int(_num(raw.get("smooth"), 0, SMOOTH_MAX, 4)),
            "thickness": round(_num(raw.get("thickness"), *THICKNESS, 2.6), 1)}


def smooth(points: list, amount: int) -> list[tuple[float, float]]:
    """Even out the hand's jitter: repeated neighbour averaging, ends kept where they are."""
    out = [(float(x), float(y)) for x, y in points]
    for _ in range(amount * 2):
        if len(out) < 3:
            break
        out = [out[0], *((0.25 * a[0] + 0.5 * b[0] + 0.25 * c[0], 0.25 * a[1] + 0.5 * b[1] + 0.25 * c[1])
                         for a, b, c in zip(out, out[1:], out[2:])), out[-1]]
    return out


def curves(drawing: dict[str, Any]) -> list[list[tuple[float, float]]]:
    return [smooth(s, drawing["smooth"]) for s in drawing["strokes"]]


def bounds(drawing: dict[str, Any]) -> tuple[float, float, float, float]:
    """(x, y, width, height) of the ink, with room for the pen's width."""
    points = [p for stroke in curves(drawing) for p in stroke]
    pad = drawing["thickness"]
    x1, y1 = min(p[0] for p in points) - pad, min(p[1] for p in points) - pad
    x2, y2 = max(p[0] for p in points) + pad, max(p[1] for p in points) + pad
    return x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1)


def _path(points: list[tuple[float, float]]) -> str:
    x, y = points[0]
    d = f"M{x:.1f} {y:.1f}"
    if len(points) == 1:
        return d + " l0.1 0"  # a dot
    for (ax, ay), (bx, by) in zip(points[1:], points[2:]):
        d += f" Q{ax:.1f} {ay:.1f} {(ax + bx) / 2:.1f} {(ay + by) / 2:.1f}"  # round the corners between samples
    x, y = points[-1]
    return d + f" L{x:.1f} {y:.1f}"


def to_svg(drawing: dict[str, Any], color: str = "#000000") -> str:
    """A standalone SVG cropped to the ink, with a transparent background."""
    x, y, w, h = bounds(drawing)
    paths = "".join(f'<path d="{_path(s)}"/>' for s in curves(drawing))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="{x:.1f} {y:.1f} {w:.1f} {h:.1f}">'
            f'<g fill="none" stroke="{color}" stroke-width="{drawing["thickness"]}" stroke-linecap="round" '
            f'stroke-linejoin="round">{paths}</g></svg>')
