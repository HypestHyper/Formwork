"""Document tree: Document -> Page -> Block, stored as plain data.

Block types are plugins: subclass Block, set ``type``, decorate with @register_block.
Unknown block types survive a load/save round trip unchanged (UnknownBlock).
"""

from __future__ import annotations

import copy
import functools
import math
import re
import types
import typing
import uuid
from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Iterator

from .binding import BINDINGS, FOLDS, STAPLES, Binding, keep_clear
from .elements import DESIGN, LINE_SPACING, MAX_PICTURES, PT_MM, clean_element, clean_elements, clean_picture
from .pages import clean_pages
from .decor import clean_decor
from .registry import Registry

if TYPE_CHECKING:
    from .modes import ResolveContext

SCHEMA_VERSION = 1

# ------------------------------------------------------------------ tolerant loading
# Documents come from files people share, so loading never trusts types: each value is coerced
# to what the field expects, or replaced by the field's default. Nothing here raises.

_MISMATCH = object()


def origin_is_optional(hint: Any) -> bool:
    return typing.get_origin(hint) in (typing.Union, types.UnionType) and type(None) in typing.get_args(hint)


_FONT_NAME = re.compile(r"[A-Za-z0-9 _.-]{1,60}")
_GENERIC_FAMILIES = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui"}


def safe_font_family(value: str) -> str:
    """A CSS font-family list that can't break out of its declaration. Unknown characters drop the name."""
    names = []
    for part in str(value).split(","):
        part = part.strip().strip("\"'").strip()
        if part.lower() in _GENERIC_FAMILIES:
            names.append(part.lower())
        elif _FONT_NAME.fullmatch(part):
            names.append(f'"{part}"')
    return ", ".join(names[:5]) or "sans-serif"


def _coerce(value: Any, hint: Any) -> Any:
    """Coerce `value` to the type `hint`; return _MISMATCH if impossible."""
    origin = typing.get_origin(hint)
    if hint is Any:
        return value
    if origin in (typing.Union, types.UnionType):
        for arg in typing.get_args(hint):
            if arg is type(None):
                if value is None:
                    return None
                continue
            got = _coerce(value, arg)
            if got is not _MISMATCH:
                return got
        return _MISMATCH
    if hint is str:
        if isinstance(value, str):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return str(value)
        return _MISMATCH
    if hint is bool:
        return value if isinstance(value, bool) else _MISMATCH
    if hint is int:
        if isinstance(value, bool):
            return _MISMATCH
        if isinstance(value, int):
            return value
        if isinstance(value, float) and math.isfinite(value) and value == int(value):
            return int(value)
        return _MISMATCH
    if hint is float:
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return float(value)
        return _MISMATCH
    if origin is list:
        if not isinstance(value, list):
            return _MISMATCH
        (item,) = typing.get_args(hint) or (Any,)
        optional = origin_is_optional(item)
        out = [_coerce(v, item) for v in value]
        if optional:  # keep positions: a bad cell becomes empty instead of shifting the row
            return [None if v is _MISMATCH else v for v in out]
        return [v for v in out if v is not _MISMATCH]
    if origin is dict:
        if not isinstance(value, dict):
            return _MISMATCH
        kt, vt = typing.get_args(hint) or (Any, Any)
        out = {}
        for k, v in value.items():
            ck, cv = _coerce(k, kt), _coerce(v, vt)
            if ck is not _MISMATCH and cv is not _MISMATCH:
                out[ck] = cv
        return out
    return value if isinstance(value, hint) else _MISMATCH if isinstance(hint, type) else value


@functools.lru_cache(maxsize=None)
def _hints(cls: type) -> dict[str, Any]:
    return typing.get_type_hints(cls)


def coerce_fields(cls: type, data: dict[str, Any], skip: tuple[str, ...] = ()) -> dict[str, Any]:
    """The subset of `data` that fits the dataclass `cls`'s fields (values coerced; misfits dropped)."""
    hints = _hints(cls)
    out = {}
    for f in fields(cls):
        if f.name in skip or f.name not in data or f.name not in hints:
            continue
        got = _coerce(copy.deepcopy(data[f.name]), hints[f.name])
        if got is not _MISMATCH:
            out[f.name] = got
    return out


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def new_id() -> str:
    return uuid.uuid4().hex


# ------------------------------------------------------------------ blocks

block_types: Registry[type["Block"]] = Registry("block type")


