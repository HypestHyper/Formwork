"""Draw a signature with the mouse, a touchpad or a pen; smooth and thicken it with sliders; keep it as SVG."""

from __future__ import annotations

from typing import Any, Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .dialogs import local_path  # noqa: E402
from ..core import signature
from ..core.elements import sniff_picture
from . import pagepaint
from .editor.widgets import calm
from .icons import icon
from .selectable import selectable
from ..i18n import _

PAD = (560, 240)


def paint(cr, drawing: dict[str, Any], width: float, height: float, align_bottom: bool = True) -> None:
    """The signature scaled to fit a width x height box (cairo context)."""
    x, y, w, h = signature.bounds(drawing)
    scale = min(width / w, height / h)
    cr.save()
    cr.translate((width - w * scale) / 2, (height - h * scale) * (1.0 if align_bottom else 0.5))
    cr.scale(scale, scale)
    cr.translate(-x, -y)
    _stroke(cr, signature.curves(drawing), drawing["thickness"])
    cr.restore()


def _stroke(cr, curves, thickness: float) -> None:
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(thickness)
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)
    for points in curves:
        cr.move_to(*points[0])
        if len(points) == 1:
            cr.line_to(points[0][0] + 0.1, points[0][1])
        for a, b in zip(points[1:], points[2:]):
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            x0, y0 = cr.get_current_point()
            # a quadratic curve written as cairo's cubic
            cr.curve_to(x0 + 2 / 3 * (a[0] - x0), y0 + 2 / 3 * (a[1] - y0),
                        mid[0] + 2 / 3 * (a[0] - mid[0]), mid[1] + 2 / 3 * (a[1] - mid[1]), *mid)
        if len(points) > 1:
            cr.line_to(*points[-1])
        cr.stroke()


def preview(drawing: dict[str, Any], width: int, height: int) -> Gtk.DrawingArea:
    """A widget showing a signature."""
    area = Gtk.DrawingArea(accessible_role=Gtk.AccessibleRole.IMG)
    area.set_content_width(width)
    area.set_content_height(height)
    area.update_property([Gtk.AccessibleProperty.LABEL], [_("Signature")])
    area.set_draw_func(lambda _a, cr, w, h: paint(cr, drawing, w, h))
    return area


