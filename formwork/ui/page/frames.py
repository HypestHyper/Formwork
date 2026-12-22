"""A text shape on a sheet: click to write in it, drag to move, drag the corner to resize, right-click for
style and for moving single corners (keyboard: PageUp/Down picks one, arrows move it, Insert/Delete). What you see is laid out by the same code that prints it (render/frames.py)."""

from __future__ import annotations

from typing import Callable

import base64
import math

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, PangoCairo, Graphene  # noqa: E402

from ...core.pages import find_frame, box_of, contents, fitted, set_frame_text
from ...core.richtext import toggle_words
from ...core.blocks import ShapeBlock
from ...core.elements import sniff_picture
from ...render.frames import PX
from ...render.overlay import image_box
from .. import clipboard, menu
from ..editor.widgets import slider
from .. import pagepaint
from ..icons import icon
from .sheet import menu_key, pointer_delta, popover_menu
from .sheetdrag import SheetDrag
from ...i18n import _

HANDLE = 12
RIM = 12  # around a table's box: where to take hold of it, outside the table that covers the inside
NEAR_MM = 4.0  # a press this close to a corner takes hold of it


class FrameItem(Gtk.Overlay):
    def __init__(self, canvas, sheet: int, laid, px: float, overlay: Gtk.Overlay) -> None:
        super().__init__(halign=Gtk.Align.START, valign=Gtk.Align.START, focusable=True)
        self.canvas, self.sheet, self.laid, self.px, self.page = canvas, sheet, laid, px, overlay
        self.frame = laid.frame
        self.editor: Gtk.Popover | None = None
        self.add_css_class("pg-picture")
        self.set_cursor_from_name("move")
        inside = _("Drag the edge to move") if self.frame["block"] else _("Shape: click to write, drag to move")
        self.set_tooltip_text(_("{inside}, drag the corner to resize, right-click for more").format(inside=inside))
        self.area = Gtk.DrawingArea()
        self.area.set_draw_func(self._draw)
        self.set_child(self.area)
        handle = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.END)
        handle.add_css_class("pg-handle")
        handle.set_size_request(HANDLE, HANDLE)
        handle.set_cursor_from_name("se-resize")
        self.add_overlay(handle)
        self.place()
        self._drag(self, self._moved)
        self._drag(handle, self._resized)
        right = Gtk.GestureClick(button=3)
        right.connect("pressed", lambda g, _n, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.menu(x, y)))
        self.add_controller(right)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self._describe()

    def _describe(self) -> None:
        said = self.frame["text"].strip() or "empty"
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Text shape: {value}").format(value=said[:200])])

    @property
    def rim(self) -> int:
        """Room around the shape's box: a grip for a table, and half the outline (it is drawn on the edge)."""
        stroke = math.ceil(self.frame["line"] * self.px / 2) + 1 if self.frame["outline"] else 0
        return max(RIM if self.frame["block"] else 0, stroke)

    def place(self) -> None:
        x, y, w, h = box_of(self.frame["points"])
        rim = self.rim
        self.set_margin_start(max(0, round(x * self.px) - rim))
        self.set_margin_top(max(0, round(y * self.px) - rim))
        self.area.set_content_width(max(16, round(w * self.px) + 2 * rim))
        self.area.set_content_height(max(16, round(h * self.px) + 2 * rim))
        self.area.queue_draw()

    def _draw(self, _a, cr, width: int, height: int) -> None:
        x, y, _w, _h = box_of(self.frame["points"])
        cr.save()
        cr.scale(self.px, self.px)
        cr.translate(self.rim / self.px, self.rim / self.px)  # points are from the box, which the rim surrounds
        cr.translate(-x, -y)
        points = self.frame["points"]
        cr.move_to(*points[0])
        for point in points[1:]:
            cr.line_to(*point)
        cr.close_path()
        if self.frame["image"]:
            cr.save()
            cr.clip_preserve()
            path = cr.copy_path()
            cr.new_path()
            data = base64.b64decode(self.frame["image"]["data"])
            ix, iy, iw, ih = image_box(self.frame)
            pb = pagepaint.pixbuf(data, round(iw * self.px * 2))
            if pb is not None:  # covers the box, like the print's "slice"
                k = max(iw / pb.get_width(), ih / pb.get_height())
                cr.rectangle(ix, iy, iw, ih)
                cr.clip()
                cr.translate(ix + (iw - pb.get_width() * k) / 2, iy + (ih - pb.get_height() * k) / 2)
                cr.scale(k, k)
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                cr.paint()
            cr.restore()
            cr.new_path()
            cr.append_path(path)
        if self.frame["outline"]:
            cr.set_source_rgb(0, 0, 0)
            cr.set_line_width(self.frame["line"])
        else:  # only a guide: never printed
            cr.set_source_rgba(*pagepaint.GUIDE, 0.8)
            cr.set_line_width(1.2 / self.px)
            cr.set_dash([5 / self.px, 3 / self.px])
        cr.stroke()
        cr.set_dash([])
        if self.cornering:
            for i, (cx, cy) in enumerate(points):
                cr.set_source_rgb(*((0.75, 0.1, 0.1) if i == self.canvas.corner else pagepaint.GUIDE))
                cr.arc(cx, cy, 4 / self.px, 0, 6.2832)
                cr.fill()
            cr.set_source_rgb(0, 0, 0)
        cr.scale(1 / PX, 1 / PX)  # the lines were laid out in CSS pixels
        cr.translate(0, 0)
        color = self.frame["color"] or "#000000"
        cr.set_source_rgb(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        for line in self.laid.lines:
            cr.move_to(line.x, line.y)
            PangoCairo.show_layout(cr, line.layout)
        cr.restore()
        if not self.frame["text"].strip() and not self.laid.lines and not self.frame["image"] \
                and not self.frame["block"]:
            cr.set_source_rgba(*pagepaint.GUIDE, 0.9)
            cr.select_font_face("Sans")
            cr.set_font_size(12)
            hint = _("Click to write")
            ext = cr.text_extents(hint)
            cr.move_to((width - ext.width) / 2, (height + ext.height) / 2)
            cr.show_text(hint)
        if self.laid.overflow:  # a red mark: some words don't fit
            cr.set_source_rgb(0.75, 0.1, 0.1)
            cr.arc(width / 2, height - 7, 6, 0, 6.2832)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.rectangle(width / 2 - 3.5, height - 8, 7, 2)
            cr.rectangle(width / 2 - 1, height - 10.5, 2, 7)
            cr.fill()

    # ------------------------------------------------------------ corners
    @property
    def cornering(self) -> bool:
        return self.canvas.corner_frame == self.frame["id"]

    def _corner_near(self, x: float, y: float) -> int | None:
        """The corner under a point given in widget pixels."""
        left, top, _w, _h = box_of(self.frame["points"])
        far = [(math.hypot(px - left - x / self.px, py - top - y / self.px), i)
               for i, (px, py) in enumerate(self.frame["points"])]
        distance, i = min(far)
        return i if distance <= NEAR_MM else None

    def move_corner(self, before: list, i: int, dx: float, dy: float) -> None:
        paper_w, paper_h = self.canvas.paper_mm()
        points = [list(p) for p in before]
        points[i] = [round(max(0.0, min(points[i][0] + dx, paper_w)), 2), round(max(0.0, min(points[i][1] + dy, paper_h)), 2)]
        self.frame["points"] = points

    def set_cornering(self, on: bool) -> None:
        self.canvas.corner_frame, self.canvas.corner = (self.frame["id"] if on else None), 0
        self.grab_focus()
        self.area.queue_draw()

    def add_corner(self) -> None:
        """Split the side after the chosen corner."""
        points, i = self.frame["points"], self.canvas.corner % len(self.frame["points"])
        a, b = points[i], points[(i + 1) % len(points)]
        self.frame["points"] = [*points[:i + 1], [round((a[0] + b[0]) / 2, 2), round((a[1] + b[1]) / 2, 2)], *points[i + 1:]]
        self.canvas.corner = i + 1
        self.canvas.frame_changed(self.frame, "corners", relayout=True)

    def remove_corner(self) -> None:
        points = self.frame["points"]
        if len(points) <= 3:
            return
        i = self.canvas.corner % len(points)
        self.frame["points"] = points[:i] + points[i + 1:]
        self.canvas.corner = i % len(self.frame["points"])
        self.canvas.frame_changed(self.frame, "corners", relayout=True)

    # ------------------------------------------------------------ moving
    def _drag(self, widget: Gtk.Widget, apply) -> None:
        drag = Gtk.GestureDrag(button=1)
        start: list = []
        before: dict = {}
        moved: list = []

        held: list = []
        across: dict = {}  # moving it (not sizing): to another sheet too, unless it is on all of them

        def begin(gesture, x, y) -> None:
            held.clear()
            across.clear()
            found = find_frame(self.canvas.session.doc.layout.pages, self.frame["id"])
            if widget is self and found and found[0] != "all":
                left, top, w, h = box_of(self.frame["points"])
                ok, press = self.compute_point(self.page, Graphene.Point().init(x, y))
                if ok:
                    across.update(grab=(press.x - left * self.px, press.y - top * self.px),
                                  size=(w * self.px, h * self.px))
            if widget is self and self.cornering:
                i = self._corner_near(x, y)
                if i is not None:
                    held.append(i)
                    self.canvas.corner = i
                    self.area.queue_draw()
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.grab_focus()
            start.clear()
            moved.clear()
            before["points"] = [list(p) for p in self.frame["points"]]
            before["sizing"] = widget is not self
            before["inside"] = [] if widget is not self else [
                (w, w.get_margin_start(), w.get_margin_top(), w.get_margin_end())
                for w in (self.canvas.floating[i][0] for i in contents(self.frame) if i in self.canvas.floating)]

        def update(gesture, _dx, _dy) -> None:
            delta = pointer_delta(gesture, widget, self.page, start)
            if delta and (moved or abs(delta[0]) > 3 or abs(delta[1]) > 3):
                moved[:] = [1]
                away = False
                if across and not held:
                    if "drag" not in across:
                        across["drag"] = SheetDrag(self.canvas, across["grab"], across["size"])
                    across["drag"].move(gesture, widget)
                    away = across["drag"].sheet is not None and across["drag"].sheet.n != self.sheet
                    across["drag"].ghost.set_visible(away)
                if held:
                    self.move_corner(before["points"], held[0], delta[0] / self.px, delta[1] / self.px)
                elif away:  # the outline shows where it will go
                    self.frame["points"] = [list(p) for p in before["points"]]
                else:
                    apply(before["points"], delta[0] / self.px, delta[1] / self.px)
                self.place()
                self.carry(before["points"], before["inside"])

        def end(_g, _dx, _dy) -> None:
            other = across.pop("drag", None)
            if other is not None:
                other.finish()
                if other.sheet is not None and other.sheet.n != self.sheet:
                    self.canvas.move_to_sheet(self.frame, other.sheet.n, other.x / self.px, other.y / self.px)
                    return
            if moved:
                if self.frame["block"] and before["sizing"]:
                    self.canvas.resize_held(self.frame, box_of(self.frame["points"])[3] - box_of(before["points"])[3])
                self.canvas.frame_changed(self.frame, "move", relayout=True)
            elif widget is self and not self.cornering and not self.frame["block"]:
                self.edit()

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        widget.add_controller(drag)

    def carry(self, before: list, inside: list) -> None:
        """While the box is dragged, what it holds goes with it: that is what has to be lined up."""
        was, now = box_of(before), box_of(self.frame["points"])
        dx, dy = (round((now[k] - was[k]) * self.px) for k in (0, 1))
        for w, start, top, end in inside:
            w.set_margin_start(max(0, start + dx))
            w.set_margin_top(max(0, top + dy))
            w.set_margin_end(max(0, end - dx))

    def _moved(self, before: list, dx: float, dy: float) -> None:
        x, y, w, h = box_of(before)
        paper_w, paper_h = self.canvas.paper_mm()
        dx = max(-x, min(dx, paper_w - w - x))
        dy = max(-y, min(dy, paper_h - h - y))
        self.frame["points"] = [[round(px + dx, 2), round(py + dy, 2)] for px, py in before]

    def _resized(self, before: list, dx: float, dy: float) -> None:
        x, y, w, h = box_of(before)
        paper_w, paper_h = self.canvas.paper_mm()
        new_w, new_h = max(15.0, min(w + dx, paper_w - x)), max(10.0, min(h + dy, paper_h - y))
        if abs(w - h) < 0.5:  # a circle or square stays one
            new_w = new_h = min(max(new_w, new_h), paper_w - x, paper_h - y)
        self.frame["points"] = fitted(before, x, y, new_w, new_h)

    def _key(self, _c, keyval: int, _code: int, mods) -> bool:
        step = 5.0 if mods & Gdk.ModifierType.SHIFT_MASK else 0.5
        move = {Gdk.KEY_Left: (-step, 0), Gdk.KEY_Right: (step, 0), Gdk.KEY_Up: (0, -step), Gdk.KEY_Down: (0, step)}.get(keyval)
        if mods & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_c, Gdk.KEY_x):
            self.cut() if keyval == Gdk.KEY_x else self.copy()
        elif menu_key(keyval, mods):
            self.menu(0, 0)
        elif self.cornering and keyval == Gdk.KEY_Escape:
            self.set_cornering(False)
        elif self.cornering and keyval in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down):
            self.canvas.corner = (self.canvas.corner + (1 if keyval == Gdk.KEY_Page_Down else -1)) % len(self.frame["points"])
            self.area.queue_draw()
        elif self.cornering and keyval == Gdk.KEY_Insert:
            self.add_corner()
        elif self.cornering and keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.remove_corner()
        elif move and self.cornering:
            self.move_corner(self.frame["points"], self.canvas.corner % len(self.frame["points"]), *move)
            self.place()
            self.canvas.frame_changed(self.frame, "nudge", relayout=True)
        elif move:
            self._moved([list(p) for p in self.frame["points"]], *move)
            self.place()
            self.canvas.frame_changed(self.frame, "nudge", relayout=True)
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.canvas.remove_frame(self.frame)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not self.frame["block"]:
            self.edit()
        else:
            return False
        return True

    # ------------------------------------------------------------ writing
    def edit(self) -> Gtk.Popover:
        """A writing box beside the shape; the shape updates as you type."""
        pop = Gtk.Popover(position=Gtk.PositionType.RIGHT)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=8,
                      margin_start=8, margin_end=8)
        text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8, left_margin=10,
                            right_margin=10, accepts_tab=False)
        text.add_css_class("textarea")
        buf = text.get_buffer()
        buf.set_enable_undo(False)
        buf.set_text(self.frame["text"])

        def typed(b: Gtk.TextBuffer) -> None:
            set_frame_text(self.frame, b.get_text(b.get_start_iter(), b.get_end_iter(), False))
            self._describe()
            self.canvas.frame_changed(self.frame, "text", relayout=False)

        buf.connect("changed", typed)
        scroll = Gtk.ScrolledWindow(child=text, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_size_request(280, 140)
        box.append(scroll)
        row = Gtk.Box(spacing=4)
        for ic, tip, action in (("text_decrease", _("Smaller"), lambda: self.style(size=max(4.0, self.frame["size"] - 1))),
                                ("text_increase", _("Bigger"), lambda: self.style(size=min(96.0, self.frame["size"] + 1))),
                                ("format_bold", _("Bold (selected words, or all)"), lambda: self.emphasize(buf, "bold", "b")),
                                ("format_italic", _("Italic (selected words, or all)"), lambda: self.emphasize(buf, "italic", "i")),
                                ("format_underlined", _("Underline (selected words, or all)"), lambda: self.emphasize(buf, "", "u")),
                                ("format_align_left", _("Align left"), lambda: self.style(align="left")),
                                ("format_align_center", _("Centre"), lambda: self.style(align="center")),
                                ("format_align_right", _("Align right"), lambda: self.style(align="right"))):
            b = Gtk.Button(tooltip_text=tip, focus_on_click=False)  # the typing stays in the writing box
            b.set_child(icon(ic))
            for css in ("flat", "circle", "small"):
                b.add_css_class(css)
            b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
            b.connect("clicked", lambda *_, action=action: (action(), text.grab_focus()))
            row.append(b)
        box.append(row)
        pop.set_child(box)
        pop.set_parent(self)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), setattr(self, "editor", None), False)[2]))
        self.editor = pop
        pop.popup()
        text.grab_focus()
        return pop

    def emphasize(self, buf: Gtk.TextBuffer, key: str, style: str) -> None:
        """`key` is the shape-wide flag; underline has none and lives only on words."""
        frame, length = self.frame, len(self.frame["text"])
        bounds = buf.get_selection_bounds()
        whole = bool(key) and frame[key]
        if bounds:
            runs, whole = toggle_words(frame["runs"], whole, bounds[0].get_offset(), bounds[1].get_offset(), style, length)
        elif key:
            runs, whole = [r for r in frame["runs"] if r[2] != style], not whole
        else:
            runs, whole = toggle_words(frame["runs"], False, 0, length, style, length)
        self.style(runs=runs, **({key: whole} if key else {}))

    def settings(self) -> Gtk.Popover:
        """Line, gaps and the picture inside, each with its number."""
        pop = Gtk.Popover(position=Gtk.PositionType.RIGHT)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=8, margin_bottom=8, margin_start=8,
                      margin_end=8)
        box.set_size_request(300, -1)

        def put(key: str, value) -> None:
            if key == "line":
                self.style(line=value or 0.3, outline=value > 0)
            else:
                self.style(**{key: value})

        f = self.frame
        box.append(slider(_("Line (mm)"), f["line"] if f["outline"] else 0, 0, 5, lambda v: put("line", v), 0.1))
        box.append(slider(_("Inside gap"), f["pad_in"], 0, 20, lambda v: put("pad_in", v)))
        box.append(slider(_("Outside gap"), f["pad_out"], 0, 30, lambda v: put("pad_out", v)))
        wrap = Gtk.CheckButton(label=_("Page text goes around it"), active=f["wrap"])
        wrap.connect("toggled", lambda b: put("wrap", b.get_active()))
        box.append(wrap)
        if f["image"]:
            box.append(slider(_("Enlarge"), f["zoom"], 1, 6, lambda v: put("zoom", v), 0.1))
            box.append(slider(_("Left / right"), f["dx"], -1, 1, lambda v: put("dx", v), 0.05))
            box.append(slider(_("Up / down"), f["dy"], -1, 1, lambda v: put("dy", v), 0.05))
        pop.set_child(box)
        pop.set_parent(self)

        def closed(p) -> None:  # the page's text is laid out around it again
            GLib.idle_add(lambda: (p.unparent(), self.canvas.frame_changed(self.frame, "settings", relayout=True), False)[2])

        pop.connect("closed", closed)
        pop.popup()
        return pop

    def set_picture(self, data: bytes) -> bool:
        data = pagepaint.fit_photo(data)
        mime = sniff_picture(data)
        if mime is None:
            self.canvas.toast("Choose a PNG, JPEG or SVG picture (SVG: 5 MB at most).")
            return False
        self.frame["image"] = {"mime": mime, "data": base64.b64encode(data).decode("ascii")}
        self.canvas.frame_changed(self.frame, "picture", relayout=True)
        return True

    def choose_picture(self) -> None:
        dialog = Gtk.FileDialog(title=_("Picture for this shape"))

        def chosen(d, result) -> None:
            try:
                file = d.open_finish(result)
                self.set_picture(bytes(file.load_bytes(None)[0].get_data()))
            except GLib.Error:
                return

        dialog.open(self.get_root(), None, chosen)

    def _bare(self) -> dict:
        """The shape alone: no words, picture or block inside."""
        return {**self.frame, "text": "", "runs": [], "image": None, "block": "", "more": []}

    def _inside(self) -> dict | None:
        by_id = {b.id: b for b in self.canvas.session.doc.blocks()}
        found = [by_id[i].to_dict() for i in contents(self.frame) if i in by_id]
        return found[0] if len(found) == 1 else {"type": "group", "blocks": found} if found else None

    @property
    def has_contents(self) -> bool:
        return bool(self.frame["text"].strip() or self.frame["image"] or self.frame["block"])

    def copy(self, whole: bool = False) -> None:
        data = {**self.frame, "block": "", "more": [], "held": self._inside()} if whole else self._bare()
        clipboard.copy("shape", data)

    def save_for_reuse(self, whole: bool = False) -> None:
        if whole:
            block = ShapeBlock(frame={**self.frame, "block": "", "more": []}, held=self._inside() or {})
        else:
            block = ShapeBlock(frame=self._bare())
        self.canvas.save_block_as(block)

    def style(self, **changes) -> None:
        self.frame.update(changes)
        self.canvas.frame_changed(self.frame, "style", relayout=False)

    def _insert_entries(self) -> list:
        """Every kind of block that can sit in a shape."""
        from ..editor.blocks import block_specs
        from .insert import make_table

        def put(spec) -> None:
            self.canvas.put_inside(self.frame, make_table(3, 3) if spec.type == "table" else spec.create())

        return [(spec.label, lambda s=spec: put(s)) for _name, spec in block_specs.items() if spec.type not in ("shape", "exact")]

    def cut(self) -> None:
        self.copy(True)  # moving it takes what is inside along
        frame = self.frame
        for block in [x for x in self.canvas.session.doc.blocks() if x.id in contents(frame)]:
            self.canvas.session.remove_block(block)
        self.canvas.remove_frame(frame)

    def menu(self, x: float, y: float) -> Gtk.Popover:
        frame, canvas = self.frame, self.canvas
        every = canvas.frame_on_every_page(frame)
        held = bool(frame["block"])

        def flip(key: str, value, relayout: bool = False) -> Callable[[], None]:
            def run() -> None:
                self.style(**{key: value})
                if relayout:
                    canvas.frame_changed(frame, key, relayout=True)

            return run

        entries: list = [
            (_("Cut"), self.cut, {"accel": menu.CUT}),
            (_("Copy"), self.copy, {"accel": menu.COPY}),
            *([(_("Copy with contents"), lambda: self.copy(True))] if self.has_contents else []),
            (_("Paste"), canvas.paste_clipboard, {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()}),
            (_("Duplicate"), lambda: canvas.duplicate_frame(frame, self.sheet)),
            (_("Delete"), lambda: canvas.remove_frame(frame), {"accel": _("Delete"), "enabled": not held}),
            None,
        ]
        if held:
            entries += [(_("Insert into shape"), self._insert_entries()), None]
        else:
            entries.append((_("Edit text"), self.edit))
            if not (every or self.has_contents):
                entries.append((_("Insert into shape"), self._insert_entries()))
            entries.append((_("Change picture…") if frame["image"] else _("Insert picture…"), self.choose_picture))
            if frame["image"]:
                entries.append((_("Remove picture"), lambda: (self.style(image=None),
                                                          canvas.frame_changed(frame, "picture", relayout=True))))
            entries.append((_("Edit points"), lambda: self.set_cornering(not self.cornering), {"checked": self.cornering}))
            if self.cornering:
                entries += [(_("Add point"), self.add_corner), (_("Remove point"), self.remove_corner)]
            entries.append(None)
        entries += [(_("Show outline"), flip("outline", not frame["outline"]), {"checked": frame["outline"]}),
                    (_("Wrap page text around"), flip("wrap", not frame["wrap"], True), {"checked": frame["wrap"]})]
        if not held:
            entries += [
                (_("Show on all pages"), lambda: canvas.set_frame_every(frame, self.sheet, not every), {"checked": every}),
                (_("Overflow into next shape"), flip("continues", not frame["continues"]), {"checked": frame["continues"]}),
                *[(_("Align text {key}").format(key=key), flip("valign", key), {"current": frame["valign"] == key})
                  for key in ("top", "middle")],
            ]
        entries += [None, (_("Format shape…"), self.settings), (_("Save to Blocks…"), self.save_for_reuse)]
        if self.has_contents:
            entries.append((_("Save to Blocks with contents…"), lambda: self.save_for_reuse(True)))
        if held:
            entries += [None, (_("Place in line with text"), lambda: canvas.remove_frame(frame))]
        return popover_menu(self, entries, x, y)
