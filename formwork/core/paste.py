"""Cells copied from a spreadsheet (Excel, LibreOffice Calc, Google Sheets, a web page) turned into a table.

Spreadsheets put two things on the clipboard: HTML with a <table> (merged cells included) and plain text
with a tab between columns. Either will do. Nothing is executed and nothing is fetched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

from .blocks import Column, TableBlock
from .localization import EN, RO, Locale

MAX_ROWS, MAX_COLS = 1000, 40
MAX_INPUT = 4_000_000


@dataclass
class Grid:
    """Rows of cell text, plus merged areas as (row, column, rows, columns)."""

    rows: list[list[str]]
    spans: list[tuple[int, int, int, int]] = field(default_factory=list)
    canonical: bool = False  # numbers are known to use a decimal point (an Excel file)
    left_out: int = 0        # rows beyond the limit that were not read

    @property
    def width(self) -> int:
        return len(self.rows[0]) if self.rows else 0


class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.done = False
        self.rows: list[list[tuple[str, int, int]]] = []  # (text, rows, cols) per cell
        self.cell: list[str] | None = None
        self.size = (1, 1)
        self.skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("style", "script"):
            self.skip += 1
        elif tag == "table":
            self.depth += 1
        elif self.done or self.depth != 1:
            return
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._close()
            given = dict(attrs)
            self.size = (_count(given.get("rowspan")), _count(given.get("colspan")))
            self.cell = []
        elif tag in ("br", "p", "div") and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
        elif tag == "table":
            if self.depth == 1:
                self._close()
                self.done = bool(self.rows)
            self.depth = max(0, self.depth - 1)
        elif self.depth == 1 and tag in ("td", "th", "tr"):
            self._close()

    def handle_data(self, data: str) -> None:
        if self.cell is not None and not self.skip:
            self.cell.append(data)

    def _close(self) -> None:
        if self.cell is not None and self.rows and len(self.rows[-1]) < MAX_COLS:
            self.rows[-1].append((" ".join("".join(self.cell).split()), *self.size))
        self.cell = None


def _count(value) -> int:
    try:
        return max(1, min(MAX_ROWS, int(value)))
    except (TypeError, ValueError):
        return 1


def _from_html(html: str) -> Grid | None:
    parser = _Tables()
    try:
        parser.feed(html[:MAX_INPUT])
        parser.close()
    except Exception:  # noqa: BLE001 - a clipboard we can't read is simply not a table
        return None
    taken: dict[tuple[int, int], str] = {}
    spans = []
    width = 0
    height = min(MAX_ROWS, len(parser.rows))
    for r, row in enumerate(parser.rows[:height]):
        c = 0
        for text, rows, cols in row:
            while (r, c) in taken:
                c += 1
            rows, cols = min(rows, height - r), min(cols, MAX_COLS - c)
            if cols <= 0:
                break
            for i in range(rows):
                for j in range(cols):
                    taken[(r + i, c + j)] = text if (i, j) == (0, 0) else ""
            if rows > 1 or cols > 1:
                spans.append((r, c, rows, cols))
            c += cols
            width = max(width, c)
    if not height or not width:
        return None
    return Grid([[taken.get((r, c), "") for c in range(width)] for r in range(height)], spans)


_CLOSING = re.compile(r'(?:[^"]|"")*"(?=\t|\n|$)')


def _from_text(text: str) -> Grid | None:
    """Tab-separated lines. A cell with a line break in it arrives in quotes."""
    if "\t" not in text:
        return None
    rows: list[list[str]] = [[]]
    cell: list[str] = []
    quoted = False
    text = text[:MAX_INPUT].replace("\r\n", "\n").replace("\r", "\n")
    i = 0
    while i < len(text):
        ch = text[i]
        if quoted:
            if ch == '"' and text[i + 1:i + 2] == '"':
                cell.append('"')
                i += 1
            elif ch == '"' and text[i + 1:i + 2] in ("\t", "\n", ""):
                quoted = False
            else:
                cell.append(ch)
        elif ch == '"' and not cell and _CLOSING.match(text, i + 1):
            quoted = True
        elif ch in "\t\n":
            rows[-1].append(" ".join("".join(cell).split()))
            cell = []
            if ch == "\n":
                rows.append([])
        else:
            cell.append(ch)
        i += 1
    rows[-1].append(" ".join("".join(cell).split()))
    while rows and not any(rows[-1]):
        rows.pop()
    # a table has a tab on (nearly) every line; a paragraph with one stray tab does not
    if not rows or sum(len(r) > 1 for r in rows) < max(1, len(rows) * 0.8):
        return None
    width = min(MAX_COLS, max(len(r) for r in rows))
    return Grid([(r + [""] * width)[:width] for r in rows[:MAX_ROWS]])


def read_grid(html: str | None, text: str | None) -> Grid | None:
    """The cells on the clipboard, or None when it doesn't hold a table (a single cell is just text)."""
    grid = _from_html(html) if html and "<table" in html.lower() else None
    if grid is None and text:
        grid = _from_text(text)
    if grid is None or (len(grid.rows) * grid.width) < 2:
        return None
    return grid


