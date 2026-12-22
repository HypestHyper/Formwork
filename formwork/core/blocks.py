"""Built-in block types. They register exactly like third-party ones would."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .pages import clean_frame
from .fields import field_type, format_date as _fmt_date
from .periods import TablePlan, moved
from .formulas import ErrorValue, SheetData, SheetResult, index_to_col, localize, shift_cell_refs
from .localization import format_number
from .model import Block, TextField, block_from_dict, clamp, coerce_fields, new_id, register_block
from .modes import ResolveContext
from .richtext import clean_runs, safe_color, shift_runs
from .signature import clean_drawing

_COMMA_NUMBER = re.compile(r"-?([1-9]\d{0,2}(\.\d{3})+|\d+),\d+")


_NEW_WORDS = ("new", "current", "nou", "noua", "actual", "curent", "prezent")
_OLD_WORDS = ("old", "previous", "last", "vechi", "veche", "anterior", "precedent")


def _stem(name: str, words: tuple[str, ...]) -> str | None:
    parts = re.findall(r"\w+", name.casefold())
    kept = [p for p in parts if p not in words]
    return " ".join(kept) if len(kept) < len(parts) else None


def _attr_field(obj, name: str, key: str | None = None) -> TextField:
    return TextField(key or name, lambda: getattr(obj, name) or "", lambda v: setattr(obj, name, v))


@register_block
@dataclass
class TextBlock(Block):
    type = "text"
    text: str = ""
    align: str = "left"
    size: str = "normal"  # small | normal | large
    font: str = ""  # "" = the document's; "sans", "serif", "mono" or an installed family
    size_pt: float = 0.0  # 0 = from `size`
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: str = ""  # #rrggbb, "" = black
    runs: list = field(default_factory=list)  # bold/italic/underline on stretches: [start, end, "b"]
    min_height_mm: float = 0.0  # space kept for the box even when it holds less
    line_spacing: float = 1.0  # times the normal line height (Word's 1.0 / 1.15 / 1.5 / 2.0)
    space_before_mm: float = 0.0  # extra room above the paragraph
    space_after_mm: float = 0.0  # extra room below it, on top of the usual gap

    def search_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        """Change the text keeping formatting on the words it was on."""
        self.runs = shift_runs(self.text, text, self.runs)
        self.text = text

    def text_fields(self) -> list[TextField]:
        return [TextField("text", lambda: self.text, self.set_text)]

    def part(self, start: int, end: int) -> "TextBlock":
        """Just the characters start..end, looking the same."""
        out = copy.deepcopy(self)
        out.id, out.text, out.min_height_mm = new_id(), self.text[start:end], 0.0
        out.runs = clean_runs([[a - start, b - start, k] for a, b, k in self.runs], len(out.text))
        return out

    def sanitize(self) -> None:
        if self.align not in ("left", "center", "right", "justify"):
            self.align = "left"
        if self.size not in ("small", "normal", "large"):
            self.size = "normal"
        self.size_pt = float(clamp(self.size_pt, 4, 200)) if self.size_pt else 0.0
        self.min_height_mm = float(clamp(self.min_height_mm, 0, 280))
        self.line_spacing = float(clamp(self.line_spacing, 0.8, 3.0))
        self.space_before_mm = float(clamp(self.space_before_mm, 0, 50))
        self.space_after_mm = float(clamp(self.space_after_mm, 0, 50))
        self.color = safe_color(self.color)
        self.runs = clean_runs(self.runs, len(self.text))


@register_block
@dataclass
class HeaderBlock(Block):
    type = "header"
    text: str = ""
    level: int = 1
    align: str = "left"
    font: str = ""
    size_pt: float = 0.0
    italic: bool = False
    underline: bool = False
    color: str = ""

    def search_text(self) -> str:
        return self.text

    def text_fields(self) -> list[TextField]:
        return [_attr_field(self, "text")]

    def sanitize(self) -> None:
        self.level = int(clamp(self.level, 1, 3))
        self.size_pt = float(clamp(self.size_pt, 4, 200)) if self.size_pt else 0.0
        self.color = safe_color(self.color)
        if self.align not in ("left", "center", "right", "justify"):
            self.align = "left"


@register_block
@dataclass
class SpacerBlock(Block):
    type = "spacer"
    height_mm: float = 5.0

    def sanitize(self) -> None:
        self.height_mm = clamp(self.height_mm, 0.0, 500.0)


@register_block
@dataclass
class SignatureBlock(Block):
    type = "signature"
    labels: list[str] = field(default_factory=lambda: ["Signature"])
    drawings: list = field(default_factory=list)  # per signer: a drawn signature (see core/signature) or None

    def drawing(self, i: int) -> dict | None:
        return self.drawings[i] if i < len(self.drawings) else None

    def set_drawing(self, i: int, drawing: dict | None) -> None:
        self.drawings += [None] * (i + 1 - len(self.drawings))
        self.drawings[i] = drawing

    def roll_over(self, plan, context) -> None:
        self.drawings = []

    def cleared(self) -> "SignatureBlock":
        c = copy.deepcopy(self)
        c.drawings = []
        return c

    def resolve(self, ctx: ResolveContext) -> dict[str, Any]:
        """A signature is something written in: blank copies leave the line empty."""
        return {"drawings": [self.drawing(i) if ctx.filled else None for i in range(len(self.labels))]}

    def search_text(self) -> str:
        return " ".join(self.labels)

    def text_fields(self) -> list[TextField]:
        return [TextField(f"label{i}", lambda i=i: self.labels[i], lambda v, i=i: self.labels.__setitem__(i, v))
                for i in range(len(self.labels))]

    def sanitize(self) -> None:
        self.labels = self.labels[:12]
        self.drawings = [clean_drawing(d) for d in self.drawings[:len(self.labels)]]


@register_block
@dataclass
class FieldBlock(Block):
    """A labelled input. kind: text | number | date | period (value=start, value_end=end; ISO dates)."""

    type = "field"
    label: str = ""
    kind: str = "text"
    value: str | None = None
    value_end: str | None = None
    unit: str = ""
    options: list[str] = field(default_factory=list)  # what a "choice" offers

    def search_text(self) -> str:
        return " ".join(s for s in (self.label, self.value, self.value_end) if s)

    def text_fields(self) -> list[TextField]:
        out = [_attr_field(self, "label")]
        if field_type(self.kind).words:  # numbers and dates aren't words
            out.append(_attr_field(self, "value"))
        return out

    def sanitize(self) -> None:
        self.options = [o[:80] for o in self.options[:30]]

    def cleared(self) -> "FieldBlock":
        c = copy.deepcopy(self)
        c.value = c.value_end = None
        return c

    def choices(self) -> list[str]:
        return [o.strip() for o in self.options if o.strip()]

    def resolve(self, ctx: ResolveContext) -> dict[str, Any]:
        return {"text": field_type(self.kind).resolve(self, ctx)}

    def slot_label(self) -> str | None:
        return self.label.strip(" :") if self.label.strip() and field_type(self.kind).from_list else None

    def fill(self, record: dict[str, str], key, convention) -> None:
        kind = field_type(self.kind)
        if not kind.from_list:
            self.value = None  # every copy gets its own
        elif key(self.label) in record:
            if record[key(self.label)]:
                kind.parse(self, record[key(self.label)], convention)
            else:
                self.value = self.value_end = None

    def roll_over(self, plan, context) -> None:
        if self.id in plan.clear_fields:
            self.value = self.value_end = None
        else:
            field_type(self.kind).roll(self, plan.months)


@dataclass
class Column:
    name: str = ""
    kind: str = "text"  # text | number | date
    formula: str | None = None  # default formula, copied into new rows; canonical form
    decimals: int | None = None
    width: float | None = None  # relative weight

    def __post_init__(self) -> None:
        if self.formula and not self.formula.startswith("="):
            self.formula = "=" + self.formula  # always stored as a real formula

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: Any) -> "Column":
        col = cls(**coerce_fields(cls, d if isinstance(d, dict) else {}))
        if col.kind not in ("text", "number", "date"):
            col.kind = "text"
        if col.decimals is not None:
            col.decimals = int(clamp(col.decimals, 0, 10))
        if col.width is not None and col.width <= 0:
            col.width = None
        col.name = col.name.replace("[", "").replace("]", "")  # brackets delimit [column] references
        return col


def span_grid(spans: list[dict[str, int]]) -> tuple[dict[tuple[int, int], dict[str, int]], set[tuple[int, int]]]:
    """(anchors, covered): the merged area starting at each top-left cell, and every other cell inside one."""
    anchors, covered = {}, set()
    for s in spans:
        anchors[(s["r"], s["c"])] = s
        covered |= {(r, c) for r in range(s["r"], s["r"] + s["rows"]) for c in range(s["c"], s["c"] + s["cols"])} - {(s["r"], s["c"])}
    return anchors, covered


@register_block
@dataclass
class TableBlock(Block):
    """A mini sheet. Cells hold raw text: a value or a canonical formula starting with '='."""

    type = "table"
    title: str = ""
    columns: list[Column] = field(default_factory=list)
    rows: list[list[str | None]] = field(default_factory=list)
    totals: dict[str, str] = field(default_factory=dict)  # column index (as str) -> formula
    blank_rows: int = 5  # empty rows printed in blank mode
    # Merged cells: {"r": first row (-1 = the header row), "c": first column, "rows": height, "cols": width}.
    spans: list[dict[str, int]] = field(default_factory=list)
    row_mm: list[float] = field(default_factory=list)  # heights dragged by hand; 0 or missing = as tall as the text
    head_mm: float = 0.0
    width_pct: float = 100.0  # of the room it has
    repeat_header: bool = True  # the headings again on each following sheet

    # --- sizes (the page view and the printed page both take theirs from here)
    def column_edges(self) -> list[int]:
        """Where each column starts and ends, in hundredths of the room the table has."""
        set_ = [c.width for c in self.columns if c.width]
        weights = [c.width or (sum(set_) / len(set_) if set_ else 1.0) for c in self.columns]
        total, run, out = sum(weights) or 1.0, 0.0, [0]
        for w in weights:
            run += w
            out.append(round(run / total * self.width_pct))
        return out

    def set_widths(self, shares: list[float]) -> None:
        """Every column's width, and with it the table's, as hundredths of the room."""
        for col, share in zip(self.columns, shares):
            col.width = round(share, 2)
        self.width_pct = round(min(100.0, sum(shares)), 2)

    def row_height(self, r: int) -> float:
        return self.head_mm if r < 0 else self.row_mm[r] if r < len(self.row_mm) else 0.0

    def set_row_height(self, r: int, mm: float) -> None:
        mm = round(clamp(mm, 0, 200), 2)
        if r < 0:
            self.head_mm = mm
            return
        self.row_mm += [0.0] * (r + 1 - len(self.row_mm))
        self.row_mm[r] = mm

    # --- merged cells
    def covering(self, r: int, c: int) -> dict[str, int] | None:
        """The merged area that contains cell (r, c), if any. Row -1 is the header row."""
        for s in self.spans:
            if s["r"] <= r < s["r"] + s["rows"] and s["c"] <= c < s["c"] + s["cols"]:
                return s
        return None

    def is_covered(self, r: int, c: int) -> bool:
        s = self.covering(r, c)
        return s is not None and (s["r"], s["c"]) != (r, c)

    def merge(self, r1: int, c1: int, r2: int, c2: int) -> bool:
        """Merge the rectangle between two cells (any order) into one cell. The rectangle grows to take in
        merged areas it touches. The header row only merges sideways. Returns False if it can't be done."""
        r1, r2, c1, c2 = min(r1, r2), max(r1, r2), min(c1, c2), max(c1, c2)
        if c1 < 0 or c2 >= len(self.columns) or r1 < -1 or r2 >= len(self.rows):
            return False
        if (r1 == -1) != (r2 == -1):
            return False  # a merged cell can't join the header to the body
        if (r1, c1) == (r2, c2):
            return False  # one cell is nothing to merge
        grew = True
        while grew:
            grew = False
            for s in self.spans:
                sr, sc, sr2, sc2 = s["r"], s["c"], s["r"] + s["rows"] - 1, s["c"] + s["cols"] - 1
                if sr <= r2 and r1 <= sr2 and sc <= c2 and c1 <= sc2 and not (r1 <= sr and sr2 <= r2 and c1 <= sc and sc2 <= c2):
                    r1, r2, c1, c2 = min(r1, sr), max(r2, sr2), min(c1, sc), max(c2, sc2)
                    grew = True
        if r1 == -1 and r2 != -1:
            return False
        if any((s["r"], s["c"], s["rows"], s["cols"]) == (r1, c1, r2 - r1 + 1, c2 - c1 + 1) for s in self.spans):
            return False  # already exactly this merged area
        self.spans = [s for s in self.spans
                      if not (r1 <= s["r"] and s["r"] + s["rows"] - 1 <= r2 and c1 <= s["c"] and s["c"] + s["cols"] - 1 <= c2)]
        self.spans.append({"r": r1, "c": c1, "rows": r2 - r1 + 1, "cols": c2 - c1 + 1})
        for r in range(max(r1, 0), r2 + 1):  # only the top-left cell keeps its content
            for c in range(c1, c2 + 1):
                if (r, c) != (r1, c1) and r < len(self.rows) and c < len(self.rows[r]):
                    self.rows[r][c] = None
        return True

    def unmerge(self, r: int, c: int) -> bool:
        s = self.covering(r, c)
        if s is None:
            return False
        self.spans.remove(s)
        return True

    def valid_spans(self, nrows: int) -> list[dict[str, int]]:
        """Merged areas that fit a table of `nrows` body rows, without overlaps. What gets printed."""
        out: list[dict[str, int]] = []
        taken: set[tuple[int, int]] = set()
        for s in self.spans:
            r, c, h, w = s["r"], s["c"], s["rows"], s["cols"]
            if h < 1 or w < 1 or (h == 1 and w == 1) or c < 0 or c + w > len(self.columns) or r < -1 or r + h > nrows:
                continue
            if r == -1 and h != 1:
                continue
            cells = {(rr, cc) for rr in range(r, r + h) for cc in range(c, c + w)}
            if cells & taken:
                continue
            taken |= cells
            out.append(dict(s))
        return out

    def _shift_spans(self, axis: str, at: int, delta: int) -> None:
        """Keep merged areas right when rows/columns are inserted (+1) or removed (-1) at `at`."""
        pos, size = ("r", "rows") if axis == "r" else ("c", "cols")
        kept = []
        for s in self.spans:
            if axis == "r" and s["r"] == -1:
                kept.append(s)  # the header row isn't affected by body-row edits
                continue
            start, length = s[pos], s[size]
            if delta > 0:
                if start >= at:
                    s[pos] = start + 1
                elif start < at < start + length:
                    s[size] = length + 1
            else:
                if at < start:
                    s[pos] = start - 1
                elif start <= at < start + length:
                    s[size] = length - 1
            if s[size] >= 1 and not (s["rows"] == 1 and s["cols"] == 1):
                kept.append(s)
        self.spans = kept

    def clear_spans_in_columns(self, first: int, last: int) -> None:
        """Un-merge anything touching these columns (used when columns are reordered)."""
        self.spans = [s for s in self.spans if s["c"] + s["cols"] - 1 < first or s["c"] > last]

    # --- editing helpers
    def add_row(self, values: list[str | None] | None = None) -> list[str | None]:
        row: list[str | None] = list(values or [])
        row += [None] * (len(self.columns) - len(row))
        for i, col in enumerate(self.columns):
            if col.formula and row[i] in (None, ""):
                row[i] = col.formula if col.formula.startswith("=") else "=" + col.formula
        self.rows.append(row)
        return row

    def insert_row(self, at: int, values: list[str | None] | None = None) -> list[str | None]:
        """Insert a body row (new rows get each column's default formula)."""
        row = self.add_row(values)
        self.rows.pop()
        at = max(0, min(at, len(self.rows)))
        self.rows.insert(at, row)
        if at < len(self.row_mm):
            self.row_mm.insert(at, 0.0)
        self._shift_refs("r", at, +1, skip=row)
        self._shift_spans("r", at, +1)
        return row

    def _shift_refs(self, axis: str, at: int, delta: int, skip: list | None = None) -> None:
        move = lambda v: shift_cell_refs(v, axis, at, delta) if v else v  # noqa: E731
        for row in self.rows:
            if row is not skip:
                row[:] = [move(v) for v in row]
        self.totals = {k: move(v) for k, v in self.totals.items()}
        for col in self.columns:
            col.formula = move(col.formula)

    def delete_row(self, r: int) -> None:
        del self.rows[r]
        del self.row_mm[r:r + 1]
        self._shift_refs("r", r, -1)
        self._shift_spans("r", r, -1)

    def insert_column(self, at: int, column: Column) -> None:
        at = max(0, min(at, len(self.columns)))
        self.columns.insert(at, column)
        for row in self.rows:
            row += [None] * (len(self.columns) - 1 - len(row))
            row.insert(at, column.formula if column.formula else None)
        self.totals = {str(int(k) + 1 if int(k) >= at else int(k)): v for k, v in self.totals.items()}
        self._shift_refs("c", at, +1)
        self._shift_spans("c", at, +1)

    def delete_column(self, c: int) -> None:
        del self.columns[c]
        for row in self.rows:
            if c < len(row):
                del row[c]
        self.totals = {str(int(k) - 1 if int(k) > c else int(k)): v for k, v in self.totals.items() if int(k) != c}
        self._shift_refs("c", c, -1)
        self._shift_spans("c", c, -1)

    def add_column(self, column: Column) -> None:
        self.columns.append(column)
        for r in self.rows:
            r.append(None)
        if column.formula:
            for r in self.rows:
                r[-1] = column.formula if column.formula.startswith("=") else "=" + column.formula

    def set_total(self, col: int, formula: str | None) -> None:
        if formula:
            self.totals[str(col)] = formula
        else:
            self.totals.pop(str(col), None)

    # --- evaluation
    def to_sheet(self, rows: list[list[str | None]] | None = None, with_totals: bool = True) -> SheetData:
        n = len(self.columns)
        src = self.rows if rows is None else rows
        fixed = [(list(r) + [None] * n)[:n] for r in src]
        totals = {int(k): v for k, v in self.totals.items() if k.isdigit() and int(k) < n} if with_totals else {}
        return SheetData([c.name for c in self.columns], fixed, totals)

    def evaluate(self, engine, locale=None) -> SheetResult:
        """`locale` lets sums see numbers typed with its decimal comma into text columns."""
        rows = None
        if locale is not None and locale.decimal == ",":
            rows = [[v.strip().replace(".", "").replace(",", ".") if v and _COMMA_NUMBER.fullmatch(v.strip()) else v
                     for v in row] for row in self.rows]
        return engine.evaluate(self.to_sheet(rows))

    def column_label(self, i: int) -> str:
        return index_to_col(i)

    def search_text(self) -> str:
        parts = [self.title, *(c.name for c in self.columns)]
        for r in self.rows:
            parts.extend(c for c in r if c and not c.startswith("="))
        return " ".join(p for p in parts if p)

    def text_fields(self) -> list[TextField]:
        """The title and typed text in text columns. Not column names (formulas refer to them), formulas or numbers."""
        out = [_attr_field(self, "title")] if self.title else []
        for r, row in enumerate(self.rows):
            for c, col in enumerate(self.columns):
                if col.kind == "text" and c < len(row) and row[c] and not row[c].startswith("=") and not self.is_covered(r, c):
                    out.append(TextField(f"cell:{r}:{c}", lambda r=r, c=c: self.rows[r][c] or "",
                                         lambda v, r=r, c=c: self.rows[r].__setitem__(c, v or None)))
        return out

    def slot_texts(self) -> list[tuple]:
        out = super().slot_texts()
        for row in self.rows:
            for c, value in enumerate(row):
                if value and "{{" in value:
                    out.append((lambda row=row, c=c: row[c] or "", lambda v, row=row, c=c: row.__setitem__(c, v)))
        return out

    def fill(self, record: dict[str, str], key, convention) -> None:
        """A {{slot}} filling a whole number or date cell becomes a real number or date."""
        from .paste import _iso, _number

        for row in self.rows:
            for c, value in enumerate(row):
                whole = re.fullmatch(r"\{\{\s*([^{}]+?)\s*\}\}", (value or "").strip())
                if whole and c < len(self.columns) and key(whole.group(1)) in record:
                    raw, kind = record[key(whole.group(1))], self.columns[c].kind
                    if kind == "number":
                        row[c] = _number(raw, convention) or raw or None
                    elif kind == "date":
                        row[c] = _iso(raw) or raw or None

    def suggest_rollover(self, plan) -> None:
        """Pairs like "New reading" -> "Old reading" (or "Index nou" -> "Index vechi")."""
        table = TablePlan()
        for i, col in enumerate(self.columns):
            stem = _stem(col.name, _NEW_WORDS)
            if stem is None:
                continue
            for j, other in enumerate(self.columns):
                if _stem(other.name, _OLD_WORDS) == stem:
                    table.carry[i] = j
                    table.clear.add(i)
        plan.tables[self.id] = table

    def roll_over(self, plan, context) -> None:
        table = plan.tables.get(self.id)
        if table is None:
            return
        computed = self.evaluate(context.engine, context.locale).cells
        old_rows = [list(r) + [None] * (len(self.columns) - len(r)) for r in self.rows]
        for r, row in enumerate(old_rows):
            new_row = list(row)
            for c in table.clear:
                if 0 <= c < len(new_row) and not str(row[c] or "").startswith("="):
                    new_row[c] = None
            for source, target in table.carry.items():
                if not (0 <= source < len(row) and 0 <= target < len(row)):
                    continue
                value = row[source]
                if value in (None, ""):
                    continue  # nothing new: keep what was there
                if str(value).startswith("="):  # carry what it worked out to
                    result = computed[r][source]
                    value = None if result is None else str(result)
                new_row[target] = value
            self.rows[r] = new_row
        for c, col in enumerate(self.columns):
            if col.kind == "date" and c not in table.clear and c not in table.carry.values():
                for row in self.rows:
                    if c < len(row) and not str(row[c] or "").startswith("="):
                        row[c] = moved(row[c], plan.months)

    def part(self, r1: int, c1: int, r2: int, c2: int) -> "TableBlock":
        """The rows r1..r2 (-1 = the header) and columns c1..c2 as a table of their own."""
        out = copy.deepcopy(self)
        out.id, top = new_id(), max(0, r1)
        out.columns = out.columns[c1:c2 + 1]
        out.row_mm = out.row_mm[top:max(top, r2 + 1)]
        out.rows = [row[c1:c2 + 1] for row in out.rows[top:r2 + 1]] if r2 >= 0 else []
        whole = r1 <= 0 and r2 >= len(self.rows) - 1
        out.totals = {str(int(k) - c1): v for k, v in self.totals.items() if c1 <= int(k) <= c2} if whole else {}
        out.spans = [{**s, "r": s["r"] - (top if s["r"] >= 0 else 0), "c": s["c"] - c1} for s in self.spans
                     if c1 <= s["c"] and s["c"] + s["cols"] - 1 <= c2 and (s["r"] < 0 or top <= s["r"] and s["r"] + s["rows"] - 1 <= r2)]
        return out

    def cleared(self) -> "TableBlock":
        c = copy.deepcopy(self)
        c.rows = []
        return c

    # --- serialization
    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["columns"] = [c.to_dict() for c in self.columns]
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TableBlock":
        data = dict(data)
        raw_cols = data.pop("columns", [])
        cols = [Column.from_dict(c) for c in raw_cols if isinstance(c, dict)] if isinstance(raw_cols, list) else []
        blk = super().from_dict(data)
        blk.columns = cols[:60]
        return blk  # type: ignore[return-value]

    def sanitize(self) -> None:
        self.blank_rows = int(clamp(self.blank_rows, 0, 200))
        self.width_pct = float(clamp(self.width_pct, 10, 100))
        self.head_mm = float(clamp(self.head_mm, 0, 200))
        self.row_mm = [float(clamp(v, 0, 200)) if isinstance(v, (int, float)) else 0.0 for v in self.row_mm[:10_000]]
        self.totals = {k: v for k, v in self.totals.items() if k.isascii() and k.isdigit() and len(k) < 4}
        self.spans = [s for s in self.spans if all(k in s for k in ("r", "c", "rows", "cols")) and s["rows"] >= 1 and s["cols"] >= 1
                      and s["r"] >= -1 and s["c"] >= 0 and s["rows"] < 10_000 and s["cols"] < 1_000][:2000]

    # --- rendering data
    def resolve(self, ctx: ResolveContext) -> dict[str, Any]:
        n = len(self.columns)
        headers = [c.name for c in self.columns]
        if not ctx.filled:
            return {
                "headers": headers,
                "cells": [[""] * n for _ in range(self.blank_rows)],
                "totals": {i: "" for i in range(n) if str(i) in self.totals},
                "has_totals": bool(self.totals),
                "spans": self.valid_spans(self.blank_rows),
            }
        res = self.evaluate(ctx.engine, ctx.locale)
        cells = [[self.cell_text(i, j, v, ctx) for j, v in enumerate(row)] for i, row in enumerate(res.cells)]
        totals = {i: self._show(v, self.columns[i], ctx) for i, v in res.totals.items()}
        return {"headers": headers, "cells": cells, "totals": totals, "has_totals": bool(self.totals),
                "spans": self.valid_spans(len(cells))}

    def cell_text(self, row: int | None, col: int, value: Any, ctx: ResolveContext) -> str:
        """What to print for one cell. Typed text is printed as typed (a phone number keeps its
        leading zero); formulas and number/date columns are formatted from the computed value."""
        raw = self.totals.get(str(col)) if row is None else (self.rows[row][col] if col < len(self.rows[row]) else None)
        c = self.columns[col]
        if raw and not raw.startswith("=") and c.kind == "text":
            return raw
        return self._show(value, c, ctx)

    @staticmethod
    def _show(v: Any, col: Column, ctx: ResolveContext) -> str:
        if v is None:
            return ""
        if isinstance(v, ErrorValue):
            return v.code
        if isinstance(v, Decimal):
            return format_number(v, ctx.locale, col.decimals)
        if isinstance(v, bool):
            return ctx.locale.true_word if v else ctx.locale.false_word
        if col.kind == "date":
            return _fmt_date(v, ctx)
        return str(v)

    def formula_display(self, row: int, col: int, locale) -> str:
        """Cell text as the user should see/edit it in `locale`."""
        raw = self.rows[row][col] or ""
        return localize(raw, locale) if raw.startswith("=") else raw


