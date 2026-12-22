"""A paragraph laid out line by line around the pictures on its sheet, as it prints.

GtkTextView can't wrap around anything, so while a paragraph beside a picture isn't being edited it is
drawn here; clicking it brings back the text box (narrowed to stay clear of the picture) with the cursor
where you clicked.
"""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, Pango, PangoCairo  # noqa: E402

from ...core.wrap import MIN_LINE
from ...render.linebreak import Line, lay_out  # noqa: F401  (re-exported for the page views)
from ...i18n import _


class FlowedText(Gtk.DrawingArea):
    """The drawn paragraph. `on_edit(offset)` is called when it is clicked or activated."""

    def __init__(self, on_edit: Callable[[int], None]) -> None:
        super().__init__(focusable=True, accessible_role=Gtk.AccessibleRole.GROUP)
        self.lines: list[Line] = []
        self.color = (0.0, 0.0, 0.0)
        self.set_cursor_from_name("text")
        self.set_draw_func(self._draw)
        click = Gtk.GestureClick(button=1)
        click.connect("released", lambda _g, _n, x, y: on_edit(self.offset_at(x, y)))
        self.on_edit = on_edit
        self.add_controller(click)
        keys = Gtk.EventControllerFocus()
        # only when tabbed to: focus also lands here by itself when a dialog closes or the page is rebuilt
        keys.connect("enter", lambda *_: self.get_root().get_focus_visible() and on_edit(len(self.text)))
        self.add_controller(keys)
        self.text = ""

    def show_lines(self, text: str, lines: list[Line], height: float, color: str, justify: bool = False) -> None:
        self.text, self.lines = text, lines
        for line in lines if justify else []:
            if not line.last and " " in line.text.strip():  # one word in a narrow gap stays as it is, not letter-spaced
                line.layout.set_width(int(line.width * Pango.SCALE))
                line.layout.set_justify(True)
                line.layout.set_justify_last_line(True)
        if len(color) == 7:
            self.color = tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[assignment]
        else:
            self.color = (0.0, 0.0, 0.0)
        self.set_content_height(int(height) + 2)
        self.update_property([Gtk.AccessibleProperty.LABEL], [text or _("Empty paragraph")])
        self.queue_draw()

    def offset_at(self, x: float, y: float) -> int:
        """Which character was clicked."""
        line = next((l for l in reversed(self.lines) if l.y <= y), self.lines[0] if self.lines else None)
        if line is None:
            return 0
        inside, index, trailing = line.layout.xy_to_index(int((x - line.x) * Pango.SCALE), 0)
        if not inside and x > line.x:
            return line.start + len(line.text)
        return line.start + len(line.text.encode()[:index].decode("utf-8", "ignore")) + trailing

    def _draw(self, _area, cr, _w: int, _h: int) -> None:
        cr.set_source_rgb(*self.color)
        for line in self.lines:
            cr.move_to(line.x, line.y + 1)  # as wide as the printed paragraph
            PangoCairo.show_layout(cr, line.layout)


def narrowest_px(px: Callable[[float], int]) -> float:
    return float(px(MIN_LINE))
