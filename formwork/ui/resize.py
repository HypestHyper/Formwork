"""Drag the inner edge of a side panel to make it wider or narrower; the width is remembered."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Graphene, Gtk  # noqa: E402
from ..i18n import _

HANDLE = 7
STEP = 24


def resizable(split: Adw.OverlaySplitView, content: Gtk.Widget, at_end: bool, low: int, high: int,
              width: int, remember: Callable[[int], None]) -> tuple[Gtk.Widget, Callable[[int], None]]:
    """Wrap a panel with a handle. Returns (widget to use as the split's sidebar, set_width).

    `at_end` is True for a panel on the right (its handle is on its left edge). `width` 0 keeps the
    split's own proportional width until the handle is first used.
    """
    handle = Gtk.Box(focusable=True, tooltip_text=_("Drag to resize (or use the arrow keys)"))
    handle.add_css_class("resize-handle")
    handle.set_size_request(HANDLE, -1)
    handle.set_cursor_from_name("col-resize")
    handle.update_property([Gtk.AccessibleProperty.LABEL], [_("Resize panel")])
    content.set_hexpand(True)
    box = Gtk.Box()
    for child in ((handle, content) if at_end else (content, handle)):
        box.append(child)
    current = [width]

    def set_width(value: int) -> None:
        room = split.get_width() or 10_000
        value = int(max(low, min(value, high, max(low, room - 360))))  # always leave room for the document
        current[0] = value
        split.set_max_sidebar_width(max(value, split.get_min_sidebar_width()))
        split.set_min_sidebar_width(value)
        split.set_max_sidebar_width(value)

    if width:
        set_width(width)

    start = [0]
    drag = Gtk.GestureDrag()

    def begin(gesture, x: float, _y: float) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        start[0] = box.get_width()

    def update(gesture, dx: float, _dy: float) -> None:
        # the handle moves with the panel, so measure the pointer against the split, which stays put
        ok, x, _y = gesture.get_point(None)
        if not ok:
            return
        found, point = handle.compute_point(split, Graphene.Point().init(x, 0))
        if found:
            set_width(split.get_width() - point.x if at_end else point.x)

    drag.connect("drag-begin", begin)
    drag.connect("drag-update", update)
    drag.connect("drag-end", lambda *_: remember(current[0] or box.get_width()))
    handle.add_controller(drag)

    keys = Gtk.EventControllerKey()

    def on_key(_c, keyval: int, *_a) -> bool:
        step = {Gdk.KEY_Left: -STEP, Gdk.KEY_Right: STEP}.get(keyval)
        if step is None:
            return False
        set_width((current[0] or box.get_width()) + (-step if at_end else step))
        remember(current[0])
        return True

    keys.connect("key-pressed", on_key)
    handle.add_controller(keys)
    return box, set_width
