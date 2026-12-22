"""Page view of an exact copy: every box sits where it was on the picture and is edited in place.

Format tools: move boxes with the mouse, add or delete them, change their size, and fade the original photo
in behind the page to check the result against it. Alt+arrows nudge the focused box.
"""

from __future__ import annotations

from datetime import date, datetime

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from ...core.blocks import TableBlock, span_grid
from ...core.exact import ExactBlock, guess_format, table_view
from ...core.formulas import FormulaError, canonicalize, localize, rename_column_refs
from ...core.localization import parse_number
from ...core.modes import FILLED, ResolveContext
from ...core.pages import new_frame, set_page
from ..editor.widgets import calm
from ..signature import choose_picture, draw_signature, preview
from .formatting import Target, attributes, register_format_target
from ..icons import icon
from .insert import make_table
from .sheet import pointer_delta
from .views import register_page_view
from ...i18n import _

HANDLE = 18  # px, the square that drags the selected box
BASELINE = 0.86  # as in the print stylesheet: baseline of a line-height 1 box, as a share of the font size


class ExactState:
    """What survives a rebuild of the view (zoom, undo): the focused box and the two toggles."""

    def __init__(self) -> None:
        self.current: int | None = None
        self.move = False
        self.original = None  # the straightened source picture, loaded on first use


def _state(host, block) -> ExactState:
    states = host.__dict__.setdefault("exact_states", {})
    return states.setdefault(block.id, ExactState())


def _attrs(size_px: float, bold: bool) -> Pango.AttrList:
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_size_new_absolute(max(1, round(size_px * Pango.SCALE))))
    if bold:
        attrs.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
    return attrs


def _entry(text: str, size_px: float, width: int, height: int, *classes: str, bold: bool = False,
           xalign: float = 0.0) -> Gtk.Entry:
    e = Gtk.Entry(text=text, width_chars=1, max_width_chars=1, has_frame=False, xalign=xalign)
    e.set_property("enable-undo", False)  # Ctrl+Z is the document's undo
    for c in ("pg-entry", "pg-x", *classes):
        e.add_css_class(c)
    e.base_attrs = _attrs(size_px, bold)  # type: ignore[attr-defined]  (spell marks are added on top)
    e.set_attributes(e.base_attrs)
    e.set_size_request(max(8, width), max(6, height))
    return e


