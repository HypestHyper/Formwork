"""What Word puts under Design > Page background: a page colour, a border round the page and a watermark.

Stored in `Layout.decor` as plain data, the same on every sheet of the document; drawn by
render/overlay.decor_svg (print) and ui/pagepaint.decor (screen).
"""

from __future__ import annotations

import re
from typing import Any

_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def safe_color(value: Any) -> str:  # (as richtext.safe_color, which imports model: no import loop)
    return value.lower() if isinstance(value, str) and _COLOR.fullmatch(value) else ""

BORDER_STYLES = ("solid", "dashed", "dotted", "double")


def _num(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return default if v != v else max(lo, min(hi, v))  # NaN -> default


def clean_decor(raw: Any) -> dict | None:
    """From a file we don't trust; None when there is nothing to draw."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    color = safe_color(raw.get("color"))
    if color and color != "#ffffff":
        out["color"] = color
    border = raw.get("border")
    if isinstance(border, dict):
        out["border"] = {"width": _num(border.get("width"), 0.1, 6.0, 0.5),
                         "color": safe_color(border.get("color")) or "#000000",
                         "inset": _num(border.get("inset"), 0.0, 40.0, 8.0),
                         "style": border.get("style") if border.get("style") in BORDER_STYLES else "solid"}
    mark = raw.get("watermark")
    if isinstance(mark, dict) and isinstance(mark.get("text"), str) and mark["text"].strip():
        out["watermark"] = {"text": mark["text"].strip()[:60],
                            "color": safe_color(mark.get("color")) or "#888888",
                            "opacity": _num(mark.get("opacity"), 0.05, 1.0, 0.18),
                            "diagonal": mark.get("diagonal") is not False}
    return out or None


def watermark_size(text: str, width: float, height: float, diagonal: bool) -> float:
    """Font size in mm so the words span about 3/4 of the page (diagonally or across)."""
    room = ((width ** 2 + height ** 2) ** 0.5 if diagonal else width) * 0.72
    return max(8.0, min(room / max(1, len(text)) * 1.6, height / 4))


def watermark_angle(width: float, height: float, diagonal: bool) -> float:
    """Degrees, counter-clockwise from the bottom-left to the top-right corner."""
    import math
    return -math.degrees(math.atan2(height, width)) if diagonal else 0.0


def border_lines(border: dict) -> list[tuple[float, float]]:
    """(inset of the line's middle, its width) for each line of a border: two thin ones for "double"."""
    w, inset = border["width"], border["inset"]
    if border["style"] == "double":
        thin = max(0.1, w / 3)
        return [(inset + thin / 2, thin), (inset + w - thin / 2, thin)]
    return [(inset + w / 2, w)]
