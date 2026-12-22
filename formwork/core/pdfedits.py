"""What the user did to an opened PDF, kept apart from the PDF itself (Acrobat-style editing).

The original file stays untouched (an asset). `PdfEdits` lists the pages in their new order (each one points
at a page of a source PDF, or is blank), the marks on each page (highlights, notes, text, drawings, stamps,
signatures, white-out, redaction), form field values and whole-document extras (page numbers, watermark).
Saving a PDF applies it all (render/pdfout.py). Coordinates are PDF points from the page's top-left corner,
on the page as stored (before the user's rotation).
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from .model import new_id

ROTATIONS = (0, 90, 180, 270)
MARK_KINDS = ("highlight", "underline", "strike", "note", "text", "ink", "rect", "ellipse", "line", "arrow",
              "stamp", "image", "whiteout", "redact", "check", "field")
FIELD_TYPES = ("text", "multiline", "check")  # new fill-in fields put on a PDF (kind "field", name in "text")
MAX_PAGES = 5000
MAX_MARKS = 5000
A4_PT = (595.28, 841.89)


def _num(v, default: float = 0.0, lo: float = -1e5, hi: float = 1e5) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return default if f != f else max(lo, min(hi, f))


def _color(v, default: str = "#000000") -> str:
    v = str(v or "")
    return v if len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in v[1:]) else default


def clean_mark(m) -> dict | None:
    """A mark as stored, with every value checked (files get shared); None when it can't be used."""
    if not isinstance(m, dict) or m.get("kind") not in MARK_KINDS:
        return None
    out = {"kind": m["kind"], "id": str(m.get("id") or new_id())}
    for k in ("x", "y", "w", "h", "size", "width", "opacity"):
        if k in m:
            out[k] = _num(m[k])
    if "color" in m:
        out["color"] = _color(m["color"])
    for k in ("text", "asset", "mime", "font"):
        if k in m:
            out[k] = str(m[k])[:20000]
    if out["kind"] == "field":
        out["ftype"] = m.get("ftype") if m.get("ftype") in FIELD_TYPES else "text"
        out["text"] = "".join(c for c in str(m.get("text") or "") if c.isalnum() or c in " _-.")[:80].strip() or "Field"
    if "rects" in m and isinstance(m["rects"], list):
        out["rects"] = [[_num(c) for c in r[:4]] for r in m["rects"][:2000] if isinstance(r, list) and len(r) >= 4]
    if "points" in m and isinstance(m["points"], list):
        out["points"] = [[_num(p[0]), _num(p[1])] for p in m["points"][:20000] if isinstance(p, list) and len(p) >= 2]
    return out


def clean_crop(c, w: float, h: float) -> list[float] | None:
    """[x, y, w, h] inside the page (points from its top-left), at least 20 points each way; else None."""
    if not isinstance(c, (list, tuple)) or len(c) != 4:
        return None
    x, y = max(0.0, min(w, _num(c[0]))), max(0.0, min(h, _num(c[1])))
    cw, ch = min(w - x, _num(c[2])), min(h - y, _num(c[3]))
    return [x, y, cw, ch] if cw >= 20 and ch >= 20 else None


