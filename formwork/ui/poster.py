"""Print at real size: open a picture, mark two points whose true distance you know, and get it on as many
sheets as it needs, numbered, with a map for gluing them together."""

from __future__ import annotations

from pathlib import Path

import cairo
import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .dialogs import local_path  # noqa: E402
from ..core.model import PAGE_SIZES_MM
from ..core.poster import UNITS, PosterError, describe, plan, scale_from, to_mm
from ..render.poster import Source, poster_pdf
from . import printing
from .editor.widgets import calm, dropdown, labeled
from .icons import icon
from .selectable import selectable
from ..i18n import _, ngettext

PAPERS = ["A4", "A3", "A5", "Letter", "Legal"]
GRAB = 14  # px


class PosterDialog:
    def __init__(self, toast) -> None:
        self.toast = toast
        self.source: Source | None = None
        self.name = _("Poster")
        self.points: list[list[float]] = []  # in the picture's own units
        self.paper, self.orientation, self.unit = "A4", "auto", "cm"
        self.length, self.margin, self.overlap = 100.0, 7.0, 10.0
        self.plan = None
        self._cache: tuple | None = None
        self._dragging: int | None = None

        self.dialog = Adw.Dialog(title=_("Print at real size"), content_width=1040, content_height=720)
        frame = Adw.ToolbarView()
        frame.add_top_bar(Adw.HeaderBar())
        body = Gtk.Box()
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, focusable=True)
        self.area.add_css_class("pg-desk")
        self.area.set_draw_func(self._draw)
        self.area.update_property([Gtk.AccessibleProperty.LABEL], [_("The picture. Click two points whose distance you know.")])
        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", lambda _g, x, y: self.press(x, y))
        drag.connect("drag-update", lambda g, dx, dy: self._moved(g, dx, dy))
        drag.connect("drag-end", lambda *_: setattr(self, "_dragging", None))
        self.area.add_controller(drag)
        body.append(self.area)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14, margin_bottom=14,
                       margin_start=16, margin_end=16)
        side.set_size_request(310, -1)
        side.set_hexpand(False)
        side.append(self._step(_("1. Choose a picture")))
        self.open_button = self._button(_("Open a picture or SVG…"), "upload_file", "tonal", self.choose)
        side.append(self.open_button)

        side.append(self._step(_("2. Mark a distance you know")))
        hint = selectable(Gtk.Label(label=_("Click two points on the picture, then type how far apart they are in reality."),
                                    wrap=True, xalign=0, max_width_chars=32))
        hint.add_css_class("dim")
        side.append(hint)
        row = Gtk.Box(spacing=8)
        self.length_spin = Gtk.SpinButton.new_with_range(0.1, 100000, 1)
        self.length_spin.set_digits(1)
        calm(self.length_spin).set_value(self.length)
        self.length_spin.set_hexpand(True)
        self.length_spin.update_property([Gtk.AccessibleProperty.LABEL], [_("Real distance between the points")])
        self.length_spin.connect("value-changed", lambda w: self.set(length=w.get_value()))
        row.append(self.length_spin)
        row.append(dropdown([(u, u) for u in UNITS], self.unit, lambda v: self.set(unit=v)))
        side.append(row)
        whole = Gtk.Button(label=_("Use the whole width of the picture"), halign=Gtk.Align.START)
        whole.add_css_class("text")
        whole.add_css_class("small")
        whole.connect("clicked", lambda *_: self.use_width())
        side.append(whole)

        side.append(self._step(_("3. Paper")))
        row = Gtk.Box(spacing=8, homogeneous=True)
        row.append(dropdown([(p, p) for p in PAPERS], self.paper, lambda v: self.set(paper=v)))
        row.append(dropdown([("auto", _("Best way up")), ("portrait", _("Portrait")), ("landscape", _("Landscape"))],
                            self.orientation, lambda v: self.set(orientation=v)))
        side.append(row)
        row = Gtk.Box(spacing=8, homogeneous=True)
        for label, attr, low, high in ((_("Glue overlap (mm)"), "overlap", 0, 40), (_("Printer margin (mm)"), "margin", 0, 25)):
            spin = Gtk.SpinButton.new_with_range(low, high, 1)
            calm(spin).set_value(getattr(self, attr))
            spin.update_property([Gtk.AccessibleProperty.LABEL], [label])
            spin.connect("value-changed", lambda w, attr=attr: self.set(**{attr: w.get_value()}))
            row.append(labeled(label, spin, expand=True))
        side.append(row)

        self.summary = selectable(Gtk.Label(wrap=True, xalign=0, margin_top=8, max_width_chars=30))
        self.summary.add_css_class("heading")
        side.append(self.summary)
        side.append(Gtk.Box(vexpand=True))
        self.save_button = self._button(_("Save as PDF…"), "picture_as_pdf", "filled", self.choose_save)
        self.print_button = self._button(_("Print…"), "print", "tonal", self.print)
        side.append(self.save_button)
        side.append(self.print_button)
        body.append(Gtk.ScrolledWindow(child=side, hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=False))
        frame.set_content(body)
        self.dialog.set_child(frame)
        self.update()

    def _step(self, text: str) -> Gtk.Widget:
        label = selectable(Gtk.Label(label=text, xalign=0, margin_top=6))
        label.add_css_class("heading")
        return label

    def _button(self, label: str, ic: str, style: str, action) -> Gtk.Button:
        b = Gtk.Button()
        inner = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        inner.append(icon(ic))
        inner.append(Gtk.Label(label=label))
        b.set_child(inner)
        b.add_css_class(style)
        b.connect("clicked", lambda *_: action())
        return b

    def present(self, parent: Gtk.Widget) -> None:
        self.dialog.present(parent)

    # ------------------------------------------------------------ choices
    def set(self, **values) -> None:
        for key, value in values.items():
            setattr(self, key, value)
        self.update()

    def load(self, data: bytes, name: str = _("Poster")) -> bool:
        try:
            self.source = Source(data)
        except PosterError as e:
            self.toast(str(e))
            return False
        self.name, self.points, self._cache = name, [], None
        self.update()
        return True

    def use_width(self) -> None:
        if self.source:
            self.points = [[0.0, self.source.height / 2], [self.source.width, self.source.height / 2]]
            self.update()

    def update(self) -> None:
        self.plan = None
        message = _("Open a picture to begin.")
        if self.source:
            message = _("Click two points on the picture.")
            if len(self.points) == 2:
                try:
                    scale = scale_from(self.points[0], self.points[1], to_mm(self.length, self.unit))
                    self.plan = plan(self.source.width * scale, self.source.height * scale, PAGE_SIZES_MM[self.paper],
                                     self.margin, self.overlap, self.orientation)
                    n = len(self.plan.tiles)
                    message = ngettext("{size} on {n} sheet ({cols} × {rows}), plus the guide page",
                                       "{size} on {n} sheets ({cols} × {rows}), plus the guide page", n).format(
                        size=describe(self.plan.width, self.plan.height), n=n, cols=self.plan.cols, rows=self.plan.rows)
                except PosterError as e:
                    message = str(e)
        self.summary.set_label(message)
        self.save_button.set_sensitive(self.plan is not None)
        self.print_button.set_sensitive(self.plan is not None)
        self.area.queue_draw()

    # ------------------------------------------------------------ the picture
    def _view(self) -> tuple[float, float, float]:
        """(screen px per picture unit, left, top)."""
        w, h = self.area.get_width() or 700, self.area.get_height() or 640
        k = min((w - 32) / self.source.width, (h - 32) / self.source.height)
        return k, (w - self.source.width * k) / 2, (h - self.source.height * k) / 2

    def to_screen(self, point) -> tuple[float, float]:
        k, ox, oy = self._view()
        return ox + point[0] * k, oy + point[1] * k

    def press(self, x: float, y: float) -> None:
        if not self.source:
            return
        self.area.grab_focus()
        for i, point in enumerate(self.points):
            sx, sy = self.to_screen(point)
            if abs(sx - x) <= GRAB and abs(sy - y) <= GRAB:
                self._dragging = i
                return
        if len(self.points) >= 2:
            self.points = []
        k, ox, oy = self._view()
        point = [max(0.0, min(self.source.width, (x - ox) / k)), max(0.0, min(self.source.height, (y - oy) / k))]
        self.points.append(point)
        self._dragging = len(self.points) - 1
        self.update()

    def _moved(self, gesture, dx: float, dy: float) -> None:
        ok, x, y = gesture.get_start_point()
        if ok and self._dragging is not None and self.source and (abs(dx) > 1 or abs(dy) > 1):
            k, ox, oy = self._view()
            self.points[self._dragging] = [max(0.0, min(self.source.width, (x + dx - ox) / k)),
                                           max(0.0, min(self.source.height, (y + dy - oy) / k))]
            self.update()

    def _draw(self, _a, cr, width: int, height: int) -> None:
        if not self.source:
            return
        k, ox, oy = self._view()
        size = (max(1, round(self.source.width * k)), max(1, round(self.source.height * k)))
        if self._cache is None or self._cache[0] != size:  # drawing a huge picture once is enough
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, *size)
            inner = cairo.Context(surface)
            inner.set_source_rgb(1, 1, 1)
            inner.paint()
            inner.scale(k, k)
            self.source.draw(inner)
            self._cache = (size, surface)
        cr.set_source_surface(self._cache[1], ox, oy)
        cr.paint()
        if self.plan:  # where the sheets will be cut
            per_mm = size[0] / self.plan.width
            cr.set_line_width(1)
            cr.select_font_face("sans-serif")
            for tile in self.plan.tiles:
                x, y = ox + tile.x * per_mm, oy + tile.y * per_mm
                cr.set_source_rgba(0.1, 0.45, 0.9, 0.9)
                cr.rectangle(x + 0.5, y + 0.5, tile.w * per_mm, tile.h * per_mm)
                cr.stroke()
                if min(tile.w, tile.h) * per_mm > 18:
                    cr.set_font_size(12)
                    cr.set_source_rgba(1, 1, 1, 0.85)
                    cr.rectangle(x + 3, y + 3, 9 + 7 * len(str(tile.number)), 16)
                    cr.fill()
                    cr.set_source_rgb(0.05, 0.2, 0.5)
                    cr.move_to(x + 7, y + 15)
                    cr.show_text(str(tile.number))
        for i, point in enumerate(self.points):
            x, y = self.to_screen(point)
            cr.set_source_rgb(0.9, 0.15, 0.1)
            cr.arc(x, y, 6, 0, 6.2832)
            cr.fill()
        if len(self.points) == 2:
            cr.set_source_rgb(0.9, 0.15, 0.1)
            cr.set_line_width(2)
            cr.move_to(*self.to_screen(self.points[0]))
            cr.line_to(*self.to_screen(self.points[1]))
            cr.stroke()

    # ------------------------------------------------------------ files
    def choose(self) -> None:
        dialog = Gtk.FileDialog(title=_("Choose a picture"))
        wanted = Gtk.FileFilter(name=_("Pictures"))
        for mime in ("image/png", "image/jpeg", "image/svg+xml", "image/webp", "image/tiff", "image/bmp"):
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
            self.load(data, Path(chosen.get_basename() or "Poster").stem)

        dialog.open(self.dialog.get_root(), None, done)

    def build(self) -> bytes:
        return poster_pdf(self.source, self.plan, self.name)

    def save(self, path: Path) -> None:
        try:
            path.write_bytes(self.build())
        except (OSError, cairo.Error, MemoryError) as e:
            self.toast(_("Can't write {name}: {e}").format(name=path.name, e=e))
            return
        self.toast(_("Saved"), path)

    def choose_save(self) -> None:
        dialog = Gtk.FileDialog(title=_("Save the poster"), initial_name=f"{self.name} (poster).pdf")

        def done(d, result) -> None:
            try:
                path = local_path(d.save_finish(result), self.dialog)
            except GLib.Error:
                return
            if path is None:
                return
            self.save(Path(path))

        dialog.save(self.dialog.get_root(), None, done)

    def print(self) -> None:
        printing.print_pdf(self.dialog.get_root(), self.build(), f"{self.name} (poster)", self.paper,
                           "landscape" if self.plan.landscape else "portrait",
                           on_done=lambda r: r == "error" and self.toast(_("Printing failed")))
