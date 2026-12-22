"""A page reproduced exactly: every piece of text, fill-in spot, rule, picture and table at its own position.

All positions and sizes are millimetres from the top-left corner of the block; font sizes are points.
Items are plain dicts so the block round-trips through JSON like any other.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from .blocks import TableBlock
from .model import Block, TextField, clamp, register_block
from .modes import ResolveContext
from .richtext import safe_color
from .signature import clean_drawing

KINDS = ("text", "field", "line", "image", "table")
MAX_ITEMS = 3000
MAX_PNG = 2_000_000  # characters of base64
_BASE64 = re.compile(r"[A-Za-z0-9+/]*={0,2}")
FIELD_FORMATS = ("text", "date", "time")
DATE = re.compile(r"\s*(\d{1,2}[./-]\d{1,2}[./-](\d{2}|\d{4})|\d{4}-\d{1,2}-\d{1,2})\s*")
TIME = re.compile(r"\s*([01]?\d|2[0-3])[:h.][0-5]\d(\s*[ap]\.?m\.?)?\s*", re.I)
_DATE_WORD = re.compile(r"\b(data|date|datum|zi|ziua)\b", re.I)
_TIME_WORD = re.compile(r"\b(ora|time|hour|uhr|heure)\b", re.I)


def guess_format(value: str, label: str = "") -> str:
    """"date", "time" or "text", from what is written and what it is called."""
    if value and DATE.fullmatch(value):
        return "date"
    if value and TIME.fullmatch(value) and not DATE.fullmatch(value) and (":" in value or _TIME_WORD.search(label)):
        return "time"
    if not value and _DATE_WORD.search(label):
        return "date"
    if not value and _TIME_WORD.search(label):
        return "time"
    return "text"


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return float(clamp(v, lo, hi))


def clean_item(raw: Any) -> dict[str, Any] | None:
    """An item from a file we don't trust, with only sane values; None if it makes no sense."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    kind = raw["kind"]
    item: dict[str, Any] = {"kind": kind, "x": _num(raw.get("x"), -50, 1000, 0), "y": _num(raw.get("y"), -50, 1000, 0),
                            "w": _num(raw.get("w"), 0.1, 1000, 10)}
    if kind in ("text", "field", "table"):
        item["size"] = _num(raw.get("size"), 3, 96, 10)
    if kind in ("line", "image", "table"):
        item["h"] = _num(raw.get("h"), 0.05, 1000, 0.2)
    if kind in ("text", "field"):  # formatting beyond size is only stored when set
        for flag in ("bold", "italic", "underline"):
            if raw.get(flag) is True:
                item[flag] = True
        if safe_color(raw.get("color")):
            item["color"] = safe_color(raw["color"])
        if isinstance(raw.get("font"), str) and raw["font"]:
            item["font"] = raw["font"][:80]
    if kind == "text":
        item["text"] = raw["text"] if isinstance(raw.get("text"), str) else ""
        item["bold"] = raw.get("bold") is True
    elif kind == "field":
        item["value"] = raw["value"] if isinstance(raw.get("value"), str) else ""
        item["format"] = raw["format"] if raw.get("format") in FIELD_FORMATS else "text"
    elif kind == "image" and clean_drawing(raw.get("drawing")):  # a signature drawn in the app
        item["drawing"], item["png"] = clean_drawing(raw["drawing"]), ""
        item["filled_only"] = True
    elif kind == "image":
        png = raw.get("png")
        if not isinstance(png, str) or len(png) > MAX_PNG or not _BASE64.fullmatch(png):
            return None
        item["png"], item["filled_only"] = png, raw.get("filled_only") is True
    elif kind == "table":
        data = raw.get("table")
        if not isinstance(data, dict):
            return None
        item["table"] = TableBlock.from_dict(data).to_dict()
        rows = raw.get("rows_mm")
        item["rows_mm"] = [_num(v, 1, 500, 6) for v in rows[:500]] if isinstance(rows, list) else []
        for key in ("head_align", "body_align"):
            vals = raw.get(key)
            item[key] = [v if v in ("left", "center", "right") else "left" for v in vals[:200]] if isinstance(vals, list) else []
        cells = raw.get("printed")
        item["printed"] = [[int(c[0]), int(c[1])] for c in cells[:5000]
                           if isinstance(c, list) and len(c) == 2 and all(isinstance(n, int) and 0 <= n < 10_000 for n in c)] \
            if isinstance(cells, list) else []
    return item


