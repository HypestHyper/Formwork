"""The visual template editor: a sheet you arrange by dragging, with the settings of what is selected
beside it.

Drag things to move them and their corner to resize them; drag the dashed lines to set the margins, a hole
to move the punch in or out, and the fold line to size the folded corner.
"""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from ..core.binding import BINDINGS, FOLDS, STAPLES
from ..core.elements import DESIGN, NUMBER_FORMATS, PAGES, PT_MM, LINE_SPACING, clean_element
from ..core.model import Layout, Letterhead
from ..render.css import effective_margins
from . import pagepaint
from .dialogs import confirm
from .editor.widgets import dropdown, entry, icon_button, labeled, segmented, spin, text_area
from .icons import icon
from .selectable import selectable
from ..i18n import _

AUTOSAVE_MS = 500
MAX_LOGO_BYTES = 5_000_000
IMAGE_MIMES = ("image/png", "image/jpeg", "image/svg+xml", "image/webp")
FONTS = [("sans-serif", _("Sans-serif")), ("serif", _("Serif")), ("monospace", _("Monospace"))]
COLORS = [("", _("Black")), ("#555555", _("Dark grey")), ("#8a8a8a", _("Grey")), ("#c00000", _("Red")), ("#1f3a93", _("Blue")),
          ("#1e7a34", _("Green"))]
WIDTH, HEIGHT = DESIGN
NAMES = {"text": _("Text"), "image": _("Picture"), "line": _("Line"), "box": _("Box"), "number": _("Page number")}
SIDES = ("top", "right", "bottom", "left")
PAD = 18  # px around the sheet


def guess_mime(name: str, data: bytes) -> str | None:
    ctype, _ = Gio.content_type_guess(name, data)
    mime = Gio.content_type_get_mime_type(ctype) if ctype else None
    return mime if mime in IMAGE_MIMES else None


def snap(value: float, targets: tuple[float, ...], reach: float = 1.5) -> float:
    """`value` pulled onto a nearby guide, else to the half millimetre."""
    for target in targets:
        if abs(value - target) <= reach:
            return round(target, 2)
    return round(value * 2) / 2


