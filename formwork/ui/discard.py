"""Letting go of widgets. A handler on a widget that points back at its owner makes a loop through GTK,
where Python's collector can't follow, so neither is ever freed. Cut those before dropping widgets."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, GObject, Gtk  # noqa: E402


# these have background jobs (rendering, spelling, exporting) that may still report back to them, so their
# fields are only cleared once any such job is long over
KEEP_FIELDS = {"EditorView", "PageCanvas", "PreviewPane", "SpellingPanel", "ScanView", "TableEditor"}
JOBS_DONE_MS = 120_000


def widgets_of(widget: Gtk.Widget) -> list:
    found, todo = [], [widget]
    while todo:
        w = todo.pop()
        found.append(w)
        child = w.get_first_child()
        while child is not None:
            todo.append(child)
            child = child.get_next_sibling()
    return found


def discard(parts: list) -> None:
    """`parts` (from `widgets_of`) are gone for good: drop their handlers and what we hung on them."""
    for w in parts:
        if w.get_root() is not None:
            continue  # it was put somewhere again: still in use
        controllers = w.observe_controllers()
        for controller in [controllers.get_item(i) for i in range(controllers.get_n_items())]:
            GObject.signal_handlers_destroy(controller)
        if isinstance(w, Gtk.TextView):
            GObject.signal_handlers_destroy(w.get_buffer())
        if isinstance(w, Gtk.ScrolledWindow):
            GObject.signal_handlers_destroy(w.get_hadjustment())
            GObject.signal_handlers_destroy(w.get_vadjustment())
        if isinstance(w, Gtk.DrawingArea):
            w.set_draw_func(None)
        GObject.signal_handlers_destroy(w)
        if type(w).__name__ not in KEEP_FIELDS:
            w.__dict__.clear()
    late = [w for w in parts if w.get_root() is None and type(w).__name__ in KEEP_FIELDS]
    if late:
        GLib.timeout_add(JOBS_DONE_MS, lambda: ([w.__dict__.clear() for w in late], late.clear(), False)[2])


def discard_later(parts: list, after_ms: int = 500) -> None:
    """Once GTK has finished with them (focus leaving, closing animations)."""
    GLib.timeout_add(after_ms, lambda: (discard(parts), False)[1])