def register_block(cls: type["Block"]) -> type["Block"]:
    block_types.register(cls.type, cls)
    return cls


@dataclass
class TextField:
    """A piece of text in a block that can be proofread, and written back when a mistake is fixed."""

    key: str                      # stable within the block, e.g. "text", "label", "cell:2:1"
    get: Callable[[], str]
    set: Callable[[str], None]


@dataclass
class Block:
    """Base class. Subclasses add plain-data fields (str/int/float/bool/list/dict/None)."""

    type: ClassVar[str] = ""
    id: str = field(default_factory=new_id)
    # Keys written by a newer version that this version doesn't know; preserved on save.
    extra: dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type}
        for f in fields(self):
            if f.name == "extra":
                continue
            out[f.name] = copy.deepcopy(getattr(self, f.name))
        out.update(copy.deepcopy(self.extra))
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Block":
        known = {f.name for f in fields(cls)} - {"extra"}
        kwargs = coerce_fields(cls, data, skip=("extra",))
        extra = {k: copy.deepcopy(v) for k, v in data.items() if k not in known and k != "type"}
        block = cls(**kwargs, extra=extra)
        if not block.id:
            block.id = new_id()
        block.sanitize()
        return block

    def sanitize(self) -> None:
        """Clamp loaded values to sane ranges. Subclasses extend this."""

    def search_text(self) -> str:
        """Text to feed the full-text index."""
        return ""

    def text_fields(self) -> list[TextField]:
        """Text a spell checker should look at. Blocks with prose override this; the default is none."""
        return []

    # --- filling from a list (core/batch.py) and carrying over (core/rollover.py)
    def slot_label(self) -> str | None:
        """The name a column of a list must have to fill this block."""
        return None

    def slot_texts(self) -> list[tuple]:
        """(get, set) for every string that may hold a {{slot}}."""
        return [(f.get, f.set) for f in self.text_fields()]

    def fill(self, record: dict[str, str], key, convention) -> None:
        """Take this block's values from one row; `key` normalizes a name for looking it up."""

    def suggest_rollover(self, plan) -> None:
        """Add what this block would carry over to the plan."""

    def roll_over(self, plan, context) -> None:
        """Make the block ready for next time."""

    def cleared(self) -> "Block":
        """Copy with user-entered values removed (for inserting a saved block empty)."""
        return copy.deepcopy(self)

    def resolve(self, ctx: "ResolveContext") -> dict[str, Any]:
        """Values for rendering in the given mode. Default: nothing extra."""
        return {}


@dataclass
class UnknownBlock(Block):
    """Placeholder for a block type this version doesn't know. Keeps its raw data."""

    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def type(self) -> str:  # type: ignore[override]
        t = self.raw.get("type")
        return t if isinstance(t, str) and t else "unknown"

    def to_dict(self) -> dict[str, Any]:
        d = copy.deepcopy(self.raw)
        d["id"] = self.id  # so a duplicated block keeps its own id
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "UnknownBlock":
        ident = data.get("id")
        return cls(id=ident if isinstance(ident, str) and ident else new_id(), raw=copy.deepcopy(data))


def block_from_dict(data: dict[str, Any]) -> Block:
    kind = data.get("type")
    cls = block_types.get(kind) if isinstance(kind, str) else None
    return cls.from_dict(data) if cls else UnknownBlock.from_dict(data)


# ------------------------------------------------------------------ document


# portrait (width, height) in mm; the one table used by the editor, the PDF and the printer
PAGE_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (210, 297), "A3": (297, 420), "A5": (148, 210), "A6": (105, 148),
    "Letter": (215.9, 279.4), "Legal": (215.9, 355.6),
    "B4": (250, 353), "B5": (176, 250), "B6": (125, 176),
    "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189),
    "Tabloid": (279.4, 431.8), "Executive": (184.2, 266.7), "Statement": (139.7, 215.9), "Folio": (210, 330),
    "C4 envelope": (229, 324), "C5 envelope": (162, 229), "C6 envelope": (114, 162), "DL envelope": (110, 220),
    "Index card": (76.2, 127), "Photo 10x15": (100, 150),
}
PAGE_SIZE_NAMES = tuple(PAGE_SIZES_MM)


