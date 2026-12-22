"""Settings of single sheets: text shapes, own margins, where the page number sits, whether the template's
header and footer show. `Layout.pages` holds them under "1", "2", ... and under "all".

Shapes are polygons in millimetres from the paper's top-left corner; ellipses and freehand drawings are
stored as polygons too, so there is only one thing to flow text into.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

from .elements import clean_element, placed

MAX_POINTS = 400
MAX_SHEETS = 2000
Points = list[list[float]]


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and -50 <= v <= 1500


def clean_points(raw: Any) -> Points:
    """A polygon from a file we don't trust; [] when it isn't one."""
    if not isinstance(raw, list):
        return []
    points = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in raw[:MAX_POINTS]
              if isinstance(p, (list, tuple)) and len(p) == 2 and _finite(p[0]) and _finite(p[1])]
    return points if len(points) >= 3 else []


MAX_FRAMES = 60
FRAME_ALIGNS = ("left", "center", "right")


def clean_frame(raw: Any) -> dict | None:
    """A text shape from a file we don't trust."""
    from .richtext import clean_runs, safe_color  # here: richtext imports the model, which imports this module

    if not isinstance(raw, dict):
        return None
    points = clean_points(raw.get("points"))
    if not points:
        return None
    ident, size = raw.get("id"), raw.get("size")
    font = raw.get("font")
    text = raw["text"][:20_000] if isinstance(raw.get("text"), str) else ""
    return {
        "id": ident[:64] if isinstance(ident, str) and ident else uuid.uuid4().hex,
        "points": points,
        "text": text,
        "runs": clean_runs(raw.get("runs"), len(text)),
        "size": float(min(96, max(4, size))) if _finite(size) else 11.0,
        "align": raw.get("align") if raw.get("align") in FRAME_ALIGNS else "center",
        "valign": "top" if raw.get("valign") == "top" else "middle",
        "bold": raw.get("bold") is True, "italic": raw.get("italic") is True,
        "color": safe_color(raw.get("color") or "") or "",
        "font": font[:60] if isinstance(font, str) else "",
        "outline": raw.get("outline") is not False,
        "line": float(min(10, max(0.1, raw["line"]))) if _finite(raw.get("line")) else 0.3,   # outline thickness, mm
        "pad_in": float(min(30, max(0, raw["pad_in"]))) if _finite(raw.get("pad_in")) else 1.5,
        "pad_out": float(min(40, max(0, raw["pad_out"]))) if _finite(raw.get("pad_out")) else 3.0,
        "wrap": raw.get("wrap") is True,  # the page's text keeps out of it
        "image": _shape_image(raw.get("image")),
        "zoom": float(min(10, max(1, raw["zoom"]))) if _finite(raw.get("zoom")) else 1.0,   # of the picture inside
        "dx": float(min(1, max(-1, raw["dx"]))) if _finite(raw.get("dx")) else 0.0,         # and where it sits
        "dy": float(min(1, max(-1, raw["dy"]))) if _finite(raw.get("dy")) else 0.0,
        "continues": raw.get("continues") is True,  # what doesn't fit goes on into the next shape
        "block": raw["block"][:64] if isinstance(raw.get("block"), str) else "",  # id of a block it holds
        "more": [i[:64] for i in raw["more"][:20] if isinstance(i, str) and i] if isinstance(raw.get("more"), list) else [],
    }


def set_frame_text(frame: dict, text: str) -> None:
    """New words for a shape; bold and italic stay on the words they were on."""
    from .richtext import shift_runs

    frame["runs"] = shift_runs(frame["text"], text, frame["runs"])
    frame["text"] = text


def _shape_image(raw: Any) -> dict | None:
    from .elements import clean_picture  # elements imports this module's users

    found = clean_picture(raw) if isinstance(raw, dict) else None
    return {"mime": found["mime"], "data": found["data"]} if found else None


STACK_GAP = 3.0  # mm between blocks sharing a shape, as between blocks on the page


def contents(frame: dict) -> list[str]:
    """The ids of the blocks in a shape, top to bottom."""
    return [frame["block"], *frame.get("more", [])] if frame.get("block") else []


def let_go(frame: dict, ident: str) -> None:
    """Take one block out of a shape."""
    left = [i for i in contents(frame) if i != ident]
    frame["block"], frame["more"] = (left[0], left[1:]) if left else ("", [])


