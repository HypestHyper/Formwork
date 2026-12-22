"""Find and replace across a document: headings, text, labels, table cells and text shapes."""

from __future__ import annotations

import re

from .pages import set_frame_text
from .model import Document


def _places(doc: Document):
    """(block id or "", get, set) for every editable string."""
    for block in doc.blocks():
        for item in block.text_fields():
            yield block.id, item.get, item.set
    for entry in doc.layout.pages.values():
        for frame in entry.get("frames", []):
            yield "", (lambda f=frame: f["text"]), (lambda v, f=frame: set_frame_text(f, v))


def _pattern(needle: str, match_case: bool, whole_word: bool) -> re.Pattern:
    body = re.escape(needle)
    if whole_word:
        body = rf"(?<!\w){body}(?!\w)"
    return re.compile(body, 0 if match_case else re.IGNORECASE)


def replace_in(get, put, pattern: re.Pattern, with_) -> int:
    """One match at a time, from the end: a paragraph's setter keeps bold and italic words right only for
    a change in one place."""
    found = list(pattern.finditer(get() or ""))
    for m in reversed(found):
        text = get() or ""
        put(text[:m.start()] + with_(m) + text[m.end():])
    return len(found)


def find(doc: Document, needle: str, match_case: bool = False, whole_word: bool = False) -> list[tuple[str, int]]:
    """(block id, how many) for every place that has it."""
    if not needle:
        return []
    pattern = _pattern(needle, match_case, whole_word)
    out = []
    for ident, get, _set in _places(doc):
        n = len(pattern.findall(get() or ""))
        if n:
            out.append((ident, n))
    return out


def replace_all(doc: Document, needle: str, with_: str, match_case: bool = False, whole_word: bool = False) -> int:
    """Returns how many were replaced."""
    if not needle:
        return 0
    pattern = _pattern(needle, match_case, whole_word)
    total = 0
    for _ident, get, put in list(_places(doc)):
        total += replace_in(get, put, pattern, lambda _m: with_)
    return total
