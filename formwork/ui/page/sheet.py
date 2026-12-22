"""What lies on top of one sheet in the page view: pictures you can drag and resize, and the margin lines
you can drag.

Both are small overlay children placed by their start and top margins, so the rest of the sheet stays
clickable.
"""

from __future__ import annotations

import base64
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk  # noqa: E402

from ...core.wrap import WRAPS
from .. import clipboard, menu
from ..editor.widgets import slider
from .. import pagepaint
from ..icons import icon
from ...i18n import _

GRIP = 9  # width of a draggable margin line, px
SIDES = ("top", "right", "bottom", "left")


def popover_menu(parent: Gtk.Widget, actions: list, x: float, y: float) -> Gtk.Popover:
    """A right-click menu (see ui/menu.py)."""
    return menu.popup(parent, x, y, actions)


def menu_key(keyval: int, mods) -> bool:
    """The keyboard's way to a right-click menu."""
    return keyval == Gdk.KEY_Menu or keyval == Gdk.KEY_F10 and bool(mods & Gdk.ModifierType.SHIFT_MASK)


def pointer_delta(gesture: Gtk.GestureDrag, widget: Gtk.Widget, still: Gtk.Widget,
                  start: list) -> tuple[float, float] | None:
    """How far the pointer has gone since the drag began, measured against `still`: the dragged widget
    moves under the pointer, so its own coordinates can't be used."""
    ok, x, y = gesture.get_point(None)
    if not ok:
        return None
    found, now = widget.compute_point(still, Graphene.Point().init(x, y))
    if not found:
        return None
    if not start:
        began, sx, sy = gesture.get_start_point()
        found, at = widget.compute_point(still, Graphene.Point().init(sx, sy))
        start += [at.x, at.y] if began and found else [now.x, now.y]
    return now.x - start[0], now.y - start[1]


