"""Drawing the shape text must stay in, straight on a sheet: rectangle, ellipse, corner by corner, or
freehand. Also the page number you can drag.
"""

from __future__ import annotations

import math
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from ...core.elements import NUMBER_FORMATS
from ...core.pages import frames_for
from ..editor.widgets import slider
from ...core.pages import MAX_POINTS, circle, ellipse, rectangle, simplify, smooth_outline
from .. import pagepaint
from ..icons import icon
from .sheet import menu_key, pointer_delta, popover_menu
from ...i18n import _

TOOLS = (("circle", _("Circle"), "radio_button_unchecked", _("Drag to size the circle")),
         ("rectangle", _("Rectangle"), "crop_square", _("Drag from one corner to the other")),
         ("ellipse", _("Ellipse"), "egg", _("Drag across the area the ellipse fills")),
         ("corners", _("Corner by corner"), "edit", _("Click each corner; click the first one again, or press Enter, to finish")),
         ("freehand", _("Pen"), "draw", _("Hold the button and draw the outline")))
CLOSE_MM = 4.0  # a click this near the first corner closes the shape


class ShapeDrawer(Gtk.DrawingArea):
    """Covers one sheet while a shape is drawn. `done(points)` gets the polygon in paper mm, or None."""

    def __init__(self, tool: str, px_per_mm: float, done: Callable[[list | None], None], smoothing: int = 0) -> None:
        super().__init__(focusable=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.tool, self.px, self.done, self.smoothing = tool, px_per_mm, done, smoothing
        self.points: list[list[float]] = []
        self.pointer: tuple[float, float] | None = None
        self.start: tuple[float, float] | None = None
        self.add_css_class("pg-drawing")
        self.set_cursor_from_name("crosshair")
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Draw the text shape. Escape cancels.")])
        self.set_draw_func(self._draw)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self._moved(x, y))
        self.add_controller(motion)
        if tool == "corners":
            click = Gtk.GestureClick(button=1)
            click.connect("pressed", lambda _g, n, x, y: self.corner(x / self.px, y / self.px, n))
            self.add_controller(click)
        else:
            drag = Gtk.GestureDrag(button=1)
            drag.connect("drag-begin", lambda _g, x, y: self.begin(x / self.px, y / self.px))
            drag.connect("drag-update", lambda g, dx, dy: self.extend(*self._at(g, dx, dy)))
            drag.connect("drag-end", lambda g, dx, dy: self.end(*self._at(g, dx, dy)))
            self.add_controller(drag)

    def _at(self, gesture, dx: float, dy: float) -> tuple[float, float]:
        _ok, x, y = gesture.get_start_point()
        return (x + dx) / self.px, (y + dy) / self.px

    def _moved(self, x: float, y: float) -> None:
        self.pointer = (x / self.px, y / self.px)
        if self.tool == "corners" and self.points:
            self.queue_draw()

    # ------------------------------------------------------------ in millimetres
    def begin(self, x: float, y: float) -> None:
        self.grab_focus()
        self.start = (x, y)
        self.points = [[x, y]]

    def extend(self, x: float, y: float) -> None:
        if self.start is None:
            return
        if self.tool == "freehand":
            if math.hypot(x - self.points[-1][0], y - self.points[-1][1]) > 0.6:
                self.points.append([x, y])
        else:
            shape = {"rectangle": rectangle, "circle": circle}.get(self.tool, ellipse)
            self.points = shape(*self.start, x, y)
        self.queue_draw()

    def end(self, x: float, y: float) -> None:
        self.extend(x, y)
        if self.tool != "freehand":
            return self.finish(self.points)
        drawn = smooth_outline(self.points, self.smoothing)
        out = simplify(drawn + drawn[:1], 0.3)[:-1]
        self.finish(out if len(out) <= MAX_POINTS else simplify(drawn + drawn[:1], 1.5)[:-1])

    def corner(self, x: float, y: float, presses: int = 1) -> None:
        self.grab_focus()
        closing = len(self.points) >= 3 and (presses > 1 or math.hypot(x - self.points[0][0], y - self.points[0][1]) < CLOSE_MM)
        if closing:
            self.finish(self.points)
        else:
            self.points.append([round(x, 2), round(y, 2)])
            self.queue_draw()

    def finish(self, points: list) -> None:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        big_enough = len(points) >= 3 and max(xs) - min(xs) >= 12 and max(ys) - min(ys) >= 8
        self.done([[round(x, 2), round(y, 2)] for x, y in points] if big_enough else None)

    def _key(self, _c, keyval: int, *_a) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.done(None)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and self.tool == "corners":
            self.finish(self.points)
        elif keyval == Gdk.KEY_BackSpace and self.points:
            self.points.pop()
            self.queue_draw()
        else:
            return False
        return True

    def _draw(self, _area, cr, _w: int, _h: int) -> None:
        cr.set_source_rgba(*pagepaint.GUIDE, 0.06)
        cr.paint()
        if not self.points:
            return
        cr.scale(self.px, self.px)
        cr.set_source_rgb(*pagepaint.GUIDE)
        cr.set_line_width(2 / self.px)
        cr.move_to(*self.points[0])
        for point in self.points[1:]:
            cr.line_to(*point)
        if self.tool == "corners" and self.pointer:
            cr.line_to(*self.pointer)
        elif self.tool in ("rectangle", "ellipse", "circle"):
            cr.close_path()
        cr.stroke()
        if self.tool == "corners":
            cr.arc(self.points[0][0], self.points[0][1], CLOSE_MM / 2, 0, 6.2832)
            cr.stroke()


