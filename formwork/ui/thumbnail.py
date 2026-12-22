"""Small drawings of what a page template looks like."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..core.model import Layout, Letterhead
from ..render.css import effective_margins
from . import pagepaint
from ..i18n import _

A4 = (210.0, 297.0)


def paint(cr, lh: Letterhead, width: float, height: float, load_asset=None) -> None:
    """A sheet with the template's elements, text area, numbering and marks (cairo context)."""
    w_mm, h_mm = A4
    scale = min(width / w_mm, height / h_mm)
    cr.save()
    cr.scale(scale, scale)
    cr.set_source_rgb(1, 1, 1)
    cr.rectangle(0, 0, w_mm, h_mm)
    cr.fill()
    # grey bars stand for the document's text
    top, right, bottom, left = effective_margins(Layout(), lh)
    inner = w_mm - left - right
    line, k = top + 3, 0
    cr.set_source_rgb(0.82, 0.82, 0.82)
    while line < h_mm - bottom - 6:
        cr.rectangle(left, line, inner * (0.55 if k % 5 == 4 else 0.97), 2.6)
        cr.fill()
        line += 8 if k % 5 != 4 else 15
        k += 1
    pagepaint.template(cr, lh, w_mm, h_mm, load_asset, 1, (1, 3))
    pagepaint.binding_marks(cr, pagepaint.marks_of(lh, w_mm, h_mm), scale, 1.0)
    cr.restore()
    cr.set_source_rgba(0, 0, 0, 0.35)
    cr.set_line_width(1)
    cr.rectangle(0.5, 0.5, w_mm * scale - 1, h_mm * scale - 1)
    cr.stroke()


def thumbnail(lh: Letterhead, width: int = 74, load_asset=None) -> Gtk.DrawingArea:
    area = Gtk.DrawingArea(accessible_role=Gtk.AccessibleRole.IMG, valign=Gtk.Align.CENTER)
    area.set_content_width(width)
    area.set_content_height(round(width * A4[1] / A4[0]))
    area.update_property([Gtk.AccessibleProperty.LABEL], [_("Preview of {name}").format(name=lh.name)])
    area.set_draw_func(lambda _a, cr, w, h: paint(cr, lh, w, h, load_asset))
    return area