class SignatureDialog:
    def __init__(self, drawing: dict[str, Any] | None, on_done: Callable[[dict[str, Any] | None], None]) -> None:
        self.strokes: list[list[list[float]]] = [list(s) for s in drawing["strokes"]] if drawing else []
        self.smooth = drawing["smooth"] if drawing else 4
        self.thickness = drawing["thickness"] if drawing else 2.6
        self.on_done = on_done
        self.dialog = Adw.Dialog(title=_("Signature"), content_width=PAD[0] + 40)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.use = Gtk.Button(label=_("Use signature"), valign=Gtk.Align.CENTER)
        self.use.add_css_class("filled")
        self.use.connect("clicked", lambda *_: self.accept())
        header.pack_end(self.use)
        if drawing:
            remove = Gtk.Button(label=_("Remove"), valign=Gtk.Align.CENTER, tooltip_text=_("Take the signature off the page"))
            remove.add_css_class("text")
            remove.connect("clicked", lambda *_: (self.dialog.close(), on_done(None)))
            header.pack_start(remove)
        view.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=8, margin_bottom=16,
                      margin_start=20, margin_end=20)
        box.append(selectable(Gtk.Label(label=_("Sign in the box with the mouse, touchpad or a pen."), xalign=0)))
        self.area = Gtk.DrawingArea(halign=Gtk.Align.CENTER, focusable=True)
        self.area.set_content_width(PAD[0])
        self.area.set_content_height(PAD[1])
        self.area.add_css_class("sign-pad")
        self.area.set_cursor_from_name("crosshair")
        self.area.update_property([Gtk.AccessibleProperty.LABEL], [_("Signature drawing area")])
        self.area.set_draw_func(self._draw)
        drag = Gtk.GestureDrag()  # mouse, touch and pens alike
        drag.connect("drag-begin", lambda g, x, y: self.begin(x, y))
        drag.connect("drag-update", lambda g, dx, dy: self._update(g, dx, dy))
        self.area.add_controller(drag)
        box.append(self.area)

        grid = Gtk.Grid(column_spacing=12, row_spacing=4)
        for row, (name, low, high, step, value, attr) in enumerate((
                (_("Smoothing"), 0, signature.SMOOTH_MAX, 1, self.smooth, "smooth"),
                (_("Thickness"), signature.THICKNESS[0], signature.THICKNESS[1], 0.2, self.thickness, "thickness"))):
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
            calm(scale).set_value(value)
            scale.set_hexpand(True)
            scale.update_property([Gtk.AccessibleProperty.LABEL], [name])
            scale.connect("value-changed", lambda s, attr=attr: self.adjust(attr, s.get_value()))
            grid.attach(Gtk.Label(label=name, xalign=0), 0, row, 1, 1)
            grid.attach(scale, 1, row, 1, 1)
        box.append(grid)

        row = Gtk.Box(spacing=8)
        self.buttons = []
        for text, ic, fn in ((_("Undo stroke"), "undo", self.undo), (_("Clear"), "delete", self.clear), (_("Save as SVG…"), "download", self.export)):
            b = Gtk.Button()
            inner = Gtk.Box(spacing=6)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=text))
            b.set_child(inner)
            b.add_css_class("tonal")
            b.add_css_class("small")
            b.connect("clicked", lambda *_, fn=fn: fn())
            row.append(b)
            self.buttons.append(b)
        box.append(row)
        view.set_content(box)
        self.dialog.set_child(view)
        self._changed()

    # ------------------------------------------------------------ drawing
    def begin(self, x: float, y: float) -> None:
        self.strokes.append([[round(x, 1), round(y, 1)]])
        self._changed()

    def extend(self, x: float, y: float) -> None:
        last = self.strokes[-1][-1]
        if abs(x - last[0]) + abs(y - last[1]) >= 1.5:
            self.strokes[-1].append([round(max(0, min(PAD[0], x)), 1), round(max(0, min(PAD[1], y)), 1)])
            self._changed()

    def _update(self, gesture, dx: float, dy: float) -> None:
        ok, x, y = gesture.get_start_point()
        if ok and self.strokes:
            self.extend(x + dx, y + dy)

    def _draw(self, _area, cr, width: int, height: int) -> None:
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.set_source_rgba(0, 0, 0, 0.25)
        cr.set_line_width(1)
        cr.move_to(30, height * 0.72)
        cr.line_to(width - 30, height * 0.72)
        cr.stroke()
        if self.strokes:
            _stroke(cr, [signature.smooth(s, self.smooth) for s in self.strokes], self.thickness)

    # ------------------------------------------------------------ controls
    def drawing(self) -> dict[str, Any] | None:
        return signature.clean_drawing({"strokes": self.strokes, "smooth": self.smooth, "thickness": self.thickness})

    def adjust(self, attr: str, value: float) -> None:
        setattr(self, attr, int(value) if attr == "smooth" else round(value, 1))
        self.area.queue_draw()

    def undo(self) -> None:
        if self.strokes:
            self.strokes.pop()
            self._changed()

    def clear(self) -> None:
        self.strokes = []
        self._changed()

    def _changed(self) -> None:
        self.use.set_sensitive(bool(self.strokes))
        for b in getattr(self, "buttons", []):
            b.set_sensitive(bool(self.strokes))
        self.area.queue_draw()

    def export(self) -> None:
        drawing = self.drawing()
        if drawing is None:
            return

        def done(dialog, result) -> None:
            try:
                path = local_path(dialog.save_finish(result), self.area)
                if path is None:
                    return
                with open(path, "w", encoding="utf-8") as f:
                    f.write(signature.to_svg(drawing))
            except GLib.Error:
                return
            except OSError as e:
                root = self.area.get_root()
                if hasattr(root, "toast"):
                    root.toast(_("Can't save the signature: {value}").format(value=e.strerror or e))

        Gtk.FileDialog(title=_("Save signature"), initial_name="signature.svg").save(self.area.get_root(), None, done)

    def accept(self) -> None:
        drawing = self.drawing()
        if drawing is not None:
            self.dialog.close()
            self.on_done(drawing)

    def present(self, parent: Gtk.Widget) -> None:
        self.dialog.present(parent)


def draw_signature(parent: Gtk.Widget, drawing: dict[str, Any] | None,
                   on_done: Callable[[dict[str, Any] | None], None]) -> SignatureDialog:
    dialog = SignatureDialog(drawing, on_done)
    dialog.present(parent.get_root())
    return dialog


def _card(data: bytes) -> Gtk.Widget:
    """A saved signature on white, as it will look on paper."""
    area = Gtk.DrawingArea(accessible_role=Gtk.AccessibleRole.IMG)
    area.set_content_width(150)
    area.set_content_height(54)

    def draw(_a, cr, w: int, h: int) -> None:
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        pagepaint.image(cr, data, 6, 4, w - 12, h - 8)

    area.set_draw_func(draw)
    return area


def import_signature(parent: Gtk.Widget, library, on_pick: Callable[[bytes, str], None],
                     toast: Callable[[str], None]) -> None:
    """Choose a PNG or SVG file, keep it with the saved signatures and use it."""
    dialog = Gtk.FileDialog(title=_("Import a signature (PNG or SVG)"))
    wanted = Gtk.FileFilter(name=_("PNG and SVG pictures"))
    for mime in ("image/png", "image/svg+xml"):
        wanted.add_mime_type(mime)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(wanted)
    dialog.set_filters(filters)

    def done(d, result) -> None:
        try:
            chosen = d.open_finish(result)
        except GLib.Error:
            return
        try:
            data = bytes(chosen.load_bytes(None)[0].get_data())
        except GLib.Error as e:
            toast(_("Can't read that file: {message}").format(message=e.message))
            return
        add_signature_file(library, chosen.get_basename() or "signature", data, on_pick, toast)

    dialog.open(parent.get_root(), None, done)