@register_block
@dataclass
class ExactBlock(Block):
    type = "exact"
    full_page = True  # no margins, gaps or flow around it

    width_mm: float = 210.0
    height_mm: float = 296.0
    items: list[dict] = field(default_factory=list)
    picture_mm: list[float] = field(default_factory=list)  # [width, height] the source picture covers, from the corner
    box: list[float] = field(default_factory=list)  # margin lines as dragged (top, right, bottom, left)

    def sanitize(self) -> None:
        self.width_mm = float(clamp(self.width_mm, 20, 1000))
        self.height_mm = float(clamp(self.height_mm, 20, 1000))
        self.items = [i for i in (clean_item(r) for r in self.items[:MAX_ITEMS]) if i is not None]
        self.picture_mm = [_num(v, 1, 1000, 1) for v in self.picture_mm[:2]] if len(self.picture_mm) == 2 else []
        self.box = [_num(v, 0, 1000, 0) for v in self.box] if isinstance(self.box, list) and len(self.box) == 4 else []

    def content_margins(self) -> tuple[float, float, float, float]:
        """(top, right, bottom, left) of the margin lines: as dragged, else around what is on the sheet."""
        if self.box:
            return tuple(self.box)
        if not self.items:
            return 15.0, 15.0, 15.0, 15.0
        boxes = [(it["x"], it["y"], it["x"] + it.get("w", 1.0),
                  it["y"] + (it["h"] if "h" in it else it.get("size", 10.0) * 25.4 / 72 * 1.2)) for it in self.items]
        left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
        right, bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
        return (max(0.0, top), max(0.0, self.width_mm - right), max(0.0, self.height_mm - bottom), max(0.0, left))

    @staticmethod
    def extent(item: dict) -> tuple[float, float, float, float]:
        """(left, top, right, bottom) of one item."""
        h = item["h"] if "h" in item else item.get("size", 10.0) * 25.4 / 72 * 1.2
        return item["x"], item["y"], item["x"] + item.get("w", 1.0), item["y"] + h

    def inside(self, x: float, y: float) -> bool:
        top, right, bottom, left = self.content_margins()
        return left - 1 <= x <= self.width_mm - right + 1 and top - 1 <= y <= self.height_mm - bottom + 1

    def set_box(self, margins: tuple, others: list = ()) -> tuple[float, float]:
        """New margin lines. What is inside the box stays inside it, same size and spacing: it goes along with
        the top and left lines, and the bottom and right lines push it. What was put outside stays put.

        `others` are (left, top, right, bottom) of other things inside; returns how far (dx, dy) they all moved."""
        old, new = list(self.content_margins()), [float(v) for v in margins]
        held = [it for it in self.items if self.inside(it["x"], it["y"])]
        boxes = [self.extent(it) for it in held] + list(others)
        moved = [0.0, 0.0]
        if boxes:
            for axis, start, end, size in ((0, 3, 1, self.width_mm), (1, 0, 2, self.height_mm)):
                low, high = min(b[axis] for b in boxes), max(b[axis + 2] for b in boxes)
                if abs(new[start] - old[start]) > 0.01:
                    d = max(-low, min(new[start] - old[start], size - high))
                    new[end] = min(new[end], max(0.0, size - high - d))  # the far line makes way
                elif abs(new[end] - old[end]) > 0.01:
                    d = max(min(0.0, size - new[end] - high), min(0.0, new[start] - low))
                    new[end] = min(new[end], max(0.0, size - high - d))  # and stops at the content
                else:
                    continue
                moved[axis] = d
        for it in held:
            it["x"], it["y"] = round(it["x"] + moved[0], 2), round(it["y"] + moved[1], 2)
        self.box = [round(v, 2) for v in new]
        return moved[0], moved[1]

    def shift(self, dx: float, dy: float) -> None:
        """Move everything together, keeping sizes and spacing, without pushing any of it off the paper."""
        if not self.items:
            return
        dx = max(-min(it["x"] for it in self.items), min(dx, self.width_mm - 2 - max(it["x"] for it in self.items)))
        dy = max(-min(it["y"] for it in self.items), min(dy, self.height_mm - 2 - max(it["y"] for it in self.items)))
        for it in self.items:
            it["x"], it["y"] = round(it["x"] + dx, 2), round(it["y"] + dy, 2)
        if self.box:
            top, right, bottom, left = self.box
            self.box = [round(max(0.0, v), 2) for v in (top + dy, right - dx, bottom - dy, left + dx)]

    def _words(self) -> list[str]:
        out: list[str] = []
        for it in self.items:
            if it["kind"] == "text":
                out.append(it["text"])
            elif it["kind"] == "field":
                out.append(it["value"])
            elif it["kind"] == "table":
                out.append(TableBlock.from_dict(it["table"]).search_text())
        return [w for w in out if w]

    def search_text(self) -> str:
        return " ".join(self._words())

    def roll_over(self, plan, context) -> None:
        """An imported form: empty what was written or signed on it."""
        self.items = [it for it in self.items if not (it["kind"] == "image" and it["filled_only"])]
        for it in self.items:
            if it["kind"] == "field":
                it["value"] = ""

    def text_fields(self) -> list[TextField]:
        out = []
        for i, it in enumerate(self.items):
            key = {"text": "text", "field": "value"}.get(it["kind"])
            if key:
                out.append(TextField(f"item:{i}", lambda it=it, key=key: it[key],
                                     lambda v, it=it, key=key: it.__setitem__(key, v)))
            elif it["kind"] == "table":
                columns, rows = it["table"].get("columns", []), it["table"].get("rows", [])
                for r, row in enumerate(rows):
                    for c, value in enumerate(row):
                        if (value and not str(value).startswith("=") and c < len(columns)
                                and columns[c].get("kind", "text") == "text"):
                            out.append(TextField(f"item:{i}:{r}:{c}", lambda row=row, c=c: row[c] or "",
                                                 lambda v, row=row, c=c: row.__setitem__(c, v or None)))
        return out

    def cleared(self) -> "ExactBlock":
        c = copy.deepcopy(self)
        for it in c.items:
            if it["kind"] == "field":
                it["value"] = ""
            elif it["kind"] == "table":
                printed = {tuple(p) for p in it["printed"]}
                it["table"]["rows"] = [[v if (r, col) in printed or str(v or "").startswith("=") else None
                                        for col, v in enumerate(row)] for r, row in enumerate(it["table"]["rows"])]
        c.items = [it for it in c.items if not (it["kind"] == "image" and it["filled_only"])]
        return c

    def resolve(self, ctx: ResolveContext) -> dict[str, Any]:
        """What each item shows: blank mode keeps what is printed on the form and drops what was written in."""
        shown: list[dict[str, Any]] = []
        for it in self.items:
            out = dict(it)
            if it["kind"] == "field" and not ctx.filled:
                out["value"] = ""
            elif it["kind"] == "image" and it["filled_only"] and not ctx.filled:
                continue
            elif it["kind"] == "table":
                out["data"] = table_view(it, ctx)
            shown.append(out)
        return {"items": shown}


def table_view(item: dict[str, Any], ctx: ResolveContext) -> dict[str, Any]:
    """Display strings for a table item (same keys as TableBlock.resolve), keeping every row of the original."""
    table = TableBlock.from_dict(item["table"])
    filled = type(ctx)(mode=type(ctx.mode)(ctx.mode.name, True), locale=ctx.locale, engine=ctx.engine)
    data = table.resolve(filled)
    if not ctx.filled:
        printed = {tuple(p) for p in item["printed"]}
        data["cells"] = [[v if (r, c) in printed else "" for c, v in enumerate(row)] for r, row in enumerate(data["cells"])]
        data["totals"] = {i: "" for i in data["totals"]}
    return data
