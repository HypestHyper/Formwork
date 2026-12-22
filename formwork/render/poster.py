"""The poster as a PDF: one page of instructions with a map, then the sheets at real size."""

from __future__ import annotations

import io

import cairo
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Rsvg", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Rsvg  # noqa: E402

from ..core.poster import Plan, PosterError, describe
from ..i18n import _, ngettext

PT = 72 / 25.4  # per mm
MAX_BYTES = 80_000_000
RULER = 100.0


class Source:
    """A picture or SVG that can be drawn into a box of any size, in its own units."""

    def __init__(self, data: bytes) -> None:
        if not data or len(data) > MAX_BYTES:
            raise PosterError(_("That file is empty or too large."))
        self.svg = self.pixbuf = None
        head = data[:4000].lstrip(b"\xef\xbb\xbf \t\r\n")
        try:
            if head.startswith(b"<") and b"<svg" in head:
                self.svg = Rsvg.Handle.new_from_data(data)
                ok, w, h = self.svg.get_intrinsic_size_in_pixels()
                if not ok:
                    box = self.svg.get_intrinsic_dimensions()
                    if not box.out_has_viewbox:
                        raise PosterError(_("This SVG doesn't say how large it is."))
                    w, h = box.out_viewbox.width, box.out_viewbox.height
            else:
                loader = GdkPixbuf.PixbufLoader()
                loader.write(data)
                loader.close()
                self.pixbuf = loader.get_pixbuf().apply_embedded_orientation()  # photos taken sideways
                w, h = self.pixbuf.get_width(), self.pixbuf.get_height()
                # one surface for every sheet, so a PDF holds the picture once instead of once per page
                self.surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
                paint = cairo.Context(self.surface)
                Gdk.cairo_set_source_pixbuf(paint, self.pixbuf, 0, 0)
                paint.paint()
        except GLib.Error as e:
            raise PosterError(_("That picture can't be read ({message}).").format(message=e.message)) from None
        if w <= 0 or h <= 0:
            raise PosterError(_("That picture has no size."))
        self.width, self.height = float(w), float(h)

    def draw(self, cr: cairo.Context) -> None:
        """At the context's origin, `width` x `height` units."""
        if self.svg is not None:
            box = Rsvg.Rectangle()
            box.x, box.y, box.width, box.height = 0, 0, self.width, self.height
            self.svg.render_document(cr, box)
        else:
            cr.set_source_surface(self.surface, 0, 0)
            cr.paint()


def _text(cr, x: float, y: float, text: str, size: float, bold: bool = False, centre: bool = False) -> None:
    cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    if centre:
        extents = cr.text_extents(text)
        x -= extents.width / 2 + extents.x_bearing
        y -= extents.height / 2 + extents.y_bearing
    cr.move_to(x, y)
    cr.show_text(text)


def _placed(cr, source: Source, scale: float) -> None:
    cr.scale(scale, scale)
    source.draw(cr)


