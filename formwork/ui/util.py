"""Small GTK-free helpers for the UI."""

from __future__ import annotations

from html import escape

from ..index.fts import MARK_END, MARK_START


def snippet_markup(snippet: str) -> str:
    """FTS snippet (with control-char markers) -> safe Pango markup with matches in bold."""
    out: list[str] = []
    buf: list[str] = []
    for ch in snippet:
        if ch in (MARK_START, MARK_END):
            if buf:
                out.append(escape("".join(buf)))
                buf = []
            out.append("<b>" if ch == MARK_START else "</b>")
        else:
            buf.append(ch)
    if buf:
        out.append(escape("".join(buf)))
    return "".join(out)