class PictureItem(Gtk.Overlay):
    """A picture on a sheet. Drag to move; drag the corner handle to resize (its shape never changes).
    Arrows move it, +/- resize it, Delete removes it, Menu or Shift+F10 opens its menu."""

    paste: Callable[[], None] = staticmethod(lambda: None)  # the page sets it

    def __init__(self, picture: dict, px_per_mm: float, sheet: Gtk.Overlay, on_change: Callable[[str], None],
                 on_remove: Callable[[], None]) -> None:
        super().__init__(halign=Gtk.Align.START, valign=Gtk.Align.START, focusable=True)
        self.picture, self.px, self.sheet = picture, px_per_mm, sheet
        self.on_change, self.on_remove = on_change, on_remove
        self.add_css_class("pg-picture")
        self.set_cursor_from_name("move")
        self.set_tooltip_text(_("Drag to move, drag the corner to resize, right-click for more"))
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Picture on the page")])
        data = base64.b64decode(picture["data"])
        self.area = Gtk.DrawingArea()
        self.data = data
        self.area.set_draw_func(lambda _a, cr, w, h: pagepaint.framed(cr, data, self.picture, w, h))
        self.set_child(self.area)
        self.place()
        self._drag(self, self._move, "move")
        # small handles in all four corners, seen only on hover or focus
        for sx, sy, cursor in ((-1, -1, "nw-resize"), (1, -1, "ne-resize"), (-1, 1, "sw-resize"), (1, 1, "se-resize")):
            handle = Gtk.Box(halign=Gtk.Align.START if sx < 0 else Gtk.Align.END,
                             valign=Gtk.Align.START if sy < 0 else Gtk.Align.END)
            handle.add_css_class("pg-handle")
            handle.set_size_request(7, 7)
            handle.set_cursor_from_name(cursor)
            self.add_overlay(handle)
            self._drag(handle, lambda before, dx, dy, c=(sx, sy): self._resize(before, dx, dy, c), "resize")
            if sx > 0 and sy > 0:
                self.handle = handle
        right = Gtk.GestureClick(button=3)
        right.connect("pressed", lambda g, _n, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.menu(x, y)))
        self.add_controller(right)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

    def place(self) -> None:
        p = self.picture
        self.set_margin_start(max(0, round(p["x"] * self.px)))
        self.set_margin_top(max(0, round(p["y"] * self.px)))
        self.area.set_content_width(max(8, round(p["w"] * self.px)))
        self.area.set_content_height(max(4, round(p["h"] * self.px)))

    def _drag(self, widget: Gtk.Widget, apply: Callable, what: str) -> None:
        drag = Gtk.GestureDrag()
        before: dict = {}
        start: list = []

        def begin(gesture, _x, _y) -> None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.grab_focus()
            before.clear()
            before.update(self.picture)
            start.clear()

        def update(gesture, _dx, _dy) -> None:
            delta = pointer_delta(gesture, widget, self.sheet, start)
            if delta:
                apply(before, delta[0] / self.px, delta[1] / self.px)
                self.place()

        def end(_gesture, _dx, _dy) -> None:
            if before and before != self.picture:
                self.on_change(what)

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        widget.add_controller(drag)

    def _move(self, before: dict, dx: float, dy: float) -> None:
        self.picture["x"] = round(max(0.0, before["x"] + dx), 2)
        self.picture["y"] = round(before["y"] + dy, 2)

    def _resize(self, before: dict, dx: float, dy: float, corner: tuple[int, int] = (1, 1)) -> None:
        """Drag one corner (sx, sy); the opposite one stays put."""
        sx, sy = corner
        gw, gh = dx * sx, dy * sy
        if before.get("free"):
            w, h = max(5.0, min(600.0, before["w"] + gw)), max(3.0, min(600.0, before["h"] + gh))
        else:
            ratio = before["h"] / before["w"]
            # the pointer's movement projected on the diagonal: no jump when it strays off it
            w = max(5.0, min(600.0, before["w"] + (gw + gh * ratio) / (1 + ratio * ratio)))
            h = w * ratio
        self.picture["w"], self.picture["h"] = round(w, 2), round(h, 2)
        if sx < 0:
            self.picture["x"] = round(max(0.0, before["x"] + before["w"] - w), 2)
        if sy < 0:
            self.picture["y"] = round(before["y"] + before["h"] - h, 2)

    def set_free(self, free: bool) -> None:
        """Let the picture be stretched, or give it its own proportions back."""
        self.picture["free"] = free
        ratio = pagepaint.ratio_of(self.data)
        if not free and ratio:
            self.picture["h"] = round(self.picture["w"] * ratio, 2)
        self.place()
        self.area.queue_draw()
        self.on_change("wrap")

    def copy(self) -> None:
        clipboard.copy("picture", self.picture)

    def look(self) -> Gtk.Popover:
        """Space around it, outline and corners."""
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=8, margin_bottom=8, margin_start=8,
                      margin_end=8)

        def put(key: str, value) -> None:
            self.picture[key] = value
            self.area.queue_draw()

        box.append(slider(_("Space (mm)"), self.picture["pad"], 0, 30, lambda v: put("pad", v)))
        box.append(slider(_("Outline (mm)"), self.picture["frame"], 0, 5, lambda v: put("frame", v), 0.1))
        box.append(slider(_("Corners (mm)"), self.picture["radius"], 0, 60, lambda v: put("radius", v)))
        color = Gtk.Button(label=_("Outline colour…"), halign=Gtk.Align.START)

        def pick(_b) -> None:
            # not a ColorDialogButton: this panel closes as the dialog opens, which would cancel its answer
            root, start = self.get_root(), Gdk.RGBA()
            start.parse(self.picture["color"])

            def done(dialog, result) -> None:
                try:
                    c = dialog.choose_rgba_finish(result)
                except GLib.Error:
                    return  # cancelled
                put("color", "#%02x%02x%02x" % tuple(round(v * 255) for v in (c.red, c.green, c.blue)))
                self.on_change("wrap")

            pop.popdown()
            Gtk.ColorDialog(title=_("Outline colour"), with_alpha=False).choose_rgba(root, start, None, done)

        color.connect("clicked", pick)
        box.append(color)
        pop.set_child(box)
        pop.set_parent(self)

        def closed(p) -> None:  # lay the text out again once, not on every step of a slider
            GLib.idle_add(lambda: (p.unparent(), self.on_change("wrap"), False)[2])

        pop.connect("closed", closed)
        pop.popup()
        return pop

    def _key(self, _c, keyval: int, _code: int, mods) -> bool:
        if menu_key(keyval, mods):
            self.menu(0, 0)
            return True
        if mods & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_c, Gdk.KEY_x):
            self.copy()
            if keyval == Gdk.KEY_x:
                self.on_remove()
            return True
        step = 5.0 if mods & Gdk.ModifierType.SHIFT_MASK else 0.5
        move = {Gdk.KEY_Left: (-step, 0), Gdk.KEY_Right: (step, 0), Gdk.KEY_Up: (0, -step), Gdk.KEY_Down: (0, step)}.get(keyval)
        if move:
            self._move(dict(self.picture), *move)
        elif keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self._resize(dict(self.picture), 2, 0)
        elif keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self._resize(dict(self.picture), -2, 0)
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.on_remove()
            return True
        else:
            return False
        self.place()
        self.on_change("move" if move else "resize")
        return True

    def menu(self, x: float, y: float) -> Gtk.Popover:
        only, free = self.picture["filled_only"], self.picture["free"]

        def toggle() -> None:
            self.picture["filled_only"] = not only
            self.on_change("blank")

        def wrap(value: str) -> None:
            self.picture["wrap"] = value
            self.on_change("wrap")

        names = {"front": _("In front of text"), "box": _("Square wrapping"), "shape": _("Tight wrapping")}
        return popover_menu(self, [
            (_("Cut"), lambda: (self.copy(), self.on_remove()), {"accel": menu.CUT}),
            (_("Copy"), self.copy, {"accel": menu.COPY}),
            (_("Paste"), self.paste, {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()}),
            (_("Delete"), self.on_remove, {"accel": _("Delete")}),
            None,
            *[(names.get(key, _(label)), lambda key=key: wrap(key), {"current": self.picture["wrap"] == key})
              for key, label in WRAPS.items()],
            None,
            (_("Print on blank copies"), toggle, {"checked": not only}),
            (_("Lock aspect ratio"), lambda: self.set_free(not free), {"checked": not free}),
            None,
            (_("Format picture…"), self.look),
        ], x, y)