def _guide(cr, source: Source, plan: Plan, scale: float, title: str) -> None:
    """Page one: what you are making, a map of the sheets, and a ruler to check the print scale."""
    page_w, page_h = plan.paper
    margin = 12.0
    cr.set_source_rgb(0, 0, 0)
    _text(cr, margin, margin + 5, title[:60], 6, bold=True)
    sheets = len(plan.tiles)
    lines = [ngettext("Finished size {size}  ·  {n} sheet  ({cols} across, {rows} down)",
                      "Finished size {size}  ·  {n} sheets  ({cols} across, {rows} down)", sheets).format(
                 size=describe(plan.width, plan.height), n=sheets, cols=plan.cols, rows=plan.rows),
             _("1. Print at 100 % (not \"fit to page\"). Check: the ruler below must measure 10 cm."),
             _("2. Cut off the white border of each sheet on the left and top edges, keeping the {overlap:g} mm overlap.").format(overlap=plan.overlap),
             _("3. Lay the sheets out as on this map and glue each one over the grey line of its neighbour.")]
    for i, line in enumerate(lines):
        _text(cr, margin, margin + 13 + i * 5.2, line, 3.4)
    top = margin + 13 + len(lines) * 5.2 + 3
    room_w, room_h = page_w - 2 * margin, page_h - top - margin - 14
    k = min(room_w / plan.width, room_h / plan.height)
    left = margin + (room_w - plan.width * k) / 2
    cr.save()
    cr.translate(left, top)
    cr.rectangle(0, 0, plan.width * k, plan.height * k)
    cr.clip()
    _placed(cr, source, scale * k)
    cr.restore()
    for tile in plan.tiles:
        x, y = left + tile.x * k, top + tile.y * k
        cr.set_source_rgb(0.1, 0.35, 0.7)
        cr.set_line_width(0.3)
        cr.rectangle(x, y, tile.w * k, tile.h * k)
        cr.stroke()
        size = max(2.5, min(9.0, min(tile.w, tile.h) * k * 0.4))
        cr.set_source_rgba(1, 1, 1, 0.8)
        cr.arc(x + tile.w * k / 2, y + tile.h * k / 2, size * 0.8, 0, 6.2832)
        cr.fill()
        cr.set_source_rgb(0, 0, 0)
        _text(cr, x + tile.w * k / 2, y + tile.h * k / 2, str(tile.number), size, bold=True, centre=True)
    ruler = min(RULER, page_w - 2 * margin)
    y = page_h - margin - 4
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(0.3)
    cr.move_to(margin, y)
    cr.line_to(margin + ruler, y)
    for i in range(int(ruler // 10) + 1):
        cr.move_to(margin + i * 10, y - (3 if i % 5 == 0 else 2))
        cr.line_to(margin + i * 10, y)
    cr.stroke()
    _text(cr, margin, y + 5, f"{ruler / 10:g} cm", 3.2)


def _sheet(cr, source: Source, plan: Plan, scale: float, tile) -> None:
    m = plan.margin
    cr.save()
    cr.translate(m, m)
    cr.rectangle(0, 0, tile.w, tile.h)
    cr.clip()
    cr.translate(-tile.x, -tile.y)
    _placed(cr, source, scale)
    cr.restore()
    cr.set_line_width(0.15)
    cr.set_source_rgb(0.55, 0.55, 0.55)
    for x in (m, m + tile.w):  # corner ticks outside the picture: where it begins and ends
        for y in (m, m + tile.h):
            dx, dy = -1 if x == m else 1, -1 if y == m else 1
            cr.move_to(x + dx * 1, y)
            cr.line_to(x + dx * min(m, 6), y)
            cr.move_to(x, y + dy * 1)
            cr.line_to(x, y + dy * min(m, 6))
    cr.stroke()
    cr.set_dash([2, 2])
    if tile.col + 1 < plan.cols:  # the next sheet is glued from this line on
        cr.move_to(m + tile.w - plan.overlap, m)
        cr.line_to(m + tile.w - plan.overlap, m + tile.h)
    if tile.row + 1 < plan.rows:
        cr.move_to(m, m + tile.h - plan.overlap)
        cr.line_to(m + tile.w, m + tile.h - plan.overlap)
    cr.stroke()
    cr.set_dash([])
    cr.set_source_rgb(0.2, 0.2, 0.2)
    label = _("{number}  ·  row {value}, column {value2}").format(number=tile.number, value=tile.row + 1, value2=tile.col + 1)
    _text(cr, m, plan.paper[1] - max(1.2, m / 2 - 1.2), label, min(2.8, max(2.0, m * 0.5)))


def poster_pdf(source: Source, plan: Plan, title: str = _("Poster"), guide: bool = True) -> bytes:
    """`plan` must have been made for this source's shape (width/height in the same proportion)."""
    out = io.BytesIO()
    page_w, page_h = plan.paper
    surface = cairo.PDFSurface(out, page_w * PT, page_h * PT)
    cr = cairo.Context(surface)
    scale = plan.width / source.width
    pages = ([None] if guide else []) + list(plan.tiles)
    for tile in pages:
        cr.save()
        cr.scale(PT, PT)
        if tile is None:
            _guide(cr, source, plan, scale, title)
        else:
            _sheet(cr, source, plan, scale, tile)
        cr.restore()
        cr.show_page()
    surface.finish()
    return out.getvalue()