def add_signature_file(library, name: str, data: bytes, on_pick: Callable[[bytes, str], None],
                       toast: Callable[[str], None]) -> bool:
    mime = sniff_picture(data)
    if mime not in ("image/png", "image/svg+xml") or pagepaint.ratio_of(data) is None:
        toast(_("Use a PNG or SVG picture (5 MB at most)"))
        return False
    library.add_signature(name, mime, data)
    on_pick(data, mime)
    return True


def choose_picture(parent: Gtk.Widget, on_pick: Callable[[bytes, str], None], toast: Callable[[str], None]) -> None:
    """Choose a photo or drawing (PNG, JPEG, SVG) for the page."""
    dialog = Gtk.FileDialog(title=_("Insert a picture"))
    wanted = Gtk.FileFilter(name=_("Pictures"))
    for mime in ("image/png", "image/jpeg", "image/svg+xml"):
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
                toast(_("Can't read that file: {message}").format(message=e.message))
            return
        use_picture(data, on_pick, toast)

    dialog.open(parent.get_root(), None, done)


def use_picture(data: bytes, on_pick: Callable[[bytes, str], None], toast: Callable[[str], None]) -> bool:
    ready = pagepaint.fit_photo(data)
    mime = sniff_picture(ready)
    if mime is None or pagepaint.ratio_of(ready) is None:
        toast("Use a PNG, JPEG or SVG picture (SVG: 5 MB at most)")
        return False
    if len(ready) < len(data):
        toast(_("Large photo reduced to fit the document, still sharp enough to print"))
    on_pick(ready, mime)
    return True


def signature_panel(library, on_pick: Callable[[bytes, str], None], parent: Gtk.Widget,
                    close: Callable[[], None], toast: Callable[[str], None]) -> Gtk.Widget:
    """What the Signature popup shows. `on_pick(data, mime)` places the chosen one; `parent` is a widget
    that stays alive after the popup closes (dialogs open over it)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10, margin_start=10,
                  margin_end=10)
    saved = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

    def fill() -> None:
        while (child := saved.get_first_child()) is not None:
            saved.remove(child)
        items = library.list_signatures()
        if not items:
            hint = Gtk.Label(label=_("No saved signatures yet.\nDraw one or import a picture."), justify=Gtk.Justification.CENTER)
            hint.add_css_class("dim")
            saved.append(hint)
        for ident, name, mime, data in items:
            row = Gtk.Box(spacing=6)
            pick = Gtk.Button(tooltip_text=_("Place {name} on the page").format(name=name))
            pick.add_css_class("sig-card")
            inner = Gtk.Box(spacing=8)
            inner.append(_card(data))
            kind = Gtk.Label(label="SVG" if mime == "image/svg+xml" else "PNG", valign=Gtk.Align.CENTER)
            kind.add_css_class("tiny")
            kind.add_css_class("dim")
            inner.append(kind)
            pick.set_child(inner)
            pick.update_property([Gtk.AccessibleProperty.LABEL], [f"{name}, {kind.get_label()}"])
            pick.connect("clicked", lambda *_, data=data, mime=mime: (close(), on_pick(data, mime)))
            row.append(pick)
            drop = Gtk.Button(tooltip_text=_("Delete this saved signature"), valign=Gtk.Align.CENTER)
            drop.set_child(icon("delete"))
            for css in ("flat", "circle", "small"):
                drop.add_css_class(css)
            drop.update_property([Gtk.AccessibleProperty.LABEL], [_("Delete {name}").format(name=name)])
            drop.connect("clicked", lambda *_, ident=ident: (library.delete_signature(ident), fill()))
            row.append(drop)
            saved.append(row)

    fill()
    box.append(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                  max_content_height=300, child=saved))

    def drawn(drawing: dict[str, Any] | None) -> None:
        if drawing is None:
            return
        data = signature.to_svg(drawing).encode()
        library.add_signature(_("Signature {value}").format(value=len(library.list_signatures()) + 1), "image/svg+xml", data)
        on_pick(data, "image/svg+xml")

    buttons = Gtk.Box(spacing=6, homogeneous=True)
    for label, ic, action in ((_("Draw new"), "draw", lambda: draw_signature(parent, None, drawn)),
                              (_("Import file"), "upload_file", lambda: import_signature(parent, library, on_pick, toast))):
        b = Gtk.Button()
        inner = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        inner.append(icon(ic))
        inner.append(Gtk.Label(label=label))
        b.set_child(inner)
        b.add_css_class("tonal")
        b.add_css_class("small")
        b.connect("clicked", lambda *_, action=action: (close(), action()))
        buttons.append(b)
    box.append(buttons)
    return box


def signature_popover(library, on_pick, parent: Gtk.Widget, toast) -> Gtk.Popover:
    """A popover that builds the signature panel afresh each time it opens."""
    pop = Gtk.Popover()
    pop.connect("show", lambda p: p.set_child(signature_panel(library, on_pick, parent, p.popdown, toast)))
    return pop