class ExactView(Gtk.Overlay):
    def __init__(self, block: ExactBlock, host) -> None:
        super().__init__(halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.block, self.host = block, host
        self.state = _state(host, block)
        self.widgets: dict[int, Gtk.Widget] = {}       # item index -> its (first) widget
        self.item_widgets: dict[int, list] = {}               # item index -> every widget it is drawn with
        # where each was put: Gtk.Fixed.get_child_position answers with the corner inside border and padding
        self.places: dict[Gtk.Widget, tuple[float, float]] = {}
        self.table_cells: dict[int, dict] = {}         # item index -> {(row, col): entry}
        self.total_cells: dict[int, dict] = {}         # item index -> {col: entry} of the totals row
        self.primary: Gtk.Widget = self
        self._quiet = False

        under = Gtk.Fixed()
        under.set_size_request(host.px(block.width_mm), host.px(block.height_mm))
        self.set_child(under)
        self._peek: Gtk.Widget | None = None
        self.fixed = Gtk.Fixed()
        self.add_overlay(self.fixed)
        for i, item in enumerate(block.items):
            getattr(self, "_" + item["kind"])(i, item)
        self.handle = self._make_handle()
        self._show_handle()
        pick = Gtk.GestureClick()  # ruled lines are too thin to hit: a click near one selects it
        pick.connect("pressed", self._pick_line)
        self.add_controller(pick)
        if self.state.move:
            self.add_css_class("pg-x-moving")
            self._drag_all()
        self.own_menu = True  # the page's block menu would put things on the next sheet
        blank = Gtk.GestureClick(button=3)
        blank.connect("pressed", self._blank_pressed)
        self.add_controller(blank)

    # ------------------------------------------------------------ the selected box's handle
    def _make_handle(self) -> Gtk.Widget:
        handle = Gtk.Box(focusable=True, visible=False, tooltip_text=_("Drag to move; arrows nudge, Delete removes"),
                         accessible_role=Gtk.AccessibleRole.BUTTON)
        handle.append(icon("open_with"))
        handle.add_css_class("pg-x-handle")
        handle.set_cursor_from_name("move")
        handle.update_property([Gtk.AccessibleProperty.LABEL], [_("Move the selected box")])
        self.fixed.put(handle, 0, 0)

        drag = Gtk.GestureDrag()
        start: list = []
        places: dict = {}

        def begin(gesture, _x, _y) -> None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            start.clear()
            places.clear()
            for w in [handle, *self.item_widgets.get(self.state.current, [])]:
                places[w] = self.places[w]

        def update(gesture, _dx, _dy) -> None:
            delta = pointer_delta(gesture, handle, self, start)
            if delta:
                for w, (x, y) in places.items():
                    self.fixed.move(w, x + delta[0], y + delta[1])

        def end(gesture, _dx, _dy) -> None:
            delta = pointer_delta(gesture, handle, self, start)
            if delta and max(abs(delta[0]), abs(delta[1])) >= 2:
                self.drop(*delta)

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        handle.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._handle_key)
        handle.add_controller(keys)
        return handle

    def drop(self, dx_px: float, dy_px: float) -> None:
        """The handle was dragged this far."""
        per_px = 100 / self.host.px(100)
        self.nudge(dx_px * per_px, dy_px * per_px)

    def _handle_key(self, _c, keyval: int, _code: int, _mods) -> bool:
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.delete_current()
            return True
        step = {Gdk.KEY_Left: (-0.5, 0), Gdk.KEY_Right: (0.5, 0), Gdk.KEY_Up: (0, -0.5), Gdk.KEY_Down: (0, 0.5)}.get(keyval)
        if step:
            self.nudge(*step)
        return bool(step)

    def _show_handle(self) -> None:
        """Beside the selected box (above it when there is no room at its left)."""
        i = self.state.current
        for n, widgets in self.item_widgets.items():
            for w in widgets:
                (w.add_css_class if n == i else w.remove_css_class)("pg-x-picked")
        if i is None or i >= len(self.block.items) or i not in self.widgets:
            self.handle.set_visible(False)
            return
        x, y = self.places[self.widgets[i]]
        side = HANDLE
        self.places[self.handle] = (x - side - 2, y) if x >= side + 2 else (x, max(0, y - side - 2))
        self.fixed.move(self.handle, *self.places[self.handle])
        self.handle.set_visible(True)

    def _line_near(self, x: float, y: float) -> int | None:
        """The ruled line within 1.5 mm of (x, y) in mm."""
        return next((i for i, it in enumerate(self.block.items) if it["kind"] == "line"
                     and it["x"] - 1.5 <= x <= it["x"] + it["w"] + 1.5 and it["y"] - 1.5 <= y <= it["y"] + it["h"] + 1.5), None)

    def _pick_line(self, _g, _n, x: float, y: float) -> None:
        under = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        if under is not None and (under is self.handle or under.is_ancestor(self.handle) or isinstance(under, Gtk.Text)):
            return
        per_px = 100 / self.host.px(100)
        line = self._line_near(x * per_px, y * per_px)
        if line is not None:
            self._focus(line)
            self.handle.grab_focus()

    # ------------------------------------------------------------ the empty paper
    def _item_at(self, x: float, y: float) -> bool:
        under = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while under is not None and under is not self:
            if under.get_parent() is self.fixed:
                return True
            under = under.get_parent()
        return False

    def _blank_pressed(self, gesture, _n, x: float, y: float) -> None:
        from .. import menu

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        menu.popup(self, x, y, self.blank_actions(x * 100 / self.host.px(100), y * 100 / self.host.px(100)))

    def blank_actions(self, x: float, y: float) -> list:
        """Right-click on empty paper at (x, y) in mm."""
        from .. import menu

        at = {"x": round(x, 2), "y": round(y, 2)}
        out: list = [(_("Paste"), self.host.paste_clipboard, {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()}),
                     None,
                     (_("Add text here"), "text_fields", lambda: self.add_item("text", at)),
                     (_("Add field here"), "edit", lambda: self.add_item("field", at)),
                     (_("Insert table here"), "table_chart", lambda: self.add_table(**at)),
                     (_("Picture…"), lambda: choose_picture(
                         self.host, lambda data, mime: self.host.add_picture(data, mime, photo=True), self.host.toast))]
        line = self._line_near(x, y)
        if line is not None:
            out += [None, (_("Delete line"), "delete", lambda: (setattr(self.state, "current", line), self.delete_current()))]

        def move() -> None:
            self.state.move = not self.state.move
            self.host.refresh_block(self.block)

        return out + [None, (_("Move with the mouse"), move, {"checked": self.state.move, "icon": "open_with"})]

    def add_table(self, x: float, y: float) -> None:
        """An ordinary table (rows and columns can be added) in a box on this sheet."""
        sheet = next(s.n for s in self.host.sheets if s.full is self.block)
        _top, right, _bottom, left = self.block.content_margins()
        end = self.block.width_mm - right
        w = max(60.0, min(170.0, end - x))
        x = max(left, min(x, end - w))
        frame = new_frame([[x, y], [x + w, y], [x + w, y + 30], [x, y + 30]], valign="top", align="left")
        pages = self.host.session.doc.layout.pages
        set_page(pages, str(sheet), frames=[*pages.get(str(sheet), {}).get("frames", []), frame])
        self.host.put_inside(pages[str(sheet)]["frames"][-1], make_table(3, 3))

    def _drag_all(self) -> None:
        """In Move mode, dragging empty paper moves the whole scan."""
        drag = Gtk.GestureDrag()
        places: dict = {}

        def begin(gesture, x, y) -> None:
            places.clear()
            if self._item_at(x, y):
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            places.update(self.places)

        def update(_g, dx, dy) -> None:
            for child, (x, y) in places.items():
                self.fixed.move(child, x + dx, y + dy)

        def end(_g, dx, dy) -> None:
            if places and (abs(dx) >= 2 or abs(dy) >= 2):
                self.move_all(dx * 100 / self.host.px(100), dy * 100 / self.host.px(100))

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        self.add_controller(drag)

    def move_all(self, dx_mm: float, dy_mm: float) -> None:
        self.block.shift(dx_mm, dy_mm)
        self._commit("move-all")

    # ------------------------------------------------------------ building
    def _font_px(self, pt: float) -> float:
        return self.host.metrics.font_px(pt)

    def _put(self, i: int, widget: Gtk.Widget, x: float, y: float) -> None:
        self._beside(i, widget, x, y)
        self.widgets.setdefault(i, widget)
        if self.state.move:
            drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
            drag.connect("drag-begin", lambda g, *_: (g.set_state(Gtk.EventSequenceState.CLAIMED), self._focus(i)))
            drag.connect("drag-update", lambda _g, dx, dy: self._preview_move(i, dx, dy))
            drag.connect("drag-end", lambda _g, dx, dy: self._drag_end(i, dx, dy))
            widget.add_controller(drag)
            widget.set_cursor_from_name("move")

    def _beside(self, i: int, widget: Gtk.Widget, x: float, y: float) -> None:
        """Place a widget that belongs to item `i`."""
        self.fixed.put(widget, x, y)
        self.places[widget] = (x, y)
        self.item_widgets.setdefault(i, []).append(widget)

    def _line_top(self, item: dict, size_px: float) -> float:
        """Entry top that puts the baseline where the printed page has it."""
        return self.host.px(item["y"]) + (BASELINE - 1.07) * size_px

    def _text(self, i: int, item: dict, key: str = "text") -> None:
        size = self._font_px(item["size"])
        width = self.host.px(item["w"]) if key == "value" else round(self.host.px(item["w"]) * 1.12 + size)
        e = _entry(item[key], size, width, round(size * 1.4), "pg-x-field" if key == "value" else "pg-x-text")
        e.base_attrs = attributes(self.host.metrics, item["size"], font=item.get("font", ""), bold=item.get("bold", False),
                                  italic=item.get("italic", False), underline=item.get("underline", False),
                                  color=item.get("color", ""))
        e.set_attributes(e.base_attrs)
        e.set_tooltip_text(_("Fill-in spot: left empty on blank copies") if key == "value" else None)
        e.connect("changed", lambda w: self._typed(i, key, w.get_text()))
        self._watch(e, i)
        top = self._line_top(item, size)
        self._put(i, e, self.host.px(item["x"]), top)
        if key == "value" and item["format"] in ("date", "time"):
            side = max(14, round(size * 1.3))
            self._beside(i, self._picker(i, item["format"], e, side), self.host.px(item["x"]) + width + 1, top)

    def _field(self, i: int, item: dict) -> None:
        self._text(i, item, "value")

    def _line(self, i: int, item: dict) -> None:
        box = Gtk.Box()
        box.add_css_class("pg-x-line")
        box.set_size_request(max(1, self.host.px(item["w"])), max(1, self.host.px(item["h"])))
        self._put(i, box, self.host.px(item["x"]), self.host.px(item["y"]))

    def _image(self, i: int, item: dict) -> None:
        if item.get("drawing"):
            pic = preview(item["drawing"], self.host.px(item["w"]), self.host.px(item["h"]))
        else:
            try:
                texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(GLib.base64_decode(item["png"])))
            except GLib.Error:
                return
            pic = Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.FILL, can_shrink=True,
                              alternative_text=_("Picture from the original (signature, stamp or logo)"))
        pic.set_size_request(self.host.px(item["w"]), self.host.px(item["h"]))
        pic.own_menu = True
        right = Gtk.GestureClick(button=3, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        right.connect("pressed", lambda g, _n, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.menu(pic, i, None, x, y)))
        pic.add_controller(right)
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self._focus(i))
        pic.add_controller(click)
        self._put(i, pic, self.host.px(item["x"]), self.host.px(item["y"]))

    # ------------------------------------------------------------ tables
    def _geometry(self, item: dict) -> tuple[list[float], list[float]]:
        """Column edges and row edges, in pixels from the page corner."""
        table = item["table"]
        widths = [float(c.get("width") or 1) for c in table["columns"]]
        scale = item["w"] / (sum(widths) or 1)
        xs = [item["x"]]
        for w in widths:
            xs.append(xs[-1] + w * scale)
        nrows = 1 + len(table["rows"]) + (1 if table["totals"] else 0)
        heights = (item["rows_mm"] + [item["h"] / nrows] * nrows)[:nrows]
        ys = [item["y"]]
        for h in heights:
            ys.append(ys[-1] + h)
        return [self.host.px(v) for v in xs], [self.host.px(v) for v in ys]

    def _view_data(self, item: dict) -> dict:
        return table_view(item, ResolveContext(FILLED, self.host.ctx.locale))

    def _table(self, i: int, item: dict) -> None:
        table = TableBlock.from_dict(item["table"])
        xs, ys = self._geometry(item)
        data = self._view_data(item)
        anchors, covered = span_grid(data["spans"])
        size = self._font_px(item["size"])
        cells = self.table_cells.setdefault(i, {})
        rows = [data["headers"]] + data["cells"]
        if data["has_totals"]:
            rows.append([data["totals"].get(c, self.host.ctx.locale.total_label if c == 0 else "") for c in range(len(table.columns))])
        for k, row in enumerate(rows):
            r = k - 1
            total = data["has_totals"] and k == len(rows) - 1
            for c, value in enumerate(row):
                if (r, c) in covered or c + 1 >= len(xs) or k + 1 >= len(ys):
                    continue
                span = anchors.get((r, c))
                right, bottom = c + (span["cols"] if span else 1), k + (span["rows"] if span else 1)
                aligns = item["head_align"] if r < 0 else item["body_align"]
                align = {"center": 0.5, "right": 1.0}.get(aligns[c] if c < len(aligns) else "left", 0.0)
                e = _entry(value, size, xs[min(right, len(xs) - 1)] - xs[c] + 1, ys[min(bottom, len(ys) - 1)] - ys[k] + 1,
                           "pg-x-cell", xalign=align)
                label = table.columns[c].name if r < 0 else _("{name}, row {value}").format(name=table.columns[c].name, value=r + 1)
                e.update_property([Gtk.AccessibleProperty.LABEL], [_("Total") if total else label])
                if total:
                    e.set_editable(False)
                    self.total_cells.setdefault(i, {})[c] = e
                else:
                    cells[(r, c)] = e
                    self._wire_cell(e, i, r, c)
                self._watch(e, i, None if total or r < 0 else (r, c))
                self._put(i, e, xs[c], ys[k])
                if not total and r >= 0 and table.columns[c].kind == "date":
                    side = max(14, round(size * 1.3))
                    cw = xs[min(right, len(xs) - 1)] - xs[c]
                    self._beside(i, self._picker(i, "date", e, side, cell=True), xs[c] + cw - side - 1, ys[k] + 1)

    def _wire_cell(self, e: Gtk.Entry, i: int, r: int, c: int) -> None:
        def raw() -> str:
            table = self.block.items[i]["table"]
            if r < 0:
                return table["columns"][c]["name"]
            value = table["rows"][r][c] or ""
            return localize(value, self.host.ctx.locale) if value.startswith("=") else value

        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self._show_cell(e, raw()))  # a formula shows itself while edited
        focus.connect("leave", lambda *_: self._leave_cell(i, r, c, e))
        e.add_controller(focus)
        if r >= 0:
            e.connect("changed", lambda w: self._cell_typed(i, r, c, w.get_text()))
        e.connect("activate", lambda w: self._leave_cell(i, r, c, w))
        e.commits = True

    def _show_cell(self, e: Gtk.Entry, text: str) -> None:
        self._quiet = True
        if e.get_text() != text:
            e.set_text(text)
        self._quiet = False

    def _cell_typed(self, i: int, r: int, c: int, text: str) -> None:
        if self._quiet:
            return
        item = self.block.items[i]
        loc = self.host.ctx.locale
        kind = item["table"]["columns"][c].get("kind", "text")
        value = text
        if text.startswith("="):
            try:
                value = canonicalize(text, loc)
            except FormulaError:
                pass  # incomplete: kept as typed
        elif kind == "number" and text:
            number = parse_number(text, loc)
            value = format(number, "f") if number is not None else text
        elif kind == "date":
            for parse in (lambda t: datetime.strptime(t, loc.date_format).date(), date.fromisoformat):
                try:
                    value = parse(text.strip()).isoformat()
                    break
                except ValueError:
                    pass
        item["table"]["rows"][r][c] = value or None
        item["printed"] = [p for p in item["printed"] if p != [r, c]]  # what you type is filled in, not printed
        self.host.ctx.changed(self.block, f"cell:{i}:{r}:{c}")
        self._refresh_table(i, skip=(r, c))

    def _leave_cell(self, i: int, r: int, c: int, e: Gtk.Entry) -> None:
        item = self.block.items[i]
        if r < 0:  # renaming a column keeps the formulas that mention it working
            table = item["table"]
            old, new = table["columns"][c]["name"], e.get_text().replace("[", "").replace("]", "").strip()
            if new and new != old:
                table["columns"][c]["name"] = new
                table["rows"] = [[rename_column_refs(v, old, new) if v else v for v in row] for row in table["rows"]]
                table["totals"] = {k: rename_column_refs(v, old, new) for k, v in table["totals"].items()}
                self.host.ctx.changed(self.block, f"rename:{i}:{c}")
        self._refresh_table(i)

    def _refresh_table(self, i: int, skip: tuple[int, int] | None = None) -> None:
        item = self.block.items[i]
        data = self._view_data(item)
        for (r, c), e in self.table_cells.get(i, {}).items():
            if (r, c) != skip and not _has_focus(e):
                self._show_cell(e, data["headers"][c] if r < 0 else data["cells"][r][c])
        for c, e in self.total_cells.get(i, {}).items():
            if c in data["totals"]:
                self._show_cell(e, data["totals"][c])

    # ------------------------------------------------------------ pickers and the right-click menu
    def _picker(self, i: int, kind: str, e: Gtk.Entry, side: int, cell: bool = False) -> Gtk.Widget:
        """A small calendar or clock button next to a date or time."""
        button = Gtk.MenuButton(tooltip_text=_("Pick a date") if kind == "date" else _("Pick a time"))
        button.add_css_class("pg-x-pick")
        image = Gtk.Image.new_from_icon_name("x-office-calendar-symbolic" if kind == "date" else "preferences-system-time-symbolic")
        image.set_pixel_size(max(10, side - 6))
        button.set_child(image)
        button.set_size_request(side, side)
        pop = Gtk.Popover()
        loc = self.host.ctx.locale

        def put(text: str) -> None:
            e.set_text(text)
            pop.popdown()

        if kind == "date":
            calendar = Gtk.Calendar()
            calendar.connect("day-selected", lambda c: put(date(c.get_date().get_year(), c.get_date().get_month(),
                                                                 c.get_date().get_day_of_month()).strftime(loc.date_format)))
            pop.set_child(calendar)
        else:
            box = Gtk.Box(spacing=6, margin_top=10, margin_bottom=10, margin_start=10, margin_end=10)
            now = datetime.now()
            spins = []
            for top, value, name in ((23, now.hour, _("Hour")), (59, now.minute, _("Minute"))):
                sb = Gtk.SpinButton.new_with_range(0, top, 1)
                sb.set_orientation(Gtk.Orientation.VERTICAL)
                calm(sb).set_value(value)
                sb.set_wrap(True)
                sb.update_property([Gtk.AccessibleProperty.LABEL], [name])
                spins.append(sb)
                box.append(sb)
            ok = Gtk.Button(label=_("Set"), valign=Gtk.Align.CENTER)
            ok.add_css_class("filled")
            ok.add_css_class("small")
            ok.connect("clicked", lambda *_: put(f"{spins[0].get_value_as_int():02d}:{spins[1].get_value_as_int():02d}"))
            box.append(ok)
            pop.set_child(box)
        button.set_popover(pop)
        return button

    def menu_actions(self, i: int, cell: tuple[int, int] | None) -> list:
        """What right-clicking a box or table cell offers (see ui/menu.py)."""
        item = self.block.items[i]
        actions: list = []
        if item["kind"] == "image":
            actions += [(_("Replace signature…"), lambda: self.sign(i)), None]
        if cell is not None:
            printed = list(cell) in item["printed"]
            actions.append((_("Print on blank copies"), lambda: self.set_printed(i, cell, not printed), {"checked": printed}))
            return actions
        if item["kind"] == "text":
            actions.append((_("Convert to fill-in field"), lambda: self.make_blank(i)))
        elif item["kind"] == "field":
            actions.append((_("Convert to printed text"), lambda: self.make_printed(i)))
            actions += [(label, lambda fmt=fmt: self.set_format(i, fmt), {"current": item["format"] == fmt})
                        for fmt, label in (("text", _("Text field")), ("date", _("Date field")), ("time", _("Time field")))]
        if item["kind"] in ("text", "field"):
            actions += [None,
                        (_("Add text below"), lambda: (setattr(self.state, "current", i), self.add_item("text"))),
                        (_("Add field below"), lambda: (setattr(self.state, "current", i), self.add_item("field")))]
        actions += [None, (_("Delete"), lambda: (setattr(self.state, "current", i), self.delete_current()))]
        return actions

    def sign(self, i: int | None = None):
        """Draw a signature: in place of picture `i`, or as a new one by the focused box."""
        existing = self.block.items[i] if i is not None else None
        near = self.state.current if self.state.current is not None and self.state.current < len(self.block.items) else None

        def done(drawing) -> None:
            if i is not None:
                if drawing is None:
                    del self.block.items[i]
                    self.state.current = None
                else:
                    self.block.items[i].update(drawing=drawing, png="", filled_only=True)
            elif drawing is not None:
                at = self.block.items[near] if near is not None else {"x": 120.0, "y": 100.0}
                self.block.items.append({"kind": "image", "x": at["x"], "y": max(0.0, at["y"] - 9), "w": 40.0, "h": 15.0,
                                         "png": "", "drawing": drawing, "filled_only": True})
                self.state.current = len(self.block.items) - 1
            else:
                return
            self._commit("sign")

        return draw_signature(self, existing.get("drawing") if existing else None, done)

    def menu(self, widget: Gtk.Widget, i: int, cell, x: float, y: float) -> Gtk.Popover:
        from .. import menu

        return menu.popup(widget, x, y, self.menu_actions(i, cell))

    def make_blank(self, i: int) -> None:
        """What was read as printed text is really something to fill in (it gets a line to write on)."""
        item = self.block.items[i]
        text = item.pop("text")
        item.pop("bold", None)
        item.update(kind="field", value=text, format=guess_format(text))
        self.state.current = i
        under = item["y"] + item["size"] * 25.4 / 72 * 1.05
        self.block.items.append({"kind": "line", "x": item["x"], "y": round(under, 2), "w": item["w"], "h": 0.2})
        self._commit("blank")

    def make_printed(self, i: int) -> None:
        item = self.block.items[i]
        text = item.pop("value")
        item.pop("format", None)
        item.update(kind="text", text=text or _("Text"), bold=False)
        self.state.current = i
        self._commit("printed")

    def set_format(self, i: int, fmt: str) -> None:
        self.block.items[i]["format"] = fmt
        self.state.current = i
        self._commit("format")

    def set_printed(self, i: int, cell: tuple[int, int], printed: bool) -> None:
        item = self.block.items[i]
        item["printed"] = [p for p in item["printed"] if p != list(cell)] + ([list(cell)] if printed else [])
        self._commit("cell-printed")

    # ------------------------------------------------------------ the original, held up against the page
    def load_original(self) -> bool:
        """Read and straighten the source picture (once)."""
        if self.state.original is not None:
            return True
        try:
            from ...importer.image import load_bitmap

            lib = self.host.app.library
            scan = lib.load_scan(self.host.session.doc.meta["imported_from_scan"])
            _name, mime, data = lib.get_asset(scan.asset_id)
            self.state.original = Gdk.Texture.new_from_bytes(GLib.Bytes.new(load_bitmap(data, mime).png))
        except Exception:  # noqa: BLE001 - the picture is an aid; its absence must not break the page
            self.host.toast(_("The original picture is no longer available."))
            return False
        return True

    def peek(self, show: bool) -> None:
        """While held: the original at full strength, exactly over the page."""
        if self._peek is not None:
            self.remove_overlay(self._peek)
            self._peek = None
        if not show or not self.load_original():
            return
        w_mm, h_mm = self.block.picture_mm or [self.block.width_mm, self.block.height_mm]
        back = Gtk.Box(can_target=False, halign=Gtk.Align.FILL, valign=Gtk.Align.FILL)
        back.add_css_class("pg-x-peek")
        pic = Gtk.Picture(paintable=self.state.original, content_fit=Gtk.ContentFit.FILL, can_shrink=True,
                          halign=Gtk.Align.START, valign=Gtk.Align.START)
        pic.set_size_request(self.host.px(w_mm), self.host.px(h_mm))
        back.append(pic)
        self._peek = back
        self.add_overlay(back)

    # ------------------------------------------------------------ editing
    def _typed(self, i: int, key: str, text: str) -> None:
        if not self._quiet:
            self.block.items[i][key] = text
            self.host.ctx.changed(self.block, f"item:{i}")

    def _focus(self, i: int) -> None:
        self.state.current = i
        self._show_handle()
        self.host.select(self.block)
        self.host.format_moved()

    def _watch(self, e: Gtk.Entry, i: int, cell: tuple[int, int] | None = None) -> None:
        e.own_menu = True
        right = Gtk.GestureClick(button=3, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        right.connect("pressed", lambda g, _n, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.menu(e, i, cell, x, y)))
        e.add_controller(right)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self._focus(i))
        e.add_controller(focus)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key, i)
        e.add_controller(keys)

    def _on_key(self, _c, keyval: int, _code: int, mods, i: int) -> bool:
        if not mods & Gdk.ModifierType.ALT_MASK:
            return False
        step = {Gdk.KEY_Left: (-0.5, 0), Gdk.KEY_Right: (0.5, 0), Gdk.KEY_Up: (0, -0.5), Gdk.KEY_Down: (0, 0.5)}.get(keyval)
        if step:
            self.state.current = i
            self.nudge(*step)
            return True
        return False

    def _preview_move(self, i: int, dx: float, dy: float) -> None:
        if self.block.items[i]["kind"] != "table":
            w = self.widgets[i]
            item = self.block.items[i]
            top = self._line_top(item, self._font_px(item["size"])) if item["kind"] in ("text", "field") else self.host.px(item["y"])
            self.fixed.move(w, self.host.px(item["x"]) + dx, top + dy)

    def _drag_end(self, i: int, dx: float, dy: float) -> None:
        if abs(dx) < 2 and abs(dy) < 2:
            return
        per_px = 1 / max(0.01, self.host.px(100) / 100)
        self.state.current = i
        self.nudge(dx * per_px, dy * per_px)

    def nudge(self, dx_mm: float, dy_mm: float) -> None:
        i = self.state.current
        if i is None or i >= len(self.block.items):
            return
        item = self.block.items[i]
        self.block.box = list(self.block.content_margins())  # the lines stay; it may go outside them
        item["x"] = round(min(max(0.0, item["x"] + dx_mm), self.block.width_mm - 2), 2)
        item["y"] = round(min(max(0.0, item["y"] + dy_mm), self.block.height_mm - 2), 2)
        self._commit(f"move:{i}")

    def add_item(self, kind: str, at: dict | None = None) -> None:
        cur = self.block.items[self.state.current] if self.state.current is not None and self.state.current < len(self.block.items) else None
        x, y = (at["x"], at["y"]) if at else (cur["x"], cur["y"] + 6) if cur else (20.0, 20.0)
        self.block.box = list(self.block.content_margins())
        item = {"kind": kind, "x": x, "y": y, "w": 45.0, "size": cur.get("size", 10.0) if cur else 10.0}
        item.update({"text": _("Text"), "bold": False} if kind == "text" else {"value": _("Value"), "format": "text"})
        self.block.items.append(item)
        self.state.current = len(self.block.items) - 1
        self._commit("add", focus=True)

    def delete_current(self) -> None:
        i = self.state.current
        if i is not None and i < len(self.block.items):
            del self.block.items[i]
            self.state.current = None
            self._commit("delete")

    def restyle(self, grow: float = 0.0, toggle_bold: bool = False) -> None:
        i = self.state.current
        if i is None or i >= len(self.block.items) or "size" not in self.block.items[i]:
            return
        item = self.block.items[i]
        item["size"] = round(min(96.0, max(3.0, item["size"] + grow)), 1)
        if toggle_bold and item["kind"] == "text":
            item["bold"] = not item["bold"]
        self._commit("style")

    def _commit(self, key: str, focus: bool = False) -> None:
        """After a change of structure or position: record it and rebuild the boxes."""
        self.host.ctx.changed(self.block, key)
        i, host, block = self.state.current, self.host, self.block
        host.refresh_block(block)
        if i is not None:
            def refocus() -> bool:
                slot = host.slots.get(block.id)
                if slot is not None and i in slot.view.widgets:
                    w = slot.view.widgets[i]
                    if isinstance(w, Gtk.Entry):
                        w.grab_focus()
                        if focus:
                            w.select_region(0, -1)
                return False

            GLib.idle_add(refocus)