def shape_panel(canvas, sheet: int, close: Callable[[], None]) -> Gtk.Widget:
    """What the Shape button and the page menu offer for one sheet."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=8, margin_bottom=8, margin_start=8,
                  margin_end=8)
    box.set_size_request(250, -1)
    head = Gtk.Label(label=_("Draw a shape: it holds text or a picture"), xalign=0)
    head.add_css_class("heading")
    box.append(head)
    every = Gtk.CheckButton(label=_("On every page"), active=canvas.shape_for_all)
    every.connect("toggled", lambda b: setattr(canvas, "shape_for_all", b.get_active()))
    box.append(every)

    def pen(key: str):
        return lambda v: canvas.pen.__setitem__(key, v)

    box.append(slider(_("Smoothing"), canvas.pen["smoothing"], 0, 100, lambda v: pen("smoothing")(int(v)), 1))
    box.append(slider(_("Line (mm)"), canvas.pen["line"], 0, 5, pen("line"), 0.1))
    box.append(slider(_("Inside gap"), canvas.pen["pad_in"], 0, 20, pen("pad_in")))
    box.append(slider(_("Outside gap"), canvas.pen["pad_out"], 0, 30, pen("pad_out")))
    for tool, label, ic, tip in sorted(TOOLS, key=lambda t: t[0] != "freehand"):
        b = Gtk.Button(tooltip_text=tip)
        inner = Gtk.Box(spacing=8, halign=Gtk.Align.START)
        inner.append(icon(ic))
        inner.append(Gtk.Label(label=label))
        b.set_child(inner)
        b.add_css_class("menu-row")
        b.connect("clicked", lambda *_, tool=tool: (close(), canvas.start_shape(sheet, tool)))
        box.append(b)
    if frames_for(canvas.session.doc.layout.pages, sheet):
        b = Gtk.Button(label=_("Remove all shapes from this page"))
        b.add_css_class("menu-row")
        b.connect("clicked", lambda *_: (close(), canvas.clear_frames(sheet)))
        box.append(b)
    note = Gtk.Label(label=_("Shapes can reach the paper's edge. Most printers leave 5 mm there blank."),
                     wrap=True, xalign=0, max_width_chars=34)
    note.add_css_class("tiny")
    note.add_css_class("dim")
    box.append(note)
    return box


class NumberItem(Gtk.DrawingArea):
    """A sheet's page number. Drag it anywhere; right-click for alignment, style and where it applies."""

    def __init__(self, canvas, sheet: int, item: dict, said: str, family: str, px: float, overlay: Gtk.Overlay) -> None:
        super().__init__(halign=Gtk.Align.START, valign=Gtk.Align.START, focusable=True)
        self.canvas, self.sheet, self.item, self.px, self.said = canvas, sheet, item, px, said
        self.add_css_class("pg-picture")
        self.set_cursor_from_name("move")
        self.set_tooltip_text(_("Page number: drag to move it, right-click for more"))
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Page number {value}").format(value=said or '(not numbered)')])
        self.place(item["x"], item["y"])
        self.set_content_width(max(20, round(item["w"] * px)))
        self.set_content_height(max(10, round(max(item["h"], item["size"] * 0.49) * px)))

        def draw(_a, cr, _w: int, _h: int) -> None:
            cr.scale(px, px)
            pagepaint.element(cr, {**item, "x": 0.0, "y": 0.0}, family, None, canvas.number_of(sheet))

        self.set_draw_func(draw)
        drag = Gtk.GestureDrag(button=1)
        start: list = []
        moved: list = []

        def begin(gesture, _x, _y) -> None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.grab_focus()
            start.clear()
            moved.clear()

        def update(gesture, _dx, _dy) -> None:
            delta = pointer_delta(gesture, self, overlay, start)
            if delta:
                moved[:] = [self.item["x"] + delta[0] / px, self.item["y"] + delta[1] / px]
                self.place(*moved)

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", lambda *_: moved and canvas.move_number(sheet, *moved))
        self.add_controller(drag)
        right = Gtk.GestureClick(button=3)
        right.connect("pressed", lambda g, _n, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.menu(x, y)))
        self.add_controller(right)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

    def place(self, x: float, y: float) -> None:
        self.set_margin_start(max(0, round(x * self.px)))
        self.set_margin_top(max(0, round(y * self.px)))

    def _key(self, _c, keyval: int, _code: int, mods) -> bool:
        if menu_key(keyval, mods):
            self.menu(0, 0)
            return True
        step = 5.0 if mods & Gdk.ModifierType.SHIFT_MASK else 0.5
        move = {Gdk.KEY_Left: (-step, 0), Gdk.KEY_Right: (step, 0), Gdk.KEY_Up: (0, -step), Gdk.KEY_Down: (0, step)}.get(keyval)
        if move is None:
            return False
        self.canvas.move_number(self.sheet, self.item["x"] + move[0], self.item["y"] + move[1])
        return True

    def menu(self, x: float, y: float) -> Gtk.Popover:
        canvas, sheet = self.canvas, self.sheet
        own = "number" in canvas.session.doc.layout.pages.get(str(sheet), {})
        entries = [
            *[(label, lambda a=a: canvas.style_number(align=a), {"current": self.item.get("align") == a})
              for a, label in (("left", _("Align left")), ("center", _("Center")), ("right", _("Align right")))],
            None,
            *[(_("Show as “{example}”").format(example=example), lambda f=fmt: canvas.style_number(format=f), {"current": self.item["format"] == fmt})
              for fmt, example in NUMBER_FORMATS.items()],
            None,
            (_("Position on this page only"), lambda: canvas.separate_number(sheet, not own), {"checked": own}),
            None,
            (_("Hide number on this page"), lambda: canvas.set_numbered(sheet, False)),
        ]
        if canvas.session.doc.layout.number:
            entries.append((_("Reset position"), canvas.reset_number))
        return popover_menu(self, entries, x, y)


