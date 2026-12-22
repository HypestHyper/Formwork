"""Draw a sheet's fixed content with cairo: template elements, page numbers, marks and pictures.

Callers scale the context so that one unit is one millimetre of paper. The same positions as the PDF
(render/overlay.py): the page view, the template editor and the thumbnails all draw through here.
"""

from __future__ import annotations

import math
import hashlib

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import GLib, Gdk, GdkPixbuf, Pango, PangoCairo  # noqa: E402

from ..core.binding import Marks, marks
from ..core.decor import border_lines, watermark_angle, watermark_size
from ..core.elements import BASELINE, LINE_SPACING, PT_MM, number_text, on_sheet, placed
from ..core.model import Letterhead
from ..core.elements import MAX_PICTURE_BYTES
from ..core.wrap import BANDS

GUIDE = (0.1, 0.45, 0.8)
_FAMILY = {"sans-serif": "Sans", "serif": "Serif", "monospace": "Monospace"}
_FINE = 10.0  # text is laid out this many times larger than the paper's millimetres, for even spacing
_pixbufs: dict[tuple[str, int], GdkPixbuf.Pixbuf | None] = {}


def pixbuf(data: bytes, width_px: int) -> GdkPixbuf.Pixbuf | None:
    """A PNG, SVG, ... rasterised about `width_px` wide (cached)."""
    width_px = max(8, min(2400, (width_px + 63) // 64 * 64))
    key = (hashlib.sha256(data).hexdigest(), width_px)
    if key not in _pixbufs:
        if len(_pixbufs) > 200:
            _pixbufs.clear()
        try:
            loader = GdkPixbuf.PixbufLoader()

            def size(l, w: int, h: int) -> None:
                if w > 0 and h > 0:
                    l.set_size(width_px, max(1, round(width_px * h / w)))

            loader.connect("size-prepared", size)
            loader.write(data)
            loader.close()
            _pixbufs[key] = loader.get_pixbuf()
        except GLib.Error:
            _pixbufs[key] = None
    return _pixbufs[key]


def ratio_of(data: bytes) -> float | None:
    """Height / width of a picture, or None when it can't be read."""
    pb = pixbuf(data, 512)
    return pb.get_height() / pb.get_width() if pb and pb.get_width() else None


def outline(data: bytes) -> list:
    """The visible part of a picture, band by band (see core/wrap.py): follows a transparent background."""
    pb = pixbuf(data, 256)
    if pb is None or not pb.get_has_alpha():
        return []  # no transparency: the box is the shape
    width, height, stride, step = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_n_channels()
    pixels = pb.read_pixel_bytes().get_data()
    seen = bytes(1 if alpha > 24 else 0 for alpha in range(256))  # faint smudges don't push text away
    bands = min(BANDS, height)
    out: list = []
    for band in range(bands):
        left, right = width, -1
        for row in range(band * height // bands, max(band * height // bands + 1, (band + 1) * height // bands)):
            start = row * stride + step - 1
            alphas = pixels[start:start + width * step:step].translate(seen)
            first = alphas.find(1)
            if first >= 0:
                left, right = min(left, first), max(right, alphas.rfind(1))
        out.append([left / width, (right + 1) / width] if right >= 0 else None)
    return out


def image(cr, data: bytes, x: float, y: float, w: float, h: float, align: str = "center") -> bool:
    """A picture fitted into the box, keeping its shape."""
    scale_x = abs(cr.get_matrix().xx) or 1.0
    pb = pixbuf(data, round(w * scale_x * 2))
    if pb is None:
        return False
    k = min(w / pb.get_width(), h / pb.get_height())
    dw, dh = pb.get_width() * k, pb.get_height() * k
    cr.save()
    cr.translate(x + {"left": 0.0, "center": (w - dw) / 2, "right": w - dw}[align], y + (h - dh) / 2)
    cr.scale(k, k)
    Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
    cr.paint()
    cr.restore()
    return True


def rounded(cr, w: float, h: float, r: float) -> None:
    r = min(r, w / 2, h / 2)
    if r <= 0:
        cr.rectangle(0, 0, w, h)
        return
    cr.new_sub_path()
    for cx, cy, start in ((w - r, r, -0.5), (w - r, h - r, 0), (r, h - r, 0.5), (r, r, 1)):
        cr.arc(cx, cy, r, start * math.pi, (start + 0.5) * math.pi)
    cr.close_path()


def framed(cr, data: bytes, p: dict, w: float, h: float) -> None:
    """A placed picture as it prints: stretched or not, corners rounded, outlined. `w`, `h` are its size
    in the units of `cr`."""
    k = w / p["w"]
    cr.save()
    rounded(cr, w, h, p.get("radius", 0) * k)
    cr.clip()
    pb = pixbuf(data, round(w * 2)) if p.get("free") else None
    if pb is None:
        image(cr, data, 0, 0, w, h)
    else:
        cr.scale(w / pb.get_width(), h / pb.get_height())
        Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
        cr.paint()
    cr.restore()
    if p.get("frame"):
        rounded(cr, w, h, p.get("radius", 0) * k)
        cr.set_source_rgb(*_rgb(p["color"]))
        cr.set_line_width(p["frame"] * k)
        cr.stroke()


def _rgb(color: str) -> tuple[float, float, float]:
    if len(color) == 7 and color.startswith("#"):
        try:
            return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]
        except ValueError:
            pass
    return 0.0, 0.0, 0.0


def text(cr, item: dict, content: str, family: str) -> None:
    size = item["size"] * PT_MM
    font = Pango.FontDescription()
    first = family.split(",")[0].strip().strip('"')
    font.set_family(_FAMILY.get(first, first))
    font.set_absolute_size(size * _FINE * Pango.SCALE)
    if item["bold"]:
        font.set_weight(Pango.Weight.BOLD)
    if item["italic"]:
        font.set_style(Pango.Style.ITALIC)
    cr.save()
    cr.set_source_rgb(*_rgb(item["color"]))
    cr.scale(1 / _FINE, 1 / _FINE)
    for i, line in enumerate(content.split("\n")):
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(font)
        layout.set_text(line, -1)
        width = layout.get_size()[0] / Pango.SCALE
        x = item["x"] * _FINE + {"left": 0.0, "center": (item["w"] * _FINE - width) / 2,
                                 "right": item["w"] * _FINE - width}[item["align"]]
        baseline = (item["y"] + BASELINE * size + i * size * LINE_SPACING) * _FINE
        cr.move_to(x, baseline - layout.get_baseline() / Pango.SCALE)
        PangoCairo.show_layout(cr, layout)
    cr.restore()


def decor(cr, d: dict | None, width: float, height: float, family: str = "sans-serif") -> None:
    """Page colour, watermark and border, as render/overlay.decor_svg prints them."""
    if not d:
        return
    if d.get("color"):
        cr.set_source_rgb(*_rgb(d["color"]))
        cr.rectangle(0, 0, width, height)
        cr.fill()
    mark = d.get("watermark")
    if mark:
        size = watermark_size(mark["text"], width, height, mark["diagonal"])
        font = Pango.FontDescription()
        first = family.split(",")[0].strip().strip('"')
        font.set_family(_FAMILY.get(first, first))
        font.set_weight(Pango.Weight.BOLD)
        font.set_absolute_size(size * _FINE * Pango.SCALE)
        cr.save()
        cr.translate(width / 2, height / 2)
        cr.rotate(math.radians(watermark_angle(width, height, mark["diagonal"])))
        cr.scale(1 / _FINE, 1 / _FINE)
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(font)
        layout.set_text(mark["text"], -1)
        w, h = (v / Pango.SCALE for v in layout.get_size())
        cr.move_to(-w / 2, -h / 2)
        cr.set_source_rgba(*_rgb(mark["color"]), mark["opacity"])
        PangoCairo.show_layout(cr, layout)
        cr.restore()
    border = d.get("border")
    if border:
        cr.save()
        cr.set_source_rgb(*_rgb(border["color"]))
        for inset, line in border_lines(border):
            cr.set_line_width(line)
            cr.set_dash({"dashed": [line * 4, line * 2], "dotted": [0, line * 2]}.get(border["style"], []))
            cr.set_line_cap(1 if border["style"] == "dotted" else 0)  # round caps make the dots
            cr.rectangle(inset, inset, width - 2 * inset, height - 2 * inset)
            cr.stroke()
        cr.restore()


def element(cr, item: dict, family: str, load_asset, number: tuple[int, int] | None = None) -> None:
    """One placed element (already `placed` for this paper)."""
    kind = item["kind"]
    if kind == "text":
        text(cr, item, item["text"], family)
    elif kind == "number":
        said = number_text(item["format"], number)
        if said:
            text(cr, item, said, family)
    elif kind in ("line", "box"):
        cr.save()
        cr.set_source_rgb(0, 0, 0)
        cr.rectangle(item["x"], item["y"], item["w"], item["h"])
        if kind == "line":
            cr.fill()
        else:
            cr.set_line_width(0.3)
            cr.stroke()
        cr.restore()
    elif load_asset is not None:
        try:
            data = load_asset(item["asset"])[2]
        except KeyError:
            return
        image(cr, data, item["x"], item["y"], item["w"], item["h"], item["align"])


def template(cr, lh: Letterhead, width: float, height: float, load_asset, sheet: int = 1,
             number: tuple[int, int] | None = None) -> None:
    """Everything the template puts on the `sheet`th sheet."""
    for item in lh.elements:
        if on_sheet(item, sheet):
            element(cr, placed(item, width, height), lh.font_family, load_asset, number)


def binding_marks(cr, m: Marks, px: float, alpha: float = 0.75) -> None:
    """Holes, staples, creases and fold marks as on-screen guides. `px` = pixels per millimetre."""
    one = 1 / px
    cr.save()
    cr.set_source_rgba(*GUIDE, alpha)
    cr.set_line_width(one)
    for x, y, r in m.holes:
        cr.new_sub_path()
        cr.arc(x, y, r, 0, 6.2832)
        cr.stroke()
    for x1, y1, x2, y2 in m.creases:
        cr.set_dash([4 * one, 3 * one])
        cr.move_to(x1, y1)
        cr.line_to(x2, y2)
        cr.stroke()
        cr.set_dash([])
    cr.set_line_width(max(0.6, 2.4 * one))
    for x1, y1, x2, y2 in m.staples:
        cr.move_to(x1, y1)
        cr.line_to(x2, y2)
        cr.stroke()
    cr.set_line_width(one)
    for y in m.folds:
        cr.move_to(1, y)
        cr.line_to(9, y)
        cr.stroke()
    cr.restore()


def marks_of(lh: Letterhead, width: float, height: float) -> Marks:
    return marks(lh.binding_spec(), width, height)


def margin_box(cr, margins: tuple[float, float, float, float], width: float, height: float, px: float,
               alpha: float = 0.45) -> None:
    """The dashed rectangle text stays inside."""
    top, right, bottom, left = margins
    cr.save()
    cr.set_source_rgba(*GUIDE, alpha)
    cr.set_line_width(1 / px)
    cr.set_dash([4 / px, 4 / px])
    cr.rectangle(left, top, width - left - right, height - top - bottom)
    cr.stroke()
    cr.restore()


PRINT_SIDE = 5000       # px kept on the long side: a full A3 page at 300 dpi
SMALLEST_SIDE = 600
MAX_PHOTO_BYTES = 80_000_000


def fit_photo(data: bytes) -> bytes:
    """A photo made ready for a document: upright, and small enough to be kept, with as many pixels as
    will fit (JPEG quality gives way before resolution). Anything already fine comes back unchanged."""
    jpeg, png = data.startswith(b"\xff\xd8\xff"), data.startswith(b"\x89PNG\r\n\x1a\n")
    if not (jpeg or png) or len(data) > MAX_PHOTO_BYTES or png and len(data) <= MAX_PICTURE_BYTES:
        return data
    loader = GdkPixbuf.PixbufLoader()

    def sized(ld, w: int, h: int) -> None:  # shrink while decoding, so a huge picture is never held whole
        if max(w, h) > PRINT_SIDE:
            k = PRINT_SIDE / max(w, h)
            ld.set_size(max(1, round(w * k)), max(1, round(h * k)))

    loader.connect("size-prepared", sized)
    try:
        loader.write(data)
        loader.close()
        found = loader.get_pixbuf()
        turned = found.get_option("orientation") not in (None, "1")
        if not turned and len(data) <= MAX_PICTURE_BYTES:
            return data
        upright = found.apply_embedded_orientation()
        clear = png and upright.get_has_alpha()
        side = max(upright.get_width(), upright.get_height())
        full = side
        while True:
            k = side / full
            shown = upright if k >= 1 else upright.scale_simple(
                max(1, round(upright.get_width() * k)), max(1, round(upright.get_height() * k)),
                GdkPixbuf.InterpType.BILINEAR)
            for quality in (("",) if clear else ("92", "88", "82")):
                _ok, out = (shown.save_to_bufferv("png", [], []) if clear else
                            shown.save_to_bufferv("jpeg", ["quality"], [quality]))
                if len(out) <= MAX_PICTURE_BYTES:
                    return bytes(out)
            side = int(side * 0.85)
            if side < SMALLEST_SIDE:
                return data
    except GLib.Error:
        return data