def held(layout) -> dict[str, tuple[int, dict]]:
    """{block id: (sheet, shape)} for the blocks that sit in a shape instead of in the text. Not with several
    copies a sheet: there they stay in the text."""
    if layout.copies_per_page > 1:
        return {}
    return {ident: (int(key), frame) for key, entry in layout.pages.items() if key != "all"
            for frame in entry.get("frames", []) if frame.get("block") for ident in contents(frame)}


def obstacles(pages: dict, pictures: list, parts: dict | None = None) -> list:
    """What flowing text keeps out of: the pictures, and every shape that says so, as pictures of its outline.
    `parts` is {shape id: [(sheet, top mm, height mm)]}: where its block really came out, over several sheets
    when a long table carries on."""
    out = list(pictures)
    free = {int(k) for k, v in pages.items() if k != "all" and v.get("free")}  # sheets without the shared shapes
    for key, entry in pages.items():
        n = 0 if key == "all" else int(key)  # 0 = every sheet but those in `not_on`
        for frame in entry.get("frames", []):
            if not frame.get("wrap"):
                continue
            x, y, w, h = box_of(frame["points"])
            if frame.get("block"):  # a table is a rectangle, whatever the shape around it
                for sheet, top, tall in (parts or {}).get(frame["id"]) or [(n, y, h)]:
                    out.append({"sheet": sheet, "x": x, "y": top, "w": w, "h": tall, "wrap": "box",
                                "pad": frame["pad_out"], "not_on": ()})
                continue
            bands = []
            for i in range(32):
                spans = spans_at(frame["points"], y + (i + 0.5) * h / 32)
                bands.append([(min(a for a, _b in spans) - x) / w, (max(b for _a, b in spans) - x) / w] if spans and w else None)
            out.append({"sheet": n, "x": x, "y": y, "w": w, "h": h, "wrap": "shape", "shape": bands,
                        "pad": frame["pad_out"], "not_on": free if n == 0 else ()})
    return out


def new_frame(points: Points, **settings: Any) -> dict:
    return clean_frame({"points": points, **settings})


def clean_pages(raw: Any) -> dict[str, dict]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict] = {}
    for key, value in list(raw.items())[:MAX_SHEETS]:
        if not (key == "all" or (isinstance(key, str) and key.isascii() and key.isdigit() and 0 < int(key) <= MAX_SHEETS)):
            continue
        if not isinstance(value, dict):
            continue
        kept: dict[str, Any] = {}
        frames = value.get("frames")
        if isinstance(frames, list):
            cleaned = [f for f in (clean_frame(r) for r in frames[:MAX_FRAMES]) if f]
            if cleaned:
                kept["frames"] = cleaned
        margins = value.get("margins")
        if isinstance(margins, (list, tuple)) and len(margins) == 4 and all(_finite(v) for v in margins):
            kept["margins"] = [round(float(min(100, max(0, v))), 2) for v in margins]
        number = value.get("number")
        if isinstance(number, (list, tuple)) and len(number) == 2 and all(_finite(v) for v in number):
            kept["number"] = [round(float(number[0]), 2), round(float(number[1]), 2)]
        if value.get("plain") is True:
            kept["plain"] = True
        if value.get("free") is True:  # none of the shapes that are on every page
            kept["free"] = True
        if kept:
            out[key] = kept
    return out


def frames_for(pages: dict, sheet: int) -> list[dict]:
    """The text shapes on one sheet: those on every page, then its own."""
    own = pages.get(str(sheet), {})
    every = [] if own.get("free") else pages.get("all", {}).get("frames", [])
    return [*every, *own.get("frames", [])]


def find_frame(pages: dict, ident: str) -> tuple[str, dict] | None:
    """(page key, frame) of the shape with this id."""
    for key, entry in pages.items():
        for frame in entry.get("frames", []):
            if frame["id"] == ident:
                return key, frame
    return None


def margins_for(pages: dict, sheet: int) -> tuple[float, ...] | None:
    """This sheet's own margins, or None for the usual ones."""
    own = pages.get(str(sheet), {}).get("margins")
    return tuple(own) if own else None


def is_plain(pages: dict, sheet: int) -> bool:
    return bool(pages.get(str(sheet), {}).get("plain"))