def _margins(value: Any, default: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        got = [_coerce(v, float) for v in value]
        if all(g is not _MISMATCH for g in got):
            return tuple(clamp(g, 0.0, 100.0) for g in got)  # type: ignore[return-value]
    return default


@dataclass
class Layout:
    page_size: str = "A4"
    orientation: str = "portrait"  # or "landscape"
    margins_mm: tuple[float, float, float, float] = (15.0, 15.0, 15.0, 15.0)  # top right bottom left
    copies_per_page: int = 1  # e.g. 2 = two copies of the page on one A4
    own_margins: bool = False  # True: these margins win over the template's
    unnumbered: list[int] = field(default_factory=list)  # sheets (1 = first) that get no page number
    number_start: int = 1  # the number the first numbered sheet gets
    number_from: int = 0  # first sheet that is numbered; 0 = as the template says
    number: dict | None = None  # a page number of the document's own (core/elements.py), wins over the template's
    pages: dict = field(default_factory=dict)  # settings of single sheets (core/pages.py)
    decor: dict | None = None  # page colour, border, watermark (core/decor.py)

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "margins_mm": list(self.margins_mm), "unnumbered": list(self.unnumbered),
                "number": dict(self.number) if self.number else None, "pages": copy.deepcopy(self.pages),
                "decor": copy.deepcopy(self.decor)}

    @classmethod
    def from_dict(cls, d: Any) -> "Layout":
        d = d if isinstance(d, dict) else {}
        lay = cls(**coerce_fields(cls, {k: v for k, v in d.items() if k not in ("margins_mm", "number", "pages", "decor")}))
        lay.decor = clean_decor(d.get("decor"))
        number = clean_element(d.get("number"))
        lay.number = number if number and number["kind"] == "number" else None
        lay.pages = clean_pages(d.get("pages"))
        lay.margins_mm = _margins(d.get("margins_mm"), cls().margins_mm)
        if lay.page_size not in PAGE_SIZE_NAMES:
            lay.page_size = "A4"
        if lay.orientation not in ("portrait", "landscape"):
            lay.orientation = "portrait"
        lay.copies_per_page = int(clamp(lay.copies_per_page, 1, 8))
        lay.unnumbered = sorted({n for n in lay.unnumbered if 0 < n <= 2000})[:2000]
        lay.number_start = int(clamp(lay.number_start, 0, 100_000))
        lay.number_from = int(clamp(lay.number_from, 0, 2000))
        return lay


