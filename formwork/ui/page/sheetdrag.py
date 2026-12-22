"""Dragging something from one sheet to another: an outline follows the pointer, and the page scrolls when it
is held at the top or bottom edge (a sheet is taller than the window, so the next one has to come into view)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import GLib, Graphene, Gtk  # noqa: E402

EDGE, STEP = 40, 18  # px from the edge where scrolling starts; px per tick


class SheetDrag:
    def __init__(self, canvas, grab: tuple[float, float], size: tuple[float, float]) -> None:
        """`grab`: where in the outline the pointer holds it, `size`: the outline's, both in px."""
        self.canvas, self.grab = canvas, grab
        self.sheet = None  # the sheet under the pointer, and the outline's corner on it in px
        self.x = self.y = 0.0
        self.pointer = (0.0, 0.0)  # in the canvas, which holds still while the pages scroll
        self.ghost = Gtk.Box(halign=Gtk.Align.START, valign=Gtk.Align.START, can_target=False)
        self.ghost.add_css_class("pg-ghost")
        self.ghost.set_size_request(round(size[0]), round(size[1]))
        self._on = None
        self._timer = GLib.timeout_add(30, self._scroll)

    def move(self, gesture: Gtk.Gesture, widget: Gtk.Widget) -> None:
        ok, x, y = gesture.get_point(None)
        found, at = widget.compute_point(self.canvas, Graphene.Point().init(x, y))
        if ok and found:
            self.move_to(at.x, at.y)

    def move_to(self, x: float, y: float) -> None:
        self.pointer = (x, y)
        best = None
        for sheet in self.canvas.sheets:
            found, at = self.canvas.compute_point(sheet.overlay, Graphene.Point().init(x, y))
            if found:
                away = max(-at.y, at.y - sheet.overlay.get_height(), 0)
                if best is None or away < best[0]:
                    best = (away, sheet, at.x, at.y)
        if best is None:
            return
        _away, self.sheet, px, py = best
        self.x, self.y = px - self.grab[0], py - self.grab[1]
        if self._on is not self.sheet.overlay:
            self._take_off()
            self._on = self.sheet.overlay
            self._on.add_overlay(self.ghost)
        self.ghost.set_margin_start(max(0, round(self.x)))
        self.ghost.set_margin_top(max(0, round(self.y)))

    def _scroll(self) -> bool:
        y, adj = self.pointer[1], self.canvas.get_vadjustment()
        if self._on is not None and (y < EDGE or y > self.canvas.get_height() - EDGE):
            adj.set_value(adj.get_value() + (-STEP if y < EDGE else STEP))
            self.move_to(*self.pointer)
        return True

    def _take_off(self) -> None:
        if self._on is not None:
            self._on.remove_overlay(self.ghost)
            self._on = None

    def finish(self) -> None:
        self._take_off()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