@dataclass
class PdfEdits:
    pages: list[dict] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    flatten: bool = False          # form fields become plain text on saving
    numbers: dict = field(default_factory=dict)    # {"on": bool, "where": "bottom-center", "start": 1, "format": "{n}"}
    watermark: dict = field(default_factory=dict)  # {"text": str, "opacity": 0.15}

    # ------------------------------------------------------------ files
    @classmethod
    def for_source(cls, asset_id: str, sizes: list[tuple[float, float]]) -> "PdfEdits":
        """A fresh edit list showing every page of one PDF, unchanged."""
        return cls(pages=[{"src": asset_id, "n": i, "rotate": 0, "w": w, "h": h, "marks": []} for i, (w, h) in enumerate(sizes)])

    def to_json(self) -> str:
        return json.dumps({"pages": self.pages, "fields": self.fields, "flatten": self.flatten,
                           "numbers": self.numbers, "watermark": self.watermark}, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> "PdfEdits":
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        pages = []
        for p in data.get("pages", [])[:MAX_PAGES] if isinstance(data.get("pages"), list) else []:
            if not isinstance(p, dict):
                continue
            rot = int(_num(p.get("rotate"), 0)) % 360
            marks = [m for m in (clean_mark(m) for m in (p.get("marks") or [])[:MAX_MARKS]) if m]
            page = {"src": str(p.get("src") or ""), "n": int(_num(p.get("n"), 0, 0, 1e6)),
                    "rotate": rot if rot in ROTATIONS else 0, "w": _num(p.get("w"), A4_PT[0], 1, 14400),
                    "h": _num(p.get("h"), A4_PT[1], 1, 14400), "marks": marks}
            crop = clean_crop(p.get("crop"), page["w"], page["h"])
            if crop:
                page["crop"] = crop
            marks_ = p.get("bookmarks")
            if isinstance(marks_, list) and marks_:
                page["bookmarks"] = [str(t)[:200] for t in marks_[:50] if str(t).strip()]
            pages.append(page)
        fields_ = data.get("fields") if isinstance(data.get("fields"), dict) else {}
        num = data.get("numbers") if isinstance(data.get("numbers"), dict) else {}
        wm = data.get("watermark") if isinstance(data.get("watermark"), dict) else {}
        return cls(pages=pages, fields={str(k): str(v)[:5000] for k, v in fields_.items()},
                   flatten=bool(data.get("flatten")),
                   numbers={"on": bool(num.get("on")), "where": str(num.get("where") or "bottom-center"),
                            "start": int(_num(num.get("start"), 1, 0, 1e6)), "format": str(num.get("format") or "{n}")[:80]}
                   if num else {},
                   watermark={"text": str(wm.get("text") or "")[:200], "opacity": _num(wm.get("opacity"), .15, .02, 1)}
                   if wm else {})

    def copy(self) -> "PdfEdits":
        return copy.deepcopy(self)

    def sources(self) -> set[str]:
        return {p["src"] for p in self.pages if p["src"]}

    # ------------------------------------------------------------ pages
    def size(self, i: int) -> tuple[float, float]:
        """Width and height as shown (after the user's rotation)."""
        p = self.pages[i]
        return (p["h"], p["w"]) if p["rotate"] in (90, 270) else (p["w"], p["h"])

    def rotate(self, indexes: list[int], degrees: int) -> None:
        for i in indexes:
            self.pages[i]["rotate"] = (self.pages[i]["rotate"] + degrees) % 360

    def delete(self, indexes: list[int]) -> None:
        if len(set(indexes)) >= len(self.pages):
            raise ValueError("a PDF keeps at least one page")
        for i in sorted(set(indexes), reverse=True):
            del self.pages[i]

    def move(self, indexes: list[int], to: int) -> list[int]:
        """Move the pages to position `to` (counted before moving); returns their new positions."""
        chosen = sorted(set(indexes))
        moving = [self.pages[i] for i in chosen]
        to -= sum(1 for i in chosen if i < to)
        rest = [p for i, p in enumerate(self.pages) if i not in chosen]
        to = max(0, min(len(rest), to))
        self.pages = rest[:to] + moving + rest[to:]
        return list(range(to, to + len(moving)))

    def insert_blank(self, at: int, like: int | None = None) -> None:
        w, h = (self.pages[like]["w"], self.pages[like]["h"]) if like is not None and self.pages else A4_PT
        self.pages.insert(at, {"src": "", "n": 0, "rotate": 0, "w": w, "h": h, "marks": []})

    def insert_source(self, at: int, asset_id: str, sizes: list[tuple[float, float]]) -> None:
        """Add every page of another PDF (merging files)."""
        self.pages[at:at] = PdfEdits.for_source(asset_id, sizes).pages

    def set_crop(self, indexes: list[int], rect: list[float] | None) -> None:
        """Keep only `rect` of these pages (in each one's own points), or the whole page again (None)."""
        for i in indexes:
            p = self.pages[i]
            crop = clean_crop(rect, p["w"], p["h"]) if rect else None
            if crop:
                p["crop"] = crop
            else:
                p.pop("crop", None)

    # ------------------------------------------------------------ bookmarks (the PDF's outline)
    def bookmarks(self) -> list[tuple[int, int, str]]:
        """(page, number on that page, title) in page order: they travel with their page when it moves."""
        return [(i, k, t) for i, p in enumerate(self.pages) for k, t in enumerate(p.get("bookmarks", []))]

    def add_bookmark(self, i: int, title: str) -> None:
        title = title.strip()[:200]
        if title:
            self.pages[i].setdefault("bookmarks", []).append(title)

    def rename_bookmark(self, i: int, k: int, title: str) -> None:
        if title.strip():
            self.pages[i]["bookmarks"][k] = title.strip()[:200]

    def remove_bookmark(self, i: int, k: int) -> None:
        marks = self.pages[i].get("bookmarks", [])
        del marks[k]
        if not marks:
            self.pages[i].pop("bookmarks", None)

    # ------------------------------------------------------------ new form fields
    def field_names(self) -> set[str]:
        return {m["text"] for p in self.pages for m in p["marks"] if m["kind"] == "field"}

    def new_field_name(self, ftype: str, taken: set[str] = frozenset()) -> str:
        base = {"check": "Check", "multiline": "Notes"}.get(ftype, "Text")
        used = self.field_names() | set(taken)
        n = 1
        while f"{base}{n}" in used:
            n += 1
        return f"{base}{n}"

    # ------------------------------------------------------------ marks
    def add_mark(self, i: int, mark: dict) -> dict:
        m = clean_mark(mark)
        if m is None:
            raise ValueError(f"not a mark: {mark!r}")
        self.pages[i]["marks"].append(m)
        return m

    def find_mark(self, mark_id: str) -> tuple[int, dict] | None:
        for i, p in enumerate(self.pages):
            for m in p["marks"]:
                if m["id"] == mark_id:
                    return i, m
        return None

    def remove_mark(self, mark_id: str) -> None:
        for p in self.pages:
            p["marks"] = [m for m in p["marks"] if m["id"] != mark_id]

    def has_redactions(self) -> bool:
        return any(m["kind"] == "redact" for p in self.pages for m in p["marks"])
