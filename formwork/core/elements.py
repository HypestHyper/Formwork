"""Things placed freely on a sheet: a template's elements and a document's pictures.

All positions and sizes are millimetres from the top-left corner of the paper; font sizes are points.
Items are plain dicts so they round-trip through JSON. Nothing here trusts what it is given.

A template is designed on A4 (DESIGN). On other paper, `placed` keeps each element by the edge it is
nearest to, and stretches the ones that span the page.
"""

from __future__ import annotations

import base64
import binascii
import re
import uuid
from typing import Any

from .wrap import GAP, WRAPS, clean_shape
from .text import N_

DESIGN = (210.0, 297.0)
KINDS = ("text", "image", "line", "box", "number")
PAGES = {"all": N_("Every page"), "first": N_("First page only"), "rest": N_("All but the first")}
ALIGNS = ("left", "center", "right")
NUMBER_FORMATS = {"{n} / {total}": "1 / 3", "{n}": "1", "Page {n} of {total}": "Page 1 of 3", "- {n} -": "- 1 -",
                  "Pagina {n} din {total}": "Pagina 1 din 3"}
MAX_ELEMENTS = 200
MAX_PICTURES = 100
MAX_PICTURE_BYTES = 5_000_000
PICTURE_MIMES = ("image/png", "image/svg+xml", "image/jpeg")
LINE_SPACING = 1.35
BASELINE = 0.86  # baseline of the first line below the top of a text box, as a share of the font size
PT_MM = 25.4 / 72


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return float(min(hi, max(lo, v)))


def _str(v: Any, limit: int) -> str:
    return v[:limit] if isinstance(v, str) else ""


def clean_element(raw: Any) -> dict[str, Any] | None:
    """An element from a file we don't trust; None if it makes no sense."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    from .richtext import safe_color  # here: richtext imports the model, which imports this module

    kind = raw["kind"]
    item: dict[str, Any] = {
        "kind": kind,
        "x": round(_num(raw.get("x"), -50, 1500, 20), 2), "y": round(_num(raw.get("y"), -50, 1500, 20), 2),
        "w": round(_num(raw.get("w"), 0.2, 1500, 40), 2), "h": round(_num(raw.get("h"), 0.2, 1500, 8), 2),
        "pages": raw.get("pages") if raw.get("pages") in PAGES else "all",
    }
    align = raw.get("align") if raw.get("align") in ALIGNS else "left"
    if kind in ("text", "number"):
        item.update(size=round(_num(raw.get("size"), 4, 96, 10), 2), bold=raw.get("bold") is True,
                    italic=raw.get("italic") is True, align=align, color=safe_color(raw.get("color") or "") or "")
        if kind == "text":
            item["text"] = _str(raw.get("text"), 2000)
        else:
            item["format"] = _str(raw.get("format"), 60) or "{n} / {total}"
    elif kind == "image":
        asset = raw.get("asset")
        if not isinstance(asset, str) or not asset:
            return None
        item.update(asset=asset[:64], align=align)
    return item


def clean_elements(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [item for item in (clean_element(r) for r in raw[:MAX_ELEMENTS]) if item]


def placed(item: dict[str, Any], width: float, height: float) -> dict[str, Any]:
    """The element as it falls on paper of `width` x `height`."""
    dw, dh = DESIGN
    out = dict(item)
    if width != dw:
        if item["w"] > dw / 2:
            out["w"] = max(1.0, item["w"] + width - dw)
        else:
            middle = item["x"] + item["w"] / 2
            out["x"] = item["x"] + (0 if middle < dw / 3 else width - dw if middle > 2 * dw / 3 else (width - dw) / 2)
    if height != dh and item["y"] + item["h"] / 2 > dh / 2:
        out["y"] = item["y"] + height - dh
    return out


def on_sheet(item: dict[str, Any], sheet: int) -> bool:
    """Whether an element shows on the `sheet`th sheet (1 = the first)."""
    where = item.get("pages", "all")
    return where == "all" or (where == "first") == (sheet == 1)


def number_text(fmt: str, number: tuple[int, int] | None) -> str:
    """What a page-number element says; "" on a sheet that isn't numbered. Only {n} and {total} are replaced."""
    if number is None:
        return ""
    return fmt.replace("{n}", str(number[0])).replace("{total}", str(number[1]))