def margin_grips(sheet: Gtk.Overlay, margins: tuple, width_mm: float, height_mm: float, px_per_mm: float,
                 preview: Callable[[tuple | None], None], apply: Callable[[tuple], None],
                 most: float = 100.0) -> list[Gtk.Widget]:
    """The four margin lines as draggable strips over `sheet`.

    `preview` is called with the margins while dragging, `apply` once when the line is let go.
    """
    grips = []
    top, right, bottom, left = margins
    page_w, page_h = round(width_mm * px_per_mm), round(height_mm * px_per_mm)
    for i, side in enumerate(SIDES):
        across = side in ("top", "bottom")
        at = {"top": top, "bottom": height_mm - bottom, "left": left, "right": width_mm - right}[side] * px_per_mm
        grip = Gtk.Box(halign=Gtk.Align.START, valign=Gtk.Align.START, focusable=True,
                       tooltip_text=_("Drag to change the {side} margin (arrow keys work too)").format(side=side))
        grip.add_css_class("pg-grip")
        grip.set_cursor_from_name("row-resize" if across else "col-resize")
        grip.set_size_request(page_w if across else GRIP, GRIP if across else page_h)
        grip.set_margin_top(max(0, round(at - GRIP / 2)) if across else 0)
        grip.set_margin_start(0 if across else max(0, round(at - GRIP / 2)))
        grip.update_property([Gtk.AccessibleProperty.LABEL], [f"{side.capitalize()} margin"])
        _wire_grip(grip, sheet, i, margins, width_mm, height_mm, px_per_mm, preview, apply, most)
        sheet.add_overlay(grip)
        grips.append(grip)
    return grips


def moved_margin(margins: tuple, side: int, dx_mm: float, dy_mm: float, width_mm: float, height_mm: float,
                 most: float = 100.0) -> tuple:
    """`margins` after dragging one line by (dx, dy); never past the opposite line."""
    delta = {0: dy_mm, 1: -dx_mm, 2: -dy_mm, 3: dx_mm}[side]
    opposite = margins[(side + 2) % 4]
    room = (height_mm if side in (0, 2) else width_mm) - opposite - 20
    out = list(margins)
    out[side] = round(max(0.0, min(most, room, margins[side] + delta)) * 2) / 2  # half-millimetre steps
    return tuple(out)


def _wire_grip(grip, sheet, side, margins, width_mm, height_mm, px, preview, apply, most) -> None:
    drag = Gtk.GestureDrag()
    start: list = []
    latest: list = [margins]

    def begin(gesture, _x, _y) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        start.clear()
        latest[0] = margins

    def update(gesture, _dx, _dy) -> None:
        delta = pointer_delta(gesture, grip, sheet, start)
        if delta:
            latest[0] = moved_margin(margins, side, delta[0] / px, delta[1] / px, width_mm, height_mm, most)
            preview(latest[0])

    def end(_gesture, _dx, _dy) -> None:
        preview(None)
        if latest[0] != margins:
            apply(latest[0])

    drag.connect("drag-begin", begin)
    drag.connect("drag-update", update)
    drag.connect("drag-end", end)
    grip.add_controller(drag)
    keys = Gtk.EventControllerKey()

    def key(_c, keyval: int, *_a) -> bool:
        step = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(keyval)
        if step is None:
            return False
        new = moved_margin(margins, side, *step, width_mm, height_mm, most)
        if new != margins:
            apply(new)
        return True

    keys.connect("key-pressed", key)
    grip.add_controller(keys)