@register_block
@dataclass
class GroupBlock(Block):
    """Several blocks saved for reuse as one. Inserting splices its parts into the page, so a document
    never holds a group."""

    type = "group"
    blocks: list = field(default_factory=list)  # the parts, as block dicts

    def parts(self) -> list[Block]:
        return [block_from_dict(d) for d in self.blocks]

    def search_text(self) -> str:
        return " ".join(filter(None, (p.search_text() for p in self.parts())))

    def cleared(self) -> "GroupBlock":
        return GroupBlock(blocks=[p.cleared().to_dict() for p in self.parts()])

    def sanitize(self) -> None:
        self.blocks = [block_from_dict(d).to_dict() for d in self.blocks[:100]
                       if isinstance(d, dict) and d.get("type") != "group"]


@register_block
@dataclass
class ShapeBlock(Block):
    """A drawn shape kept for reuse, with a block that sat in it if it was saved with its contents. Inserting
    puts the shape on a sheet, so a page never holds one."""

    type = "shape"
    frame: dict = field(default_factory=dict)
    held: dict = field(default_factory=dict)  # the block inside, as saved

    def search_text(self) -> str:
        inside = block_from_dict(self.held).search_text() if self.held else ""
        return " ".join(t for t in (self.frame.get("text", ""), inside) if t)

    def sanitize(self) -> None:
        self.frame = clean_frame(self.frame) or {}
        if not (isinstance(self.held, dict) and isinstance(self.held.get("type"), str) and self.held["type"] != "shape"):
            self.held = {}

    def cleared(self) -> "ShapeBlock":
        inside = block_from_dict(self.held).cleared().to_dict() if self.held else {}
        return ShapeBlock(frame={**self.frame, "text": "", "runs": []}, held=inside)
