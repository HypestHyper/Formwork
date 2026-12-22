"""Break a paragraph into lines around obstacles, with Pango (the library the PDF is laid out with).

Used by the page view to draw wrapped text, and by the PDF renderer to decide where a paragraph that
doesn't fit its sheet carries on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402


@dataclass
class Line:
    start: int          # character offset in the paragraph
    text: str
    x: float
    y: float
    layout: Pango.Layout
    left: float = 0.0   # the gap the line was fitted into
    width: float = 0.0
    last: bool = False  # ends its paragraph (so it is not justified)


def _attributes(runs: list, start: int, text: str) -> Pango.AttrList:
    """Bold, italic and underlined words, for the stretch of text beginning at character `start`."""
    attrs = Pango.AttrList()
    for a, b, style in runs:
        a, b = max(0, a - start), min(len(text), b - start)
        if b <= a:
            continue
        attr = (Pango.attr_weight_new(Pango.Weight.BOLD) if style == "b" else
                Pango.attr_style_new(Pango.Style.ITALIC) if style == "i" else
                Pango.attr_underline_new(Pango.Underline.SINGLE))
        attr.start_index, attr.end_index = len(text[:a].encode()), len(text[:b].encode())
        attrs.insert(attr)
    return attrs


def printer_context() -> Pango.Context:
    """Measure as the printer does: letter widths not snapped to screen pixels, so lines break alike at any zoom."""
    context = PangoCairo.FontMap.get_default().create_context()
    context.set_round_glyph_positions(False)
    options = cairo.FontOptions()
    options.set_hint_metrics(cairo.HINT_METRICS_OFF)
    options.set_hint_style(cairo.HINT_STYLE_NONE)
    PangoCairo.context_set_font_options(context, options)
    return context


def lay_out(text: str, font: Pango.FontDescription, runs: list, align: str, width: float, narrowest: float,
            gaps: Callable[[float, float], list[tuple[float, float]]], line_h: float | None = None,
            limit: float | None = None) -> tuple[list[Line], float, int | None]:
    """(lines, total height, cut). `gaps(top, bottom)` gives the free (from, to) stretches for a line at that
    height; every one at least `narrowest` wide is filled, left to right.

    With a `limit`, layout stops at that height and `cut` is the character where the next sheet takes over
    (None when it all fits). `line_h` overrides the font's own line height.
    """
    context = printer_context()

    def new_layout(content: str) -> Pango.Layout:
        layout = Pango.Layout.new(context)
        layout.set_text(content, -1)
        return layout

    probe = new_layout("Ag")
    probe.set_font_description(font)
    line_h = line_h or probe.get_pixel_size()[1] or 14
    lines: list[Line] = []
    y, offset = 0.0, 0

    def piece(content: str, start: int, avail: float) -> Pango.Layout:
        layout = new_layout(content)
        layout.set_font_description(font)
        layout.set_attributes(_attributes(runs, start, content))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_width(int(avail * Pango.SCALE))
        return layout

    for paragraph in text.split("\n"):
        done = 0
        while True:
            if limit is not None and y + line_h > limit + 0.5:
                return lines, y, offset + done
            free = [(max(0.0, x1), min(width, x2)) for x1, x2 in gaps(y, y + line_h)]
            free = [(x1, x2) for x1, x2 in free if x2 - x1 >= narrowest or (x1 <= 0 and x2 >= width)]
            if not free:
                if y < 20_000:
                    y += max(1.0, line_h / 4)  # too narrow here: go on below the picture
                    continue
                free = [(0.0, width)]
            for x1, x2 in free:
                avail = x2 - x1
                rest = paragraph[done:]
                layout = piece(rest, offset + done, avail)
                if layout.get_line_count() > 1:
                    second = layout.get_line_readonly(1)
                    take = len(rest.encode()[:second.start_index].decode("utf-8", "ignore"))
                else:
                    take = len(rest)
                take = take or len(rest)
                shown = rest[:take].rstrip()
                drawn = piece(shown, offset + done, -1 / Pango.SCALE)
                spare = max(0.0, avail - drawn.get_pixel_size()[0])
                x = x1 + {"center": spare / 2, "right": spare}.get(align, 0.0)
                done += take
                lines.append(Line(offset + done - take, shown, x, y, drawn, x1, avail, done >= len(paragraph)))
                if done >= len(paragraph):
                    break
            y += line_h
            if done >= len(paragraph):
                break
        offset += len(paragraph) + 1
    return lines, y, None