def sheet_numbers(count: int, number_from: int = 1, unnumbered: list[int] | None = None,
                  start: int = 1) -> list[tuple[int, int] | None]:
    """(number, highest number) for each of `count` sheets, or None for a sheet left unnumbered.

    Sheets before `number_from` and those listed in `unnumbered` (1 = first) are skipped; the others count
    up from `start`.
    """
    skip = set(unnumbered or [])
    numbered = [s for s in range(1, count + 1) if s >= number_from and s not in skip]
    last = start + len(numbered) - 1
    given = {s: (start + i, last) for i, s in enumerate(numbered)}
    return [given.get(s) for s in range(1, count + 1)]


# ------------------------------------------------------------------ pictures on a document

_BASE64 = re.compile(r"[A-Za-z0-9+/]*={0,2}")


def sniff_picture(data: bytes) -> str | None:
    """"image/png", "image/jpeg" or "image/svg+xml" from the content itself, else None."""
    if not data or len(data) > MAX_PICTURE_BYTES:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    head = data[:4000].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"<") and b"<svg" in head and b"<!ENTITY" not in data:
        return "image/svg+xml"
    return None


def clean_picture(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("mime") not in PICTURE_MIMES:
        return None
    data = raw.get("data")
    if not isinstance(data, str) or not data or len(data) > MAX_PICTURE_BYTES * 2 or not _BASE64.fullmatch(data):
        return None
    try:
        if sniff_picture(base64.b64decode(data)) != raw["mime"]:
            return None
    except (binascii.Error, ValueError):
        return None
    ident = raw.get("id")
    return {
        "id": ident[:64] if isinstance(ident, str) and ident else uuid.uuid4().hex,
        "mime": raw["mime"], "data": data,
        "sheet": int(_num(raw.get("sheet"), 1, 2000, 1)),
        "x": round(_num(raw.get("x"), -50, 1500, 20), 2), "y": round(_num(raw.get("y"), -50, 1500, 20), 2),
        "w": round(_num(raw.get("w"), 3, 1500, 45), 2), "h": round(_num(raw.get("h"), 1, 1500, 15), 2),
        "filled_only": raw.get("filled_only") is not False,  # a signature is written in: not on blank copies
        "wrap": raw.get("wrap") if raw.get("wrap") in WRAPS else "front",
        "shape": clean_shape(raw.get("shape")),
        "pad": round(_num(raw.get("pad"), 0, 40, GAP), 2),      # space text keeps around it, when wrapping
        "frame": round(_num(raw.get("frame"), 0, 10, 0), 2),    # outline thickness, 0 = none
        "color": raw["color"] if isinstance(raw.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", raw["color"]) else "#000000",
        "radius": round(_num(raw.get("radius"), 0, 300, 0), 2),  # rounded corners
        "free": raw.get("free") is True,                          # stretched: proportions not kept
        "role": raw.get("role") if raw.get("role") in ("signature", "photo") else
                ("photo" if raw.get("filled_only") is False else "signature"),
    }


def new_picture(data: bytes, mime: str, sheet: int, x: float, y: float, w: float, ratio: float,
                filled_only: bool = True, wrap: str = "front", shape: list | None = None) -> dict[str, Any]:
    """A picture `w` mm wide whose height follows its own shape (`ratio` = height / width)."""
    return {"id": uuid.uuid4().hex, "mime": mime, "data": base64.b64encode(data).decode("ascii"), "sheet": sheet,
            "x": round(x, 2), "y": round(y, 2), "w": round(w, 2), "h": round(w * ratio, 2), "filled_only": filled_only,
            "wrap": wrap, "shape": clean_shape(shape), "pad": GAP, "frame": 0.0, "color": "#000000", "radius": 0.0,
            "free": False, "role": "signature" if filled_only else "photo"}
