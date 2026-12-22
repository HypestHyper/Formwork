"""Tables to and from CSV and Excel (.xlsx) files, with the standard library only.

An .xlsx file is a zip of XML. We write plain values (numbers stay numbers) and read the first worksheet.
Nothing in a file is executed, and its size is limited before it is unpacked.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from .registry import Registry
from .blocks import TableBlock
from .localization import EN, Locale
from .modes import FILLED, ResolveContext
from .paste import MAX_COLS, MAX_ROWS, Grid

MAX_FILE = 20_000_000
MAX_UNPACKED = 60_000_000
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class SheetError(ValueError):
    pass


def table_rows(table: TableBlock, locale: Locale = EN) -> list[list[str]]:
    """Headings, the computed rows and the totals, as shown."""
    data = table.resolve(ResolveContext(FILLED, locale))
    rows = [list(data["headers"]), *[list(r) for r in data["cells"]]]
    if data["has_totals"]:
        rows.append([data["totals"].get(i, locale.total_label if i == 0 else "") for i in range(len(table.columns))])
    return rows


def _plain(table: TableBlock) -> list[list[object]]:
    """The same, with numbers as numbers (for Excel)."""
    data = table.resolve(ResolveContext(FILLED, EN))
    shown = table_rows(table, EN)
    out: list[list[object]] = [shown[0]]
    for r, row in enumerate(shown[1:]):
        cells: list[object] = []
        for c, text in enumerate(row):
            numeric = table.columns[c].kind == "number" or (r >= len(data["cells"]) and c in data["totals"])
            if numeric and text:
                try:
                    cells.append(Decimal(text))
                    continue
                except InvalidOperation:
                    pass
            cells.append(text)
        out.append(cells)
    return out


def write_csv(table: TableBlock, locale: Locale = EN) -> bytes:
    out = io.StringIO()
    # a decimal comma needs a semicolon between columns, which is what spreadsheets expect there
    writer = csv.writer(out, delimiter=";" if locale.decimal == "," else ",", lineterminator="\r\n")
    for row in table_rows(table, locale):
        # a cell starting like a formula must not run when the file is opened in a spreadsheet
        writer.writerow(["'" + v if v and v[0] in "=+-@\t\r" and not _is_number(v, locale) else v for v in row])
    return out.getvalue().encode("utf-8-sig")


def _is_number(text: str, locale: Locale) -> bool:
    try:
        Decimal(text.replace(locale.thousands, "").replace(locale.decimal, "."))
        return True
    except InvalidOperation:
        return False


def _column_name(i: int) -> str:
    name = ""
    i += 1
    while i:
        i, rest = divmod(i - 1, 26)
        name = chr(65 + rest) + name
    return name


_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def write_xlsx(table: TableBlock) -> bytes:
    rows = []
    for r, row in enumerate(_plain(table), 1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{_column_name(c)}{r}"
            if isinstance(value, Decimal):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            elif value:
                text = escape(_BAD_XML.sub("", str(value)))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
        rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{"".join(rows)}</sheetData></worksheet>')
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>",
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>",
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Table" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>",
        "xl/worksheets/sheet1.xml": sheet,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


def _grid(rows: list[list[str]], canonical: bool = False, left_out: int = 0) -> Grid:
    left_out += max(0, len(rows) - MAX_ROWS)
    rows = [[" ".join(v.split()) for v in r[:MAX_COLS]] for r in rows[:MAX_ROWS]]
    while rows and not any(rows[-1]):
        rows.pop()
    width = max((len(r) for r in rows), default=0)
    while width and all(len(r) < width or not r[width - 1] for r in rows):
        width -= 1
    if not rows or not width:
        raise SheetError("The file holds no cells.")
    return Grid([(r + [""] * width)[:width] for r in rows], canonical=canonical, left_out=left_out)


def read_csv(data: bytes) -> Grid:
    for encoding in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1250", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeError:
            continue
    first = text[:8000].split("\n", 1)[0]
    delimiter = max(";,\t", key=first.count)
    try:
        rows, extra = [], 0
        for row in csv.reader(io.StringIO(text), delimiter=delimiter):
            if len(rows) < MAX_ROWS:
                rows.append(row)
            else:
                extra += any(row)
    except csv.Error as e:
        raise SheetError(f"That CSV file can't be read ({e}).") from None
    return _grid(rows, left_out=extra)


def _column_index(ref: str) -> int:
    n = 0
    for ch in ref:
        if not "A" <= ch <= "Z":
            break
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xml(z: zipfile.ZipFile, name: str) -> ElementTree.Element:
    data = z.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise SheetError("That file uses XML features we don't accept.")
    return ElementTree.fromstring(data)


_DATE_FORMATS = {14, 15, 16, 17, 22, 27, 30, 36, 50, 57}


def _date_styles(z: zipfile.ZipFile, names: set[str]) -> set[int]:
    """The cell style numbers that show a date."""
    if "xl/styles.xml" not in names:
        return set()
    root = _xml(z, "xl/styles.xml")
    custom = set()
    for fmt in root.iter(f"{_NS}numFmt"):
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", fmt.get("formatCode", "")).lower()
        if "y" in code or "d" in code:
            custom.add(int(fmt.get("numFmtId", -1)))
    xfs = root.find(f"{_NS}cellXfs")
    return {i for i, xf in enumerate(xfs if xfs is not None else [])
            if int(xf.get("numFmtId", 0)) in _DATE_FORMATS | custom}


def _first_sheet(z: zipfile.ZipFile, names: set[str]) -> str:
    """The workbook's first tab (its file isn't necessarily sheet1.xml)."""
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
        first = next(iter(_xml(z, "xl/workbook.xml").iter(f"{_NS}sheet")), None)
        if first is not None:
            for r in _xml(z, "xl/_rels/workbook.xml.rels"):
                if r.get("Id") == first.get(rel):
                    target = r.get("Target", "").lstrip("/")
                    target = target if target.startswith("xl/") else f"xl/{target}"
                    if target in names:
                        return target
    sheets = sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                    key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()))
    if not sheets:
        raise SheetError("That file has no worksheet.")
    return sheets[0]


def read_xlsx(data: bytes) -> Grid:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise SheetError("That workbook is too large.")
            names = set(z.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                shared = ["".join(t.text or "" for t in si.iter(f"{_NS}t")) for si in _xml(z, "xl/sharedStrings.xml")]
            dates = _date_styles(z, names)
            sheet = _first_sheet(z, names)
            beyond = 0
            rows: dict[int, dict[int, str]] = {}
            for row in _xml(z, sheet).iter(f"{_NS}row"):
                r = int(row.get("r", len(rows) + 1)) - 1
                if not 0 <= r < MAX_ROWS:
                    beyond += r >= MAX_ROWS
                    continue
                cells = rows.setdefault(r, {})
                for k, cell in enumerate(row.findall(f"{_NS}c")):
                    c = _column_index(cell.get("r", "")) if cell.get("r") else k
                    if not 0 <= c < MAX_COLS:
                        continue
                    kind = cell.get("t", "n")
                    if kind == "inlineStr":
                        value = "".join(t.text or "" for t in cell.iter(f"{_NS}t"))
                    else:
                        value = cell.findtext(f"{_NS}v", "")
                        if kind == "s" and value:
                            value = shared[int(value)]
                        elif kind == "b":
                            value = "TRUE" if value == "1" else "FALSE"
                        elif kind == "n" and value and int(cell.get("s", 0)) in dates:
                            value = (date(1899, 12, 30) + timedelta(days=int(Decimal(value)))).isoformat()
                        elif kind == "n" and value:
                            value = format(Decimal(value).normalize() if Decimal(value) else Decimal(0), "f")
                    cells[c] = value
    except SheetError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, IndexError, ArithmeticError, RuntimeError) as e:
        raise SheetError(f"That workbook can't be read ({e.__class__.__name__}).") from None
    if not rows:
        raise SheetError("The file holds no cells.")
    height = max(rows) + 1
    width = max((max(c) for c in rows.values() if c), default=0) + 1
    return _grid([[rows.get(r, {}).get(c, "") for c in range(width)] for r in range(height)], True, beyond)


@dataclass(frozen=True)
class TableFormat:
    """A file format tables come from and go to. Register one to add it to Import and Export."""

    label: str
    suffixes: tuple[str, ...]                     # the first is what it is saved as
    read: Callable[[bytes], Grid]
    write: Callable[[TableBlock, Locale], bytes]
    magic: bytes = b""                            # how a file of this kind starts, whatever its name


table_formats: Registry[TableFormat] = Registry("table format")
table_formats.register("xlsx", TableFormat("Excel", (".xlsx",), read_xlsx, lambda table, _locale: write_xlsx(table), b"PK\x03\x04"))
table_formats.register("csv", TableFormat("CSV", (".csv", ".tsv", ".txt"), read_csv, write_csv))


def format_for(name: str) -> TableFormat | None:
    suffix = Path(name).suffix.lower()
    return next((f for _n, f in table_formats.items() if suffix in f.suffixes), None)


def read_table(name: str, data: bytes) -> Grid:
    if len(data) > MAX_FILE:
        raise SheetError("That file is larger than 20 MB.")
    for _name, kind in table_formats.items():
        if kind.magic and data.startswith(kind.magic):
            return kind.read(data)
    if name.lower().endswith((".xls", ".ods")):
        raise SheetError("Save it as .xlsx or .csv first.")
    kind = format_for(name)
    return (kind if kind and not kind.magic else table_formats["csv"]).read(data)
