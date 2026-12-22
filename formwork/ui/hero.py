"""Empty-state illustration: a blank sheet (dotted lines to write on) and a filled one (values and a total).

Those are the two ways Formwork prints a document, so the first thing you see is the idea of the app.
Drawn with cairo so the tilted sheets stay sharp at any scale (rotated widgets are rasterized and blur),
in the current palette.
"""

from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, Gtk  # noqa: E402

from . import theme


def _round(cr, x, y, w, h, r) -> None:
    cr.new_sub_path()
    for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        cr.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
    cr.close_path()


def _draw(_area, cr, width: int, height: int) -> None:
    app = Gio.Application.get_default()
    seed = app.settings.seed if app and hasattr(app, "settings") else theme.DEFAULT_SEED
    preset = app.settings.palette if app and hasattr(app, "settings") else ""
    palette = theme.palette(seed, Adw.StyleManager.get_default().get_dark(), preset)

    def ink(role: str, alpha: float = 1.0) -> None:
        c = palette[role]
        cr.set_source_rgba(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)), alpha)

    def box(x, y, w, h, role, r=4.0, alpha=1.0) -> None:
        _round(cr, x, y, w, h, r)
        ink(role, alpha)
        cr.fill()

    for kind, cx, angle in (("back", width / 2 - 52, -7), ("front", width / 2 + 52, 5)):
        cr.save()
        cr.translate(cx, height / 2)
        cr.rotate(math.radians(angle))
        cr.translate(-68, -90)
        _round(cr, 1, 6, 136, 180, 16)
        cr.set_source_rgba(0, 0, 0, 0.18)
        cr.fill()
        box(0, 0, 136, 180, "SURFACE_CONTAINER_HIGHEST" if kind == "back" else "SURFACE_BRIGHT", 16)
        box(14, 16, 70, 10, "PRIMARY", 5)
        if kind == "back":
            ink("OUTLINE")
            cr.set_line_width(2)
            cr.set_line_cap(1)  # round dots
            cr.set_dash([0.1, 5])
            for i in range(4):
                cr.move_to(15, 52 + i * 24)
                cr.line_to(121, 52 + i * 24)
            cr.stroke()
            cr.set_dash([])
            box(14, 158, 80, 2, "ON_SURFACE_VARIANT", 1, 0.6)
        else:
            for i, w in enumerate((96, 70, 84)):
                box(14, 42 + i * 18, w, 8, "ON_SURFACE_VARIANT", 4, 0.55)
            for r in range(2):
                for c in range(3):
                    box(14 + c * 38, 104 + r * 18, 34, 14, "SECONDARY_CONTAINER")
            box(90, 140, 34, 14, "TERTIARY")
        cr.restore()


def build_hero() -> Gtk.Widget:
    area = Gtk.DrawingArea(halign=Gtk.Align.CENTER, margin_bottom=8, accessible_role=Gtk.AccessibleRole.PRESENTATION)
    area.set_content_width(300)
    area.set_content_height(220)
    area.set_draw_func(_draw)
    Adw.StyleManager.get_default().connect("notify::dark", lambda *_: area.queue_draw())
    return area