def _has_focus(e: Gtk.Entry) -> bool:
    return bool(e.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN)


def _view(block: ExactBlock, host) -> Gtk.Widget:
    return ExactView(block, host)


def _hold_button(block: ExactBlock, host) -> Gtk.Widget:
    """Press and hold (mouse, or Space/Enter) to see the original; let go to come back."""
    from ..ribbon import big_button

    button = big_button(_("Original"), "image", None, _("Press and hold to see the original picture"))
    shown = [False]

    def show(on: bool) -> None:
        if on != shown[0]:
            shown[0] = on
            host.slots[block.id].view.peek(on)

    press = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    press.connect("pressed", lambda *_: show(True))
    press.connect("released", lambda *_: show(False))
    press.connect("unpaired-release", lambda *_: show(False))
    press.connect("cancel", lambda *_: show(False))
    button.add_controller(press)
    keys = Gtk.EventControllerKey()
    hold = (Gdk.KEY_space, Gdk.KEY_Return)
    keys.connect("key-pressed", lambda _c, k, *_: bool(k in hold and (show(True) or True)))
    keys.connect("key-released", lambda _c, k, *_: k in hold and show(False))
    button.add_controller(keys)
    button.hold = show  # type: ignore[attr-defined]  (tests)
    return button


def _tools(block: ExactBlock, host) -> list[Gtk.Widget]:
    from ..ribbon import big_button, small_button

    def view() -> ExactView:
        return host.slots[block.id].view

    def toggle(label: str, icon_name: str, attr: str, tip: str) -> Gtk.Widget:
        b = big_button(label, icon_name, None, tip, toggle=True)
        b.set_active(getattr(_state(host, block), attr))
        b.connect("toggled", lambda w: (setattr(_state(host, block), attr, w.get_active()), host.refresh_block(block)))
        return b

    tools = [
        toggle(_("Move"), "open_with", "move", _("Move boxes with the mouse (Alt+arrows nudge the focused one)")),
        small_button(_("Add text"), "text_fields", lambda: view().add_item("text"), _("Add a text box below the focused one")),
        small_button(_("Add blank"), "edit", lambda: view().add_item("field"), _("Add a fill-in spot (empty on blank copies)")),
        small_button(_("Remove"), "delete", lambda: view().delete_current(), _("Delete the focused box")),
        small_button(_("Smaller"), "text_decrease", lambda: view().restyle(-0.5), _("Smaller text (half a point)")),
        small_button(_("Bigger"), "text_increase", lambda: view().restyle(0.5), _("Bigger text (half a point)")),
    ]
    if host.session.doc.meta.get("imported_from_scan"):
        tools.append(_hold_button(block, host))
    return tools


class _BoxTarget(Target):
    """Formatting for the focused box of an exact copy."""

    supports = frozenset({"font", "size_pt", "bold", "italic", "underline", "color"})

    def __init__(self, block: ExactBlock, host, index: int) -> None:
        self.block, self.host, self.index = block, host, index

    def value(self, key: str):
        item = self.block.items[self.index]
        if key == "size_pt":
            return item["size"]
        return item.get(key, "" if key in ("font", "color") else False)

    def apply(self, key: str, value) -> None:
        item = self.block.items[self.index]
        if key == "size_pt":
            if value:
                item["size"] = float(value)
        elif value:
            item[key] = value
        elif key == "bold" and item["kind"] == "text":
            item[key] = False
        else:
            item.pop(key, None)
        view = self.host.slots[self.block.id].view
        view.state.current = self.index
        view._commit(f"format:{key}")


def _target(block: ExactBlock, host) -> Target | None:
    i = _state(host, block).current
    if i is None or i >= len(block.items) or block.items[i]["kind"] not in ("text", "field"):
        return None
    return _BoxTarget(block, host, i)


register_format_target("exact", _target)
register_page_view("exact", _view, _tools)
