"""Small widget helpers shared by the block editors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene, Gtk, Pango  # noqa: E402

from ...core.formulas import FormulaEngine  # noqa: E402
from ...render.linebreak import printer_context  # noqa: E402
from ...core.localization import Locale  # noqa: E402
from ...core.session import EditSession  # noqa: E402
from ..icons import icon  # noqa: E402
from ..selectable import selectable


@dataclass
class EditorContext:
    """What a block editor needs. Editors mutate the block, then call ``changed``."""

    session: EditSession
    locale: Locale
    engine: FormulaEngine

    def changed(self, block, field: str) -> None:
        self.session.changed(f"{block.id}:{field}")


def calm(widget: Gtk.Widget) -> Gtk.Widget:
    """Scrolling over a number or slider must not change it: the wheel belongs to whatever scrolls around it."""
    controllers = widget.observe_controllers()
    for i in range(controllers.get_n_items()):
        c = controllers.get_item(i)
        if isinstance(c, Gtk.EventControllerScroll):
            c.set_propagation_phase(Gtk.PropagationPhase.NONE)
    return widget


class WrapEntry(Gtk.Entry):
    """An entry on the page that is as tall, and reads, like its wrapped text prints. Text too long for one line
    is drawn on as many as it takes, also while typing, with the cursor and selection; clicks and Up/Down
    follow those lines. It stays one string: there are no line breaks in it."""

    line = 1.35  # the printed line height, in ems (render/css.py)
    air = 0      # px of height beyond the text (a table cell's padding)
    room = 0.0   # px the printed text has, when that is known better than from the widget's own width
    wraps = True  # False for what print never wraps (a field's label)
    flow = None   # (lines, height) when it runs on both sides of a picture, drawn so while not typed in

    def __init__(self, **props) -> None:
        super().__init__(**props)
        self.connect("changed", lambda *_: self.queue_resize())
        self.connect("state-flags-changed", lambda *_: (self.flow and self.queue_resize(), self.queue_draw()))
        self.connect("notify::cursor-position", lambda *_: self.queue_draw())
        self.connect("notify::selection-bound", lambda *_: self.queue_draw())
        self._anchor = 0
        click = Gtk.GestureDrag(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("drag-begin", self._press)
        click.connect("drag-update", self._drag_to)
        self.add_controller(click)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._up_down)
        self.add_controller(keys)

    def wrapped(self, width: int):
        """The text broken to `width` px, or None while it fits on one line."""
        if not self.wraps or width <= 0 or not self.get_text():
            return None
        layout = Pango.Layout.new(printer_context())
        layout.set_font_description(self.get_pango_context().get_font_description())
        layout.set_text(self.get_text(), -1)
        attrs = self.get_attributes().copy() if self.get_attributes() else Pango.AttrList()
        attrs.insert(Pango.attr_insert_hyphens_new(False))  # print splits a long word without one
        layout.set_attributes(attrs)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_width(int((self.room or width + 1) * Pango.SCALE))
        layout.set_alignment(Pango.Alignment.CENTER if 0.25 < self.get_alignment() < 0.75 else
                             Pango.Alignment.RIGHT if self.get_alignment() >= 0.75 else Pango.Alignment.LEFT)
        layout.set_line_spacing(self.line / 1.362)  # 1.362: the page font's own line height
        return layout if layout.get_line_count() > 1 else None

    def _top(self, layout) -> float:
        return max(0, (self.get_height() - layout.get_pixel_size()[1]) / 2)

    def _position_at(self, layout, x: float, y: float) -> int:
        _inside, index, trailing = layout.xy_to_index(int(x * Pango.SCALE), int((y - self._top(layout)) * Pango.SCALE))
        return len(self.get_text().encode()[:index].decode("utf-8", "ignore")) + trailing

    def _press(self, gesture, x: float, y: float) -> None:
        layout = self.wrapped(self.get_width())
        if layout is None:
            gesture.set_state(Gtk.EventSequenceState.DENIED)  # one line: the entry does it all itself
            return
        found, bounds = self.compute_bounds(self)
        left = -bounds.get_x() if found else 0  # the gesture counts from the border, the text from inside it
        self._start = (x - left, y - (-bounds.get_y() if found else 0))
        self._anchor = self._position_at(layout, *self._start)
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.grab_focus_without_selecting()
        self.set_position(self._anchor)

    def _drag_to(self, _gesture, dx: float, dy: float) -> None:
        layout = self.wrapped(self.get_width())
        if layout is not None and (abs(dx) > 2 or abs(dy) > 2):
            self.select_region(self._anchor, self._position_at(layout, self._start[0] + dx, self._start[1] + dy))

    def _up_down(self, _c, keyval: int, _code: int, state) -> bool:
        """Up and Down move a line within wrapped text; past the first or last they act as usual."""
        if keyval not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        layout = self.wrapped(self.get_width())
        if layout is None:
            return False
        at = layout.index_to_pos(len(self.get_text()[:self.get_position()].encode()))
        y = (at.y + at.height * (1.5 if keyval == Gdk.KEY_Down else -0.5)) / Pango.SCALE
        if not 0 <= y <= layout.get_pixel_size()[1]:
            return False
        new = self._position_at(layout, at.x / Pango.SCALE, y + self._top(layout))
        if state & Gdk.ModifierType.SHIFT_MASK:
            bounds = self.get_selection_bounds()
            anchor = self.get_position() if not bounds else bounds[0] if bounds[1] == self.get_position() else bounds[1]
            self.select_region(anchor, new)
        else:
            self.set_position(new)
        return True

    def _flowing(self):
        return self.flow if not self.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN else None

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        least, natural, base, natural_base = Gtk.Entry.do_measure(self, orientation, for_size)
        rows = getattr(self, "at", (0, 0, 1, 1))[2]
        if orientation == Gtk.Orientation.VERTICAL and rows > 1:  # a merged cell: as tall as the rows it covers
            row = max(least, self.create_pango_layout("Ag").get_pixel_size()[1] + getattr(self, "air", 0)) + 3  # + its rule
            floor = rows * row - 3
            least, natural = max(least, floor), max(natural, floor)
        if orientation == Gtk.Orientation.HORIZONTAL and not self.wraps:
            # just its own text, measured now that the page's font applies
            text = self.get_text() or self.get_placeholder_text() or ""
            wide = self.create_pango_layout(text).get_pixel_size()[0] + 3
            return wide, wide, -1, -1
        if orientation == Gtk.Orientation.VERTICAL and self._flowing():
            tall = int(self._flowing()[1]) + 2
            return max(least, tall), max(natural, tall), -1, -1
        if orientation == Gtk.Orientation.VERTICAL:
            layout = self.wrapped(for_size if for_size > 0 else self.get_width())
            if layout is not None:
                tall = layout.get_pixel_size()[1] + self.air
                return max(least, tall), max(natural, tall), -1, -1
        return least, natural, base, natural_base

    def do_snapshot(self, snapshot) -> None:
        if self._flowing():
            for line in self._flowing()[0]:
                snapshot.save()
                snapshot.translate(Graphene.Point().init(line.x, line.y + 1))
                snapshot.append_layout(line.layout, self.get_color())
                snapshot.restore()
            return
        layout = self.wrapped(self.get_width())
        if layout is None:
            Gtk.Entry.do_snapshot(self, snapshot)
            return
        color = self.get_color()
        focused = bool(self.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN)
        snapshot.save()
        snapshot.translate(Graphene.Point().init(0, self._top(layout)))
        text = self.get_text()
        bounds = self.get_selection_bounds() if focused else ()
        if bounds:  # shade each selected stretch behind the letters
            shade = color.copy()
            shade.alpha = 0.18
            first, last = (len(text[:i].encode()) for i in bounds)
            lines = layout.get_iter()
            while True:
                line = lines.get_line_readonly()
                a, b = max(first, line.start_index), min(last, line.start_index + line.length)
                if b > a:
                    _ink, box = lines.get_line_extents()
                    x1, x2 = line.index_to_x(a, False), line.index_to_x(b, False)
                    snapshot.append_color(shade, Graphene.Rect().init(
                        (box.x + min(x1, x2)) / Pango.SCALE, box.y / Pango.SCALE,
                        abs(x2 - x1) / Pango.SCALE, box.height / Pango.SCALE))
                if not lines.next_line():
                    break
        snapshot.append_layout(layout, color)
        if focused and not bounds:
            at = layout.index_to_pos(len(text[:self.get_position()].encode()))
            snapshot.append_color(color, Graphene.Rect().init(at.x / Pango.SCALE, at.y / Pango.SCALE, 1.2,
                                                              at.height / Pango.SCALE))
        snapshot.restore()


def entry(text: str = "", on_change: Callable[[str], None] | None = None, placeholder: str = "", *classes: str, **props) -> Gtk.Entry:
    props.setdefault("hexpand", True)
    kind = WrapEntry if "pg-entry" in classes else Gtk.Entry  # on the page, text wraps as it prints
    e = kind(text=text or "", placeholder_text=placeholder, **props)
    e.set_property("enable-undo", False)  # the session provides one undo for the whole document
    for c in classes:
        e.add_css_class(c)
    if on_change:
        e.connect("changed", lambda w: on_change(w.get_text()))
    return e


def text_area(text: str, on_change: Callable[[str], None], *classes: str) -> Gtk.TextView:
    tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, hexpand=True, top_margin=8, bottom_margin=8, left_margin=12, right_margin=12)
    tv.add_css_class("textarea")
    for c in classes:
        tv.add_css_class(c)
    buf = tv.get_buffer()
    buf.set_enable_undo(False)
    buf.set_text(text or "")
    buf.connect("changed", lambda b: on_change(b.get_text(b.get_start_iter(), b.get_end_iter(), False)))
    return tv


def labeled(text: str, widget: Gtk.Widget, expand: bool = False) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=expand)
    lbl = selectable(Gtk.Label(label=text, xalign=0))
    lbl.add_css_class("tiny")
    lbl.add_css_class("dim")
    box.append(lbl)
    box.append(widget)
    return box


def segmented(options: Sequence[tuple[str, str, str]], current: str, on_select: Callable[[str], None]) -> Gtk.Box:
    """Connected toggle buttons. options: (value, label, icon_name); label or icon may be ''."""
    bar = Gtk.Box(spacing=2, homogeneous=True, valign=Gtk.Align.CENTER)
    bar.add_css_class("tabbar")
    bar.add_css_class("seg")
    first: Gtk.ToggleButton | None = None
    for value, label, ic in options:
        b = Gtk.ToggleButton(tooltip_text=label or None)
        inner = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        if ic:
            inner.append(icon(ic))
        if label and not ic:
            inner.append(Gtk.Label(label=label))
        b.set_child(inner)
        if label:
            b.update_property([Gtk.AccessibleProperty.LABEL], [label])
        b.set_active(value == current)
        if first is None:
            first = b
        else:
            b.set_group(first)
        b.connect("toggled", lambda btn, v=value: btn.get_active() and on_select(v))
        bar.append(b)
    return bar


def dropdown(options: Sequence[tuple[str, str]], current: str, on_select: Callable[[str], None]) -> Gtk.DropDown:
    dd = Gtk.DropDown.new_from_strings([label for _, label in options])
    values = [v for v, _ in options]
    if current in values:
        dd.set_selected(values.index(current))
    dd.connect("notify::selected", lambda w, _p: on_select(values[w.get_selected()]))
    return dd


def spin(value: float, lo: float, hi: float, step: float, on_change: Callable[[float], None], digits: int = 0) -> Gtk.SpinButton:
    sb = Gtk.SpinButton.new_with_range(lo, hi, step)
    sb.set_valign(Gtk.Align.CENTER)  # not stretched by a taller neighbour
    sb.set_digits(digits)
    sb.set_value(value)
    sb.connect("value-changed", lambda w: on_change(w.get_value()))
    return calm(sb)


def icon_button(name: str, tooltip: str, on_click: Callable[[], None], *classes: str) -> Gtk.Button:
    b = Gtk.Button(tooltip_text=tooltip, valign=Gtk.Align.CENTER)
    b.set_child(icon(name))
    b.add_css_class("circle")
    b.add_css_class("flat")
    b.add_css_class("small")
    for c in classes:
        b.add_css_class(c)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    b.connect("clicked", lambda *_: on_click())
    return b


def slider(label: str, value: float, low: float, high: float, on_change: Callable[[float], None],
           step: float = 0.5) -> Gtk.Widget:
    """A slider with its number beside it (type it to copy a setting from one thing to another)."""
    adj = Gtk.Adjustment(value=value, lower=low, upper=high, step_increment=step, page_increment=step * 4)
    row = Gtk.Box(spacing=8)
    name = Gtk.Label(label=label, xalign=0, width_chars=13)
    bar = Gtk.Scale(adjustment=adj, hexpand=True, draw_value=False)
    bar.set_size_request(120, -1)
    number = Gtk.SpinButton(adjustment=adj, digits=1 if step < 1 else 0, width_chars=5)
    for w in (bar, number):
        w.update_property([Gtk.AccessibleProperty.LABEL], [label])
        calm(w)
    adj.connect("value-changed", lambda a: on_change(round(a.get_value(), 2)))
    for w in (name, bar, number):
        row.append(w)
    return row
