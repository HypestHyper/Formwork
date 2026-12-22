"""One form, many filled copies: each row of a list fills one.

A column fills the field with the same label, and any {{Column}} written in headings, text, table cells
or text shapes.
"""

from __future__ import annotations

import re

from .pages import set_frame_text
from .find import replace_in
from .localization import EN, Locale, locales
from .model import Document, new_id
from .paste import Grid, _convention

_SLOT = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
MAX_COPIES = 500


def _key(text: str) -> str:
    return " ".join(text.split()).strip(" :").casefold()


def _texts(doc: Document):
    """(get, set) for every piece of free text that may hold a {{slot}}."""
    for block in doc.blocks():
        yield from block.slot_texts()
    for entry in doc.layout.pages.values():
        for frame in entry.get("frames", []):
            yield (lambda f=frame: f["text"]), (lambda v, f=frame: set_frame_text(f, v))


def slots(doc: Document) -> list[str]:
    """What a list can fill, in the order it appears: field labels and {{names}}."""
    found: dict[str, str] = {}
    for block in doc.blocks():
        label = block.slot_label()
        if label:
            found.setdefault(_key(label), label)
    for get, _set in _texts(doc):
        for name in _SLOT.findall(get() or ""):
            found.setdefault(_key(name), name)
    return list(found.values())


def records(grid: Grid) -> list[dict[str, str]]:
    """The list's rows as {column: value}, using its first row as the column names."""
    names = [_key(v) for v in grid.rows[0]]
    return [{n: v for n, v in zip(names, row) if n} for row in grid.rows[1:MAX_COPIES + 1] if any(row)]


def matches(doc: Document, grid: Grid) -> list[str]:
    columns = {_key(v) for v in grid.rows[0]}
    return [s for s in slots(doc) if _key(s) in columns]


def convention_of(grid: Grid, doc: Document) -> Locale:
    """How the list writes numbers: Excel files always use a point; a CSV is judged by its values."""
    if grid.canonical:
        return EN
    return _convention([v for row in grid.rows[1:] for v in row if v], locales.get(doc.locale) or EN)


def fill(doc: Document, record: dict[str, str], convention: Locale | None = None) -> Document:
    """A copy of the document with one row of the list written in. The original is not touched."""
    convention = convention or locales.get(doc.locale) or EN
    copy = Document.from_dict(doc.to_dict())
    copy.id = new_id()
    shown = locales.get(copy.locale) or EN

    def typed(value: str) -> str:
        """A number from an Excel file, written the document's way."""
        if convention is EN and shown.decimal == "," and re.fullmatch(r"-?\d+\.\d+", value):
            return value.replace(".", ",")
        return value

    for block in copy.blocks():
        block.fill(record, _key, convention)
    for get, put in _texts(copy):
        replace_in(get, put, _SLOT, lambda m: typed(record.get(_key(m.group(1)), m.group(0))))
    return copy


def label_of(record: dict[str, str], number: int) -> str:
    first = next((v for v in record.values() if v), "")
    return first[:40] or f"Copy {number}"