@dataclass
class Page:
    blocks: list[Block] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"blocks": [b.to_dict() for b in self.blocks]}

    @classmethod
    def from_dict(cls, d: Any) -> "Page":
        blocks = d.get("blocks", []) if isinstance(d, dict) else []
        return cls([block_from_dict(b) for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else [])


def page_sheets(page: "Page") -> list[tuple[bool, list[Block]]]:
    """(fills the sheet, blocks) runs of one page. A block that fills a sheet (an exact copy) always gets
    its own; the others flow together."""
    runs: list[tuple[bool, list[Block]]] = []
    for block in page.blocks:
        full = bool(getattr(block, "full_page", False))
        if full or not runs or runs[-1][0]:
            runs.append((full, [block]))
        else:
            runs[-1][1].append(block)
    return runs or [(False, [])]


@dataclass
class Document:
    title: str = "Untitled"
    pages: list[Page] = field(default_factory=lambda: [Page()])
    layout: Layout = field(default_factory=Layout)
    letterhead_id: str | None = None
    locale: str = "en"
    id: str = field(default_factory=new_id)
    meta: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict, repr=False)
    pictures: list[dict[str, Any]] = field(default_factory=list)  # placed freely on a sheet (core/elements.py)

    def blocks(self) -> Iterator[Block]:
        for p in self.pages:
            yield from p.blocks

    def search_text(self) -> str:
        shapes = [f["text"] for entry in self.layout.pages.values() for f in entry.get("frames", [])]
        return "\n".join(t for t in (*(b.search_text() for b in self.blocks()), *shapes) if t)

    def to_dict(self) -> dict[str, Any]:
        return {
            **copy.deepcopy(self.extra),
            "schema_version": SCHEMA_VERSION,
            "id": self.id,
            "title": self.title,
            "locale": self.locale,
            "letterhead_id": self.letterhead_id,
            "layout": self.layout.to_dict(),
            "meta": copy.deepcopy(self.meta),
            "pages": [p.to_dict() for p in self.pages],
            "pictures": [dict(p) for p in self.pictures],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Document":
        if not isinstance(data, dict):
            raise ValueError("a document must be a JSON object")
        data = migrate(data)
        known = {"schema_version", "id", "title", "locale", "letterhead_id", "layout", "meta", "pages", "pictures"}
        simple = coerce_fields(cls, data, skip=("pages", "layout", "extra", "meta", "pictures"))
        pages = data.get("pages")
        meta = data.get("meta")
        return cls(
            title=simple.get("title") or "Untitled",
            pages=[Page.from_dict(p) for p in pages] if isinstance(pages, list) and pages else [Page()],
            layout=Layout.from_dict(data.get("layout")),
            letterhead_id=simple.get("letterhead_id"),
            locale=simple.get("locale") or "en",
            id=simple.get("id") or new_id(),
            meta=copy.deepcopy(meta) if isinstance(meta, dict) else {},
            extra={k: copy.deepcopy(v) for k, v in data.items() if k not in known},
            pictures=_pictures(data.get("pictures")),
        )


def _pictures(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [p for p in (clean_picture(r) for r in raw[:MAX_PICTURES]) if p]


# ------------------------------------------------------------------ letterhead


@dataclass
class Letterhead:
    """A page template: margins, typography, things placed on every sheet, numbering and binding.

    `org_name`, `org_lines`, `logo_asset`, `footer` and `page_numbers` are a short way to describe a plain
    header and footer (and what older files contain). They are turned into `elements` at once, with the
    margins grown to make room, and then left empty.
    """

    name: str = "Default"
    org_name: str = ""
    org_lines: list[str] = field(default_factory=list)  # address, tax id, phone, ...
    logo_asset: str | None = None  # asset id in the library
    footer: str = ""  # legal note
    margins_mm: tuple[float, float, float, float] = (20.0, 15.0, 20.0, 15.0)
    font_family: str = "sans-serif"
    font_size_pt: float = 10.5
    page_numbers: str = ""  # "bottom-center", "bottom-right" or "top-right"
    binding: str = ""  # holes: text is kept clear of them (binding.BINDINGS)
    fold: str = ""  # fold marks (binding.FOLDS)
    print_binding: bool = False  # the marks are always shown on screen; printed only when asked
    print_fold: bool = False
    staple: str = ""  # binding.STAPLES
    hole_inset_mm: float = 0.0  # 0 = the standard distance
    hole_gap_mm: float = 5.0
    staple_inset_mm: float = 0.0
    corner_mm: float = 25.0
    fold_at_mm: float = 99.0
    number_from: int = 1  # sheets before this one are not numbered (a cover)
    free_margins: bool = False  # margins set by hand: not widened for holes or a folded corner
    elements: list[dict[str, Any]] = field(default_factory=list)  # see core/elements.py
    id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        if self.binding in STAPLES and self.binding:  # older files kept staples in the same list as holes
            self.binding, self.staple = "", self.staple or self.binding
        if self.org_name or self.org_lines or self.logo_asset or self.footer or self.page_numbers:
            self._build_elements()
        self.elements = clean_elements(self.elements)

    def _build_elements(self) -> None:
        # laid out inside the margins the text really gets, so the header clears holes and folded corners too
        top, right, bottom, left = keep_clear(self.binding_spec(), self.margins_mm)
        width, height = DESIGN
        inner, size = width - left - right, self.font_size_pt
        made: list[dict[str, Any]] = []

        def line_mm(pt: float) -> float:
            return pt * LINE_SPACING * PT_MM

        def text(x: float, y: float, w: float, h: float, content: str, pt: float, **more: Any) -> None:
            made.append({"kind": "text", "x": x, "y": y, "w": w, "h": h, "text": content, "size": pt, **more})

        def rule(y: float, thick: float) -> None:
            made.append({"kind": "line", "x": left, "y": y, "w": inner, "h": thick})

        lines = self.org_lines[:20]
        if self.org_name or lines or self.logo_asset:
            offset = 34.0 if self.logo_asset else 0.0
            if self.logo_asset:
                made.append({"kind": "image", "asset": self.logo_asset, "x": left, "y": top, "w": 30.0, "h": 18.0})
            y = top
            if self.org_name:
                text(left + offset, y, inner - offset, line_mm(size * 1.25), self.org_name, size * 1.25, bold=True)
                y += line_mm(size * 1.25)
            if lines:
                text(left + offset, y, inner - offset, line_mm(size * 0.85) * len(lines), "\n".join(lines), size * 0.85)
                y += line_mm(size * 0.85) * len(lines)
            room = max(y - top, 18.0 if self.logo_asset else 0.0)
            rule(top + room + 2.5, 0.2)
            top = round(top + room + 8.0, 2)
        foot = self.footer.strip("\n").splitlines()
        numbered = self.page_numbers in ("bottom-center", "bottom-right")
        below = (line_mm(size * 0.78) * len(foot) + 6.5 if foot else 0.0) + (line_mm(size * 0.85) if numbered else 0.0)
        if foot:
            y = height - bottom - below
            rule(y + 5.0, 0.15)
            text(left, y + 6.5, inner, line_mm(size * 0.78) * len(foot), "\n".join(foot), size * 0.78, align="center")
        if self.page_numbers:
            y = max(3.0, top - 6.0) if self.page_numbers == "top-right" else height - bottom - line_mm(size * 0.85)
            made.append({"kind": "number", "x": width - right - 40.0 if self.page_numbers.endswith("right") else (width - 40.0) / 2,
                         "y": y, "w": 40.0, "h": line_mm(size * 0.85), "size": size * 0.85, "format": "{n} / {total}",
                         "align": "right" if self.page_numbers.endswith("right") else "center"})
        self.margins_mm = (min(top, 100.0), right, min(round(bottom + below, 2), 100.0), left)  # as far as loading allows
        self.elements = self.elements + made
        self.org_name, self.org_lines, self.logo_asset, self.footer, self.page_numbers = "", [], None, "", ""

    def binding_spec(self) -> Binding:
        return Binding(self.binding, self.staple, self.fold, self.hole_inset_mm, self.hole_gap_mm,
                       self.staple_inset_mm, self.corner_mm, self.fold_at_mm)

    def assets(self) -> list[str]:
        """Library assets this template draws."""
        return [e["asset"] for e in self.elements if e["kind"] == "image"]

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "margins_mm": list(self.margins_mm), "org_lines": list(self.org_lines),
                "elements": [dict(e) for e in self.elements]}

    @classmethod
    def from_dict(cls, d: Any) -> "Letterhead":
        if not isinstance(d, dict):
            raise ValueError("a letterhead must be a JSON object")
        given = coerce_fields(cls, {k: v for k, v in d.items() if k not in ("margins_mm", "elements")})
        given["margins_mm"] = _margins(d.get("margins_mm"), cls().margins_mm)
        given["font_size_pt"] = clamp(given.get("font_size_pt", 10.5), 4.0, 72.0)
        given["font_family"] = safe_font_family(given.get("font_family", "sans-serif"))
        given["org_lines"] = given.get("org_lines", [])[:20]
        if given.get("page_numbers") not in ("bottom-center", "bottom-right", "top-right"):
            given["page_numbers"] = ""
        binding = given.get("binding", "")
        if binding not in BINDINGS and binding not in STAPLES:
            given["binding"] = ""
        if given.get("staple", "") not in STAPLES:
            given["staple"] = ""
        if given.get("fold", "") not in FOLDS:
            given["fold"] = ""
        for key, lo, hi in (("hole_inset_mm", 0, 60), ("hole_gap_mm", 0, 60), ("staple_inset_mm", 0, 60),
                            ("corner_mm", 10, 80), ("fold_at_mm", 5, 1200), ("number_from", 1, 2000)):
            if key in given:
                given[key] = type(getattr(cls, key))(clamp(given[key], lo, hi))
        given["elements"] = clean_elements(d.get("elements"))
        lh = cls(**given)
        if not lh.id:
            lh.id = new_id()
        return lh

    def search_text(self) -> str:
        return "\n".join([self.name, *(e["text"] for e in self.elements if e["kind"] == "text")])


# ------------------------------------------------------------------ migrations

# migrations[n] upgrades data from schema n to n+1. Add one when SCHEMA_VERSION is bumped.
migrations: dict[int, Any] = {}


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    version = data.get("schema_version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        version = 1
    if version > SCHEMA_VERSION:
        # Newer file: load best-effort; unknown keys/blocks are preserved.
        return data
    data = copy.deepcopy(data)
    while version < SCHEMA_VERSION:
        data = migrations[version](data)
        version += 1
        data["schema_version"] = version
    return data