# ------------------------------------------------------------------ what the columns hold

# a thousands group never starts with 0: "0.125" is a fraction wherever it comes from
_EN_NUMBER = re.compile(r"-?([1-9]\d{0,2}(,\d{3})+|\d+)(\.\d+)?")
_RO_NUMBER = re.compile(r"-?([1-9]\d{0,2}(\.\d{3})+|\d+)(,\d+)?")
_DATES = (re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})"), re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})"))
_TOTAL_WORDS = {"total", "totals", "grand total", "sum", "suma", "total general"}


def _convention(values: list[str], locale: Locale) -> Locale:
    """Whether the copied numbers use a decimal point or a decimal comma; the document's when unclear."""
    en = sum(bool(_EN_NUMBER.fullmatch(v)) and not _RO_NUMBER.fullmatch(v) for v in values)
    ro = sum(bool(_RO_NUMBER.fullmatch(v)) and not _EN_NUMBER.fullmatch(v) for v in values)
    return EN if en > ro else RO if ro > en else locale


def _number(value: str, convention: Locale) -> str | None:
    """The number in canonical form, or None. Leading zeros mean it is a code, not a number."""
    pattern = _RO_NUMBER if convention.decimal == "," else _EN_NUMBER
    if not pattern.fullmatch(value) or re.match(r"-?0\d", value):
        return None
    return value.replace(convention.thousands, "").replace(convention.decimal, ".")


def _iso(value: str) -> str | None:
    for i, pattern in enumerate(_DATES):
        m = pattern.fullmatch(value)
        if m:
            y, mo, d = (m.group(1), m.group(2), m.group(3)) if i == 0 else (m.group(3), m.group(2), m.group(1))
            try:
                return date(int(y), int(mo), int(d)).isoformat()
            except ValueError:
                return None
    return None


def canonical_cells(grid: Grid, columns: list, locale: Locale = EN) -> list[list[str]]:
    """The copied values ready to store in existing `columns`: numbers and dates in canonical form."""
    convention = EN if grid.canonical else _convention([v for row in grid.rows for v in row if v], locale)
    out = []
    for row in grid.rows:
        cells = []
        for c, value in enumerate(row):
            kind = columns[c].kind if c < len(columns) else "text"
            if kind == "number" and value:
                value = _number(value, convention) or value
            elif kind == "date" and value:
                value = _iso(value) or value
            cells.append(value)
        out.append(cells)
    return out


def to_table(grid: Grid, locale: Locale = EN) -> TableBlock:
    """A table block: the first row becomes the headings when it looks like headings."""
    width = grid.width
    flat = [v for row in grid.rows for v in row if v]
    convention = EN if grid.canonical else _convention(flat, locale)
    first = grid.rows[0]
    headed = len(grid.rows) > 1 and any(first) and not any(v and (_number(v, convention) or _iso(v)) for v in first)
    body = [list(r) for r in grid.rows[1 if headed else 0:]]
    columns, used = [], set()
    for c in range(width):
        name = (first[c] if headed else "").replace("[", "(").replace("]", ")").strip() or f"Column {c + 1}"
        base, n = name, 2
        while name.casefold() in used:
            name, n = f"{base} {n}", n + 1
        used.add(name.casefold())
        columns.append(Column(name))

    offset = 1 if headed else 0
    # cells inside a merged area are empty by construction and don't decide a column's type
    total_row = None
    if len(body) > 1 and body[-1] and body[-1][0].strip().rstrip(":").casefold() in _TOTAL_WORDS:
        total_row = body.pop()
    for c in range(width):
        values = [row[c] for row in body if row[c]]
        if values and all(_number(v, convention) is not None for v in values):
            columns[c].kind = "number"
            for row in body:
                if row[c]:
                    row[c] = _number(row[c], convention)
        elif values and all(_iso(v) for v in values):
            columns[c].kind = "date"
            for row in body:
                if row[c]:
                    row[c] = _iso(row[c])

    totals: dict[str, str] = {}
    if total_row is not None:
        sums = {}
        for c in range(1, width):
            number = _number(total_row[c], convention) if total_row[c] else None
            if number is not None and columns[c].kind == "number":
                if sum((Decimal(row[c]) for row in body if row[c]), Decimal(0)) == Decimal(number):
                    sums[str(c)] = f"=SUM([{columns[c].name}])"
        if sums and len(sums) == sum(1 for v in total_row[1:] if v):
            totals = sums
        else:
            body.append(total_row)  # not a plain sum: keep the row as it was copied

    table = TableBlock(columns=columns, rows=[[v or None for v in row] for row in body], totals=totals)
    for r, c, rows, cols in grid.spans:
        top = r - offset
        if headed and r == 0:
            if rows == 1 and cols > 1:
                table.merge(-1, c, -1, c + cols - 1)
        elif 0 <= top < len(table.rows):
            table.merge(top, c, min(len(table.rows) - 1, top + rows - 1), c + cols - 1)
    return table