def set_page(pages: dict, key: str, **changes: Any) -> None:
    """Change one sheet's settings; None removes a setting."""
    entry = dict(pages.get(key, {}))
    for name, value in changes.items():
        if value is None or value is False and name in ("plain", "free"):
            entry.pop(name, None)
        else:
            entry[name] = value
    if entry:
        pages[key] = entry
    else:
        pages.pop(key, None)


def number_elements(layout, template_elements: list, sheet: int, width: float, height: float) -> list[dict]:
    """The page number(s) of one sheet, placed on its paper: the document's own if it has one, else the
    template's, moved where this sheet or the whole document puts them."""
    if layout.number:
        items = [dict(layout.number)]
    else:
        items = [placed(e, width, height) for e in template_elements if e["kind"] == "number"]
    spot = layout.pages.get(str(sheet), {}).get("number")
    if spot:
        for item in items:
            item["x"], item["y"] = spot
    return items


def default_number(width: float, height: float) -> dict:
    """A page number for a document whose template has none: bottom centre."""
    return clean_element({"kind": "number", "x": round((width - 40) / 2, 2), "y": height - 12, "w": 40, "h": 5,
                          "size": 9.5, "align": "center", "format": "{n} / {total}"})


# ------------------------------------------------------------------ shapes


def rectangle(x1: float, y1: float, x2: float, y2: float) -> Points:
    left, right, top, bottom = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
    return [[round(left, 2), round(top, 2)], [round(right, 2), round(top, 2)], [round(right, 2), round(bottom, 2)],
            [round(left, 2), round(bottom, 2)]]


def circle(x1: float, y1: float, x2: float, y2: float) -> Points:
    """A true circle: the drag's longer side is the diameter, growing the way it was dragged."""
    side = max(abs(x2 - x1), abs(y2 - y1))
    return ellipse(x1, y1, x1 + math.copysign(side, x2 - x1), y1 + math.copysign(side, y2 - y1))


def box_of(points: Points) -> tuple[float, float, float, float]:
    """(left, top, width, height) around a polygon."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def fitted(points: Points, left: float, top: float, width: float, height: float) -> Points:
    """The polygon moved and stretched into another box."""
    x, y, w, h = box_of(points)
    sx, sy = width / w if w else 1.0, height / h if h else 1.0
    return [[round(left + (px - x) * sx, 2), round(top + (py - y) * sy, 2)] for px, py in points]


def ellipse(x1: float, y1: float, x2: float, y2: float, steps: int = 72) -> Points:
    cx, cy, rx, ry = (x1 + x2) / 2, (y1 + y2) / 2, abs(x2 - x1) / 2, abs(y2 - y1) / 2
    return [[round(cx + rx * math.cos(2 * math.pi * i / steps), 2), round(cy + ry * math.sin(2 * math.pi * i / steps), 2)]
            for i in range(steps)]


def smooth_outline(points: Points, amount: int, step: float = 1.5) -> Points:
    """A hand-drawn closed outline with the jitter evened out (0..100). Evenly spaced first, so the result
    doesn't depend on how fast the pen moved; averaged around the loop, so start and end join up."""
    even: Points = []
    for a, b in zip(points, [*points[1:], points[0]]):
        n = max(1, int(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 / step))
        even += [[a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n] for i in range(n)]
    for _ in range(max(0, min(100, amount)) // 4):
        even = [[0.25 * a[0] + 0.5 * b[0] + 0.25 * c[0], 0.25 * a[1] + 0.5 * b[1] + 0.25 * c[1]]
                for a, b, c in zip([even[-1], *even[:-1]], even, [*even[1:], even[0]])]
    return even


def simplify(points: Points, tolerance: float = 0.8) -> Points:
    """Fewer points for a freehand line, none further than `tolerance` mm from what was drawn."""
    if len(points) < 3:
        return points
    keep = {0, len(points) - 1}
    todo = [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        length = math.hypot(bx - ax, by - ay)
        worst, at = 0.0, None
        for i in range(a + 1, b):
            px, py = points[i]
            d = (abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length) if length else math.hypot(px - ax, py - ay)
            if d > worst:
                worst, at = d, i
        if at is not None and worst > tolerance:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [points[i] for i in sorted(keep)][:MAX_POINTS]


def spans_at(points: Points, y: float) -> list[tuple[float, float]]:
    """Where the line at height `y` is inside the polygon (even-odd rule)."""
    xs = []
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        if (y1 <= y) != (y2 <= y):
            xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    xs.sort()
    return list(zip(xs[::2], xs[1::2]))