class TemplateEditor(Gtk.Box):
    """Edits one template and saves it as you go."""

    def __init__(self, app, template: Letterhead, toast: Callable[[str], None],
                 on_status: Callable[[str], None] | None = None, on_title: Callable[[str], None] | None = None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.toast = app, toast
        self.on_status, self.on_title = on_status or (lambda _t: None), on_title or (lambda _t: None)
        self.lh = Letterhead.from_dict(template.to_dict())
        self.selected: int | None = None
        self.first_page = True
        self.status = _("All changes saved")
        self._assets: set[str] = set(self.lh.assets())  # cleaned up on close if nothing uses them
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._last = self.lh.to_dict()
        self._last_key: str | None = None
        self._save_timer = 0
        self._filling = False
        self._deleted = False
        self._drag: dict | None = None

        self.append(self._toolbar())
        body = Gtk.Box(vexpand=True)
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, focusable=True)
        self.area.add_css_class("pg-desk")
        self.area.set_draw_func(self._draw)
        self.area.update_property([Gtk.AccessibleProperty.LABEL],
                                  [_("Template page. Arrows move the selected item, Delete removes it.")])
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", lambda _g, x, y: self.press(x, y))
        drag.connect("drag-update", lambda _g, dx, dy: self.drag(dx, dy))
        drag.connect("drag-end", lambda *_: self.release())
        self.area.add_controller(drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self.area.set_cursor_from_name(self._cursor(x, y)))
        self.area.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.area.add_controller(keys)
        body.append(self.area)
        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=16,
                             margin_start=12, margin_end=12)
        side = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.panel)
        side.set_size_request(320, -1)
        side.set_hexpand(False)  # fields inside ask to expand; the page keeps the room
        side.add_css_class("tpl-panel")
        body.append(side)
        self.append(body)
        self._build_panel()
        self._buttons()

    # ------------------------------------------------------------ tool bar
    def _toolbar(self) -> Gtk.Widget:
        bar = Adw.WrapBox(child_spacing=6, line_spacing=4) if hasattr(Adw, "WrapBox") else Gtk.Box(spacing=6)
        bar.add_css_class("ribbon")
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(6)
        self.name_entry = entry(self.lh.name, self._set_name, _("Template name"), "doc-title", width_chars=18, hexpand=False)
        self.name_entry.set_valign(Gtk.Align.CENTER)
        bar.append(self.name_entry)

        def button(label: str, ic: str, action: Callable[[], None], tip: str) -> Gtk.Button:
            b = Gtk.Button(tooltip_text=tip, valign=Gtk.Align.CENTER)
            inner = Gtk.Box(spacing=6)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=label))
            b.set_child(inner)
            b.add_css_class("rb-big")
            b.connect("clicked", lambda *_: action())
            bar.append(b)
            return b

        self.undo_btn = button(_("Undo"), "undo", self.undo, _("Undo (Ctrl+Z)"))
        self.redo_btn = button(_("Redo"), "redo", self.redo, _("Redo (Ctrl+Shift+Z)"))
        button(_("Text"), "text_fields", lambda: self.add("text"), _("Add a piece of text, e.g. your name and address"))
        button(_("Picture"), "image", self.choose_picture, _("Add a logo or other picture"))
        button(_("Page number"), "tag", lambda: self.add("number"), _("Add the page number"))
        button(_("Line"), "horizontal_rule", lambda: self.add("line"), _("Add a line"))
        button(_("Box"), "crop_square", lambda: self.add("box"), _("Add a frame"))
        view = segmented([("first", _("First page"), ""), ("rest", _("Other pages"), "")], "first",
                         lambda v: self.show_page(v == "first"))
        view.set_tooltip_text(_("Which sheet to look at: items can be limited to the first page or the others"))
        bar.append(view)
        return bar

    def _buttons(self) -> None:
        self.undo_btn.set_sensitive(bool(self._undo))
        self.redo_btn.set_sensitive(bool(self._redo))

    def _set_name(self, text: str) -> None:
        if not self._filling:
            self.lh.name = text.strip() or _("Template")
            self.on_title(self.lh.name)
            self.commit("name", panel=False)

    def show_page(self, first: bool) -> None:
        self.first_page = first
        self.area.queue_draw()

    # ------------------------------------------------------------ history and saving
    def commit(self, key: str | None = None, panel: bool = True) -> None:
        """Record a change: undo step (same key in a row = one step), redraw, save soon."""
        now = self.lh.to_dict()
        if now != self._last:
            if key is None or key != self._last_key:
                self._undo.append(self._last)
                del self._undo[:-200]
                self._redo.clear()
            self._last, self._last_key = now, key
            self._save_soon()
        self.area.queue_draw()
        self._buttons()
        if panel:
            self._build_panel()

    def _restore(self, snapshot: dict) -> None:
        self.lh = Letterhead.from_dict(snapshot)
        self._last, self._last_key = snapshot, None
        if self.selected is not None and self.selected >= len(self.lh.elements):
            self.selected = None
        self._filling = True
        self.name_entry.set_text(self.lh.name)
        self._filling = False
        self.on_title(self.lh.name)
        self._save_soon()
        self.area.queue_draw()
        self._buttons()
        self._build_panel()

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self._last)
            self._restore(self._undo.pop())

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self._last)
            self._restore(self._redo.pop())

    def _status(self, text: str) -> None:
        self.status = text
        self.on_status(text)

    def _save_soon(self) -> None:
        self._status(_("Saving…"))
        if self._save_timer:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(AUTOSAVE_MS, self.save)

    def save(self) -> bool:
        import sqlite3

        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_timer = 0
        if self._deleted:
            return False
        try:
            self.app.library.save_letterhead(self.lh)
            self._status(_("All changes saved"))
        except (sqlite3.Error, OSError) as e:
            self.toast(_("Can't save the template: {e}").format(e=e))
            self._status(_("Not saved"))
        return False

    def close(self) -> None:
        if self._save_timer:
            self.save()
        used = {a for other in self.app.library.list_letterheads() for a in other.assets()}
        for asset in self._assets - used:
            self.app.library.delete_asset(asset)

    def delete_template(self) -> None:
        def go() -> None:
            self._deleted = True
            self.app.library.delete_letterhead(self.lh.id)
            root = self.get_root()
            if hasattr(root, "close_template"):
                root.close_template(self)

        confirm(self, _("Delete “{name}”?").format(name=self.lh.name), _("Documents that use it will have no template."), _("Delete"), go)

    # ------------------------------------------------------------ items
    def add(self, kind: str, **more) -> None:
        top, right, _bottom, left = effective_margins(Layout(), self.lh)
        line = self.lh.font_size_pt * LINE_SPACING * PT_MM
        where = {
            "text": {"x": left, "y": max(6.0, top - 12), "w": 80.0, "h": line, "text": _("Your text"),
                     "size": self.lh.font_size_pt},
            "number": {"x": (WIDTH - 40) / 2, "y": HEIGHT - 12, "w": 40.0, "h": line, "size": self.lh.font_size_pt * 0.9,
                       "align": "center", "format": _("{n} / {total}")},
            "line": {"x": left, "y": max(5.0, top - 3), "w": WIDTH - left - right, "h": 0.3},
            "box": {"x": left, "y": top, "w": 60.0, "h": 30.0},
            "image": {"x": WIDTH - right - 30, "y": 8.0, "w": 30.0, "h": 18.0},
        }[kind]
        item = clean_element({"kind": kind, **where, **more})
        if item is None:
            return
        self.lh.elements.append(item)
        self.selected = len(self.lh.elements) - 1
        self.commit()
        self.area.grab_focus()

    def choose_picture(self, replace: int | None = None) -> None:
        dialog = Gtk.FileDialog(title=_("Choose a picture"))
        wanted = Gtk.FileFilter(name=_("Images"))
        for mime in IMAGE_MIMES:
            wanted.add_mime_type(mime)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(wanted)
        dialog.set_filters(filters)

        def done(d, result) -> None:
            try:
                chosen = d.open_finish(result)
                data = bytes(chosen.load_bytes(None)[0].get_data())
            except GLib.Error as e:
                if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.toast(_("Can't read that file: {message}").format(message=e.message))
                return
            self.add_picture(chosen.get_basename() or "picture", data, replace)

        dialog.open(self.get_root(), None, done)

    def add_picture(self, name: str, data: bytes, replace: int | None = None) -> bool:
        mime = guess_mime(name, data)
        ratio = pagepaint.ratio_of(data) if mime else None
        if mime is None or ratio is None:
            self.toast(_("Use a PNG, JPEG, SVG or WebP image"))
            return False
        if len(data) > MAX_LOGO_BYTES:
            self.toast(_("That image is too large (5 MB max)"))
            return False
        asset = self.app.library.add_asset(name, mime, data)
        self._assets.add(asset)
        if replace is not None:
            item = self.lh.elements[replace]
            item.update(asset=asset, h=round(item["w"] * ratio, 2))
            self.commit()
            return True
        top, right, _bottom, _left = effective_margins(Layout(), self.lh)
        w = min(30.0, max(10.0, top - 8) / ratio)  # starts in the top margin, clear of the text
        self.add("image", asset=asset, w=w, h=w * ratio, x=WIDTH - right - w, y=6.0)
        return True

    def select(self, index: int | None) -> None:
        self.selected = index
        self._build_panel()
        self.area.queue_draw()

    def remove(self) -> None:
        if self.selected is not None:
            del self.lh.elements[self.selected]
            self.selected = None
            self.commit()

    def duplicate(self) -> None:
        if self.selected is not None:
            item = dict(self.lh.elements[self.selected])
            item.update(x=item["x"] + 4, y=item["y"] + 4)
            self.lh.elements.append(item)
            self.selected = len(self.lh.elements) - 1
            self.commit()

    def move(self, dx: float, dy: float) -> None:
        if self.selected is not None:
            item = self.lh.elements[self.selected]
            item.update(x=round(item["x"] + dx, 2), y=round(item["y"] + dy, 2))
            self.commit(f"nudge:{self.selected}")

    def _key(self, _c, keyval: int, _code: int, mods) -> bool:
        step = 5.0 if mods & Gdk.ModifierType.SHIFT_MASK else 0.5
        move = {Gdk.KEY_Left: (-step, 0), Gdk.KEY_Right: (step, 0), Gdk.KEY_Up: (0, -step), Gdk.KEY_Down: (0, step)}.get(keyval)
        if move and self.selected is not None:
            self.move(*move)
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.remove()
        elif keyval == Gdk.KEY_Escape:
            self.select(None)
        else:
            return False
        return True

    # ------------------------------------------------------------ geometry on screen
    def _view(self) -> tuple[float, float, float]:
        """(pixels per mm, left of the sheet, top of the sheet)."""
        w, h = self.area.get_width() or 600, self.area.get_height() or 800
        scale = max(0.5, min((w - 2 * PAD) / WIDTH, (h - 2 * PAD) / HEIGHT))
        return scale, (w - WIDTH * scale) / 2, (h - HEIGHT * scale) / 2

    def to_screen(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        scale, ox, oy = self._view()
        return ox + x_mm * scale, oy + y_mm * scale

    def hit(self, x: float, y: float) -> tuple[str, int]:
        """What is under the pointer: ("handle"|"item"|"hole"|"crease"|"fold"|"margin"|"", index)."""
        scale, ox, oy = self._view()
        mx, my, near = (x - ox) / scale, (y - oy) / scale, 6 / scale
        if self.selected is not None:
            e = self.lh.elements[self.selected]
            if abs(mx - e["x"] - e["w"]) <= near and abs(my - e["y"] - e["h"]) <= near:
                return "handle", self.selected
        for i in range(len(self.lh.elements) - 1, -1, -1):  # the one drawn last is on top
            e = self.lh.elements[i]
            slack_y = max(0.0, near - e["h"] / 2)  # thin lines are still easy to grab
            slack_x = max(0.0, near - e["w"] / 2)
            if e["x"] - slack_x <= mx <= e["x"] + e["w"] + slack_x and e["y"] - slack_y <= my <= e["y"] + e["h"] + slack_y:
                return "item", i
        m = pagepaint.marks_of(self.lh, WIDTH, HEIGHT)
        for i, (hx, hy, r) in enumerate(m.holes):
            if (mx - hx) ** 2 + (my - hy) ** 2 <= (r + near / 2) ** 2:
                return "hole", i
        if m.creases and abs(mx + my - self.lh.corner_mm) <= near and 0 <= mx <= self.lh.corner_mm + near:
            return "crease", 0
        if self.lh.fold == "custom" and abs(my - self.lh.fold_at_mm) <= near and mx <= 14:
            return "fold", 0
        top, right, bottom, left = effective_margins(Layout(), self.lh)
        for i, (distance, inside) in enumerate(((abs(my - top), left - near <= mx <= WIDTH - right + near),
                                                (abs(mx - (WIDTH - right)), top - near <= my <= HEIGHT - bottom + near),
                                                (abs(my - (HEIGHT - bottom)), left - near <= mx <= WIDTH - right + near),
                                                (abs(mx - left), top - near <= my <= HEIGHT - bottom + near))):
            if distance <= near and inside:
                return "margin", i
        return "", 0

    def _cursor(self, x: float, y: float) -> str:
        what, i = self.hit(x, y)
        return {"handle": "se-resize", "item": "move", "hole": "col-resize", "crease": "nwse-resize",
                "fold": "row-resize", "margin": "row-resize" if i in (0, 2) else "col-resize"}.get(what, "default")

    # ------------------------------------------------------------ dragging
    def press(self, x: float, y: float) -> None:
        self.area.grab_focus()
        what, i = self.hit(x, y)
        if what in ("item", "handle") and i != self.selected:
            self.select(i)
        elif what == "" and self.selected is not None:
            self.select(None)
        self._drag = {"what": what, "i": i, "margins": effective_margins(Layout(), self.lh),
                      "item": dict(self.lh.elements[i]) if what in ("item", "handle") else None,
                      "inset": self.lh.binding_spec().inset, "corner": self.lh.corner_mm, "fold": self.lh.fold_at_mm}

    def drag(self, dx: float, dy: float) -> None:
        d = self._drag
        if not d or not d["what"] or (abs(dx) < 2 and abs(dy) < 2 and not d.get("moved")):
            return
        d["moved"] = True
        scale = self._view()[0]
        dx, dy = dx / scale, dy / scale
        top, right, bottom, left = d["margins"]
        what = d["what"]
        if what == "item":
            e, was = self.lh.elements[d["i"]], d["item"]
            xs = (left, WIDTH - right - was["w"], (WIDTH - was["w"]) / 2)
            ys = (top, HEIGHT - bottom - was["h"])
            e["x"] = snap(max(0.0, min(WIDTH - 2, was["x"] + dx)), xs)
            e["y"] = snap(max(0.0, min(HEIGHT - 2, was["y"] + dy)), ys)
        elif what == "handle":
            e, was = self.lh.elements[d["i"]], d["item"]
            if e["kind"] == "image":  # a picture keeps its shape
                w = max(4.0, was["w"] + max(dx, dy * was["w"] / was["h"]))
                e["w"], e["h"] = round(w, 2), round(w * was["h"] / was["w"], 2)
            else:
                e["w"] = max(2.0 if e["kind"] != "line" else 0.2, snap(was["w"] + dx, (WIDTH - right - was["x"],)))
                e["h"] = max(0.2, round((was["h"] + dy) * 5) / 5)
        elif what == "margin":
            i = d["i"]
            out = list(d["margins"])
            out[i] = round(max(0.0, min(100.0, out[i] + (dy, -dx, -dy, dx)[i])) * 2) / 2
            self.lh.margins_mm = tuple(out)
            self.lh.free_margins = True
        elif what == "hole":
            self.lh.hole_inset_mm = round(max(4.0, min(40.0, d["inset"] + dx)) * 2) / 2
        elif what == "crease":
            self.lh.corner_mm = float(round(max(10.0, min(80.0, d["corner"] + (dx + dy)))))
        elif what == "fold":
            self.lh.fold_at_mm = float(round(max(10.0, min(HEIGHT - 10, d["fold"] + dy))))
        self.area.queue_draw()

    def release(self) -> None:
        d, self._drag = self._drag, None
        if d and d.get("moved"):
            self.commit()

    # ------------------------------------------------------------ drawing
    def _draw(self, _area, cr, width: int, height: int) -> None:
        scale, ox, oy = self._view()
        cr.save()
        cr.translate(ox, oy)
        cr.scale(scale, scale)
        cr.set_source_rgba(0, 0, 0, 0.18)
        cr.rectangle(1.2, 1.6, WIDTH, HEIGHT)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(0, 0, WIDTH, HEIGHT)
        cr.fill()
        lh = self.lh
        margins = effective_margins(Layout(), lh)
        top, right, bottom, left = margins
        cr.set_source_rgb(0.9, 0.9, 0.9)  # grey bars stand for the document's text
        y, k = top + 3, 0
        while y < HEIGHT - bottom - 5:
            cr.rectangle(left, y, (WIDTH - left - right) * (0.55 if k % 5 == 4 else 0.98), 2.4)
            cr.fill()
            y += 7.5 if k % 5 != 4 else 14
            k += 1
        sheet = 1 if self.first_page else 2
        load = self.app.library.get_asset
        from ..core.elements import on_sheet

        for e in lh.elements:
            if on_sheet(e, sheet):
                pagepaint.element(cr, e, lh.font_family, load, (sheet, 3))
            else:  # not on this sheet: a faint outline, so it can still be found and dragged
                cr.set_source_rgba(0, 0, 0, 0.18)
                cr.set_line_width(1 / scale)
                cr.rectangle(e["x"], e["y"], e["w"], e["h"])
                cr.stroke()
        pagepaint.margin_box(cr, margins, WIDTH, HEIGHT, scale, 0.9 if self._drag and self._drag["what"] == "margin" else 0.6)
        pagepaint.binding_marks(cr, pagepaint.marks_of(lh, WIDTH, HEIGHT), scale, 0.9)
        if lh.staple == "fold-corner":  # the square the folded corner covers
            cr.set_source_rgba(*pagepaint.GUIDE, 0.08)
            cr.rectangle(0, 0, lh.corner_mm, lh.corner_mm)
            cr.fill()
        if self.selected is not None and self.selected < len(lh.elements):
            e = lh.elements[self.selected]
            cr.set_source_rgb(*(0.8, 0.1, 0.1) if self.covered(e) else pagepaint.GUIDE)
            cr.set_line_width(1.5 / scale)
            cr.rectangle(e["x"], e["y"], e["w"], e["h"])
            cr.stroke()
            side = 8 / scale
            cr.rectangle(e["x"] + e["w"] - side / 2, e["y"] + e["h"] - side / 2, side, side)
            cr.fill()
        cr.restore()

    def covered(self, e: dict) -> str:
        """Why an item would be hidden or punched through, or ""."""
        m = pagepaint.marks_of(self.lh, WIDTH, HEIGHT)
        for x, y, r in m.holes:
            if e["x"] - r < x < e["x"] + e["w"] + r and e["y"] - r < y < e["y"] + e["h"] + r:
                return _("A hole would be punched through this.")
        if m.creases and e["x"] < self.lh.corner_mm and e["y"] < self.lh.corner_mm:
            return _("The folded corner would cover this.")
        return ""

    # ------------------------------------------------------------ settings panel
    def _build_panel(self) -> None:
        while (child := self.panel.get_first_child()) is not None:
            self.panel.remove(child)
        if self.selected is None:
            self._page_settings()
        else:
            self._item_settings(self.selected)

    def _heading(self, text: str) -> None:
        label = selectable(Gtk.Label(label=text, xalign=0, margin_top=6))
        label.add_css_class("heading")
        self.panel.append(label)

    def _number(self, label: str, value: float, lo: float, hi: float, step: float, put: Callable[[float], None],
                key: str, rebuild: bool = False, digits: int = 1) -> Gtk.Widget:
        def changed(v: float) -> None:
            put(v)
            self.commit(key, panel=rebuild)

        return labeled(label, spin(value, lo, hi, step, changed, digits=digits), expand=True)

    def _pair(self, *widgets: Gtk.Widget) -> None:
        row = Gtk.Box(spacing=8, homogeneous=True)
        for w in widgets:
            row.append(w)
        self.panel.append(row)

    def _switch(self, text: str, on: bool, put: Callable[[bool], None]) -> None:
        row = Gtk.Box(spacing=12)
        label = Gtk.Label(label=text, xalign=0, hexpand=True, wrap=True)
        row.append(selectable(label))
        sw = Gtk.Switch(active=on, valign=Gtk.Align.CENTER)
        sw.update_property([Gtk.AccessibleProperty.LABEL], [text])
        sw.connect("notify::active", lambda w, _p: (put(w.get_active()), self.commit(panel=False)))
        row.append(sw)
        self.panel.append(row)

    def _choice(self, label: str, options: dict, current: str, attr: str) -> None:
        def put(value: str) -> None:
            if value != getattr(self.lh, attr):
                setattr(self.lh, attr, value)
                if attr == "binding":
                    self.lh.hole_inset_mm = 0.0  # each kind of punch has its own usual distance
                if attr == "staple":
                    self.lh.staple_inset_mm = 0.0
                GLib.idle_add(lambda: (self.commit(), False)[1])  # after the dropdown has closed

        self.panel.append(labeled(label, dropdown([(k, _(v)) for k, v in options.items()], current, put)))

    def _page_settings(self) -> None:
        lh = self.lh
        self._heading(_("On the page"))
        if not lh.elements:
            hint = selectable(Gtk.Label(label=_("Nothing yet. Add text, a logo or page numbers from the bar above."),
                                        wrap=True, xalign=0))
            hint.add_css_class("dim")
            self.panel.append(hint)
        for i, e in enumerate(lh.elements):
            summary = e["text"].split("\n")[0] if e["kind"] == "text" else ""
            row = Gtk.Button(label=f"{NAMES[e['kind']]}{': ' + summary[:28] if summary else ''}")
            row.add_css_class("tpl-item")
            row.get_child().set_halign(Gtk.Align.START)
            row.connect("clicked", lambda *_, i=i: self.select(i))
            self.panel.append(row)

        self._heading(_("Margins (mm)"))
        effective = effective_margins(Layout(), lh)

        def margin(i: int) -> Gtk.Widget:
            def put(v: float) -> None:
                m = list(lh.margins_mm)
                m[i] = v
                self.lh.margins_mm = tuple(m)
                self.lh.free_margins = True

            return self._number(SIDES[i].capitalize(), effective[i], 0, 100, 0.5, put, f"margin{i}")

        self._pair(margin(0), margin(2))
        self._pair(margin(3), margin(1))

        self._heading(_("Binding"))
        self._choice(_("Holes"), BINDINGS, lh.binding, "binding")
        if lh.binding:
            self._pair(self._number(_("Edge to hole centre"), lh.binding_spec().inset, 4, 40, 0.5,
                                    lambda v: setattr(self.lh, "hole_inset_mm", v), "inset"),
                       self._number(_("Hole to text"), lh.hole_gap_mm, 0, 40, 0.5,
                                    lambda v: setattr(self.lh, "hole_gap_mm", v), "gap"))
        self._choice(_("Staple"), STAPLES, lh.staple, "staple")
        if lh.staple:
            row = [self._number(_("Edge to staple"), lh.binding_spec().pin, 3, 40, 0.5,
                                lambda v: setattr(self.lh, "staple_inset_mm", v), "pin")]
            if lh.staple == "fold-corner":
                row.append(self._number(_("Folded corner"), lh.corner_mm, 10, 80, 1,
                                        lambda v: setattr(self.lh, "corner_mm", v), "corner"))
            self._pair(*row)
        self._choice(_("Fold marks"), FOLDS, lh.fold, "fold")
        if lh.fold == "custom":
            self._pair(self._number(_("From the top"), lh.fold_at_mm, 10, HEIGHT - 10, 1,
                                    lambda v: setattr(self.lh, "fold_at_mm", v), "fold-at"))
        if lh.binding or lh.staple:
            self._switch(_("Print hole and staple marks"), lh.print_binding, lambda v: setattr(self.lh, "print_binding", v))
        if lh.fold:
            self._switch(_("Print fold marks"), lh.print_fold, lambda v: setattr(self.lh, "print_fold", v))

        self._heading(_("Page numbers"))
        self._pair(self._number(_("Pages without a number at the start"), lh.number_from - 1, 0, 50, 1,
                                lambda v: setattr(self.lh, "number_from", int(v) + 1), "number-from",
                                digits=0))
        if not any(e["kind"] == "number" for e in lh.elements):
            hint = selectable(Gtk.Label(label=_("Add a page number from the bar above and drag it where you want it."),
                                        wrap=True, xalign=0))
            hint.add_css_class("dim")
            hint.add_css_class("tiny")
            self.panel.append(hint)

        self._heading(_("Document text"))
        self.panel.append(labeled(_("Font"), dropdown(FONTS, lh.font_family, lambda v: (
            setattr(self.lh, "font_family", v), self.commit(panel=False)))))
        self._pair(self._number(_("Size (pt)"), lh.font_size_pt, 7, 18, 0.5,
                                lambda v: setattr(self.lh, "font_size_pt", v), "font-size"))

        delete = Gtk.Button(label=_("Delete this template"), margin_top=12)
        delete.add_css_class("danger")
        delete.connect("clicked", lambda *_: self.delete_template())
        self.panel.append(delete)

    def _item_settings(self, i: int) -> None:
        e = self.lh.elements[i]

        def put(key: str, value, rebuild: bool = False) -> None:
            self.lh.elements[i][key] = value
            self.commit(f"{key}:{i}", panel=rebuild)

        back = Gtk.Button(halign=Gtk.Align.START)
        inner = Gtk.Box(spacing=6)
        inner.append(icon("arrow_upward"))
        inner.append(Gtk.Label(label=_("Page settings")))
        back.set_child(inner)
        back.add_css_class("text")
        back.connect("clicked", lambda *_: self.select(None))
        self.panel.append(back)
        self._heading(NAMES[e["kind"]])
        warning = self.covered(e)
        if warning:
            label = selectable(Gtk.Label(label=warning, wrap=True, xalign=0))
            label.add_css_class("error-text")
            self.panel.append(label)

        if e["kind"] == "text":
            self.panel.append(text_area(e["text"], lambda v: put("text", v)))
        if e["kind"] == "number":
            formats = list(NUMBER_FORMATS.items())
            if e["format"] not in NUMBER_FORMATS:
                formats.append((e["format"], e["format"]))
            self.panel.append(labeled(_("Looks like"), dropdown(formats, e["format"], lambda v: put("format", v))))
        if e["kind"] in ("text", "number"):
            style = Gtk.Box(spacing=8)
            for key, label, ic in (("bold", _("Bold"), "format_bold"), ("italic", _("Italic"), "format_italic")):
                b = Gtk.ToggleButton(active=e[key], tooltip_text=label)
                b.set_child(icon(ic))
                b.add_css_class("circle")
                b.update_property([Gtk.AccessibleProperty.LABEL], [label])
                b.connect("toggled", lambda w, key=key: put(key, w.get_active()))
                style.append(b)
            style.append(segmented([("left", _("Left"), "format_align_left"), ("center", _("Center"), "format_align_center"),
                                    ("right", _("Right"), "format_align_right")], e["align"], lambda v: put("align", v)))
            self.panel.append(style)
            self._pair(labeled(_("Size (pt)"), spin(e["size"], 4, 96, 0.5, lambda v: put("size", v), digits=1)),
                       labeled(_("Colour"), dropdown(COLORS, e["color"], lambda v: put("color", v))))
        if e["kind"] == "image":
            replace = Gtk.Button(label=_("Choose another picture…"))
            replace.add_css_class("tonal")
            replace.connect("clicked", lambda *_: self.choose_picture(i))
            self.panel.append(replace)

        def size(key: str, value: float) -> None:
            item = self.lh.elements[i]
            if item["kind"] == "image":
                ratio = item["h"] / item["w"]
                item["w"], item["h"] = (value, round(value * ratio, 2)) if key == "w" else (round(value / ratio, 2), value)
            else:
                item[key] = value

        self._heading(_("Position and size (mm)"))
        self._pair(self._number(_("From left"), e["x"], 0, WIDTH, 0.5, lambda v: self.lh.elements[i].__setitem__("x", v), f"x:{i}"),
                   self._number(_("From top"), e["y"], 0, HEIGHT, 0.5, lambda v: self.lh.elements[i].__setitem__("y", v), f"y:{i}"))
        self._pair(self._number(_("Width"), e["w"], 0.2, WIDTH, 0.5, lambda v: size("w", v), f"w:{i}"),
                   self._number(_("Height"), e["h"], 0.2, HEIGHT, 0.5, lambda v: size("h", v), f"h:{i}"))
        self.panel.append(labeled(_("Shown on"), dropdown([(k, _(v)) for k, v in PAGES.items()], e["pages"], lambda v: put("pages", v))))
        row = Gtk.Box(spacing=8, margin_top=8)
        row.append(icon_button("content_copy", _("Duplicate"), self.duplicate))
        row.append(icon_button("delete", _("Delete (Delete key)"), self.remove))
        self.panel.append(row)
