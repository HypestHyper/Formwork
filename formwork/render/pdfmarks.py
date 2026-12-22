"""Draw PDF-editor marks with cairo: the same code paints the screen and the saved file.

`cr` is in PDF points with the origin at the page's top-left corner. Pictures come from `picture(mark)`,
which returns a GdkPixbuf (or None); text uses Pango, so any script and the system fonts work.
"""

from __future__ import annotations

import math
from typing import Callable

import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

HIGHLIGHT = "#ffe14d"
NOTE_SIZE = 18.0
FONT = "Noto Sans, sans-serif"


def rgb(color: str) -> tuple[float, float, float]:
    c = color.lstrip("#")
    return int(c[0:2], 16) / 255, int(c[2:4], 16) / 255, int(c[4:6], 16) / 255


def text_layout(cr, text: str, size: float, width: float | None, bold: bool = False, font: str = FONT):
    layout = PangoCairo.create_layout(cr)
    desc = Pango.FontDescription.from_string(font)
    desc.set_absolute_size(size * Pango.SCALE)
    if bold:
        desc.set_weight(Pango.Weight.BOLD)
    layout.set_font_description(desc)
    if width:
        layout.set_width(int(width * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_text(text, -1)
    return layout


def _arrow_head(cr, x0: float, y0: float, x1: float, y1: float, size: float) -> None:
    a = math.atan2(y1 - y0, x1 - x0)
    for side in (-1, 1):
        cr.move_to(x1, y1)
        cr.line_to(x1 - size * math.cos(a + side * 0.45), y1 - size * math.sin(a + side * 0.45))
    cr.stroke()


def draw_note_icon(cr, x: float, y: float) -> None:
    s = NOTE_SIZE
    cr.set_source_rgb(*rgb(HIGHLIGHT))
    cr.rectangle(x, y, s, s)
    cr.fill_preserve()
    cr.set_source_rgb(.55, .45, 0)
    cr.set_line_width(0.8)
    cr.stroke()
    for k in (0.3, 0.5, 0.7):
        cr.move_to(x + s * .2, y + s * k)
        cr.line_to(x + s * .8, y + s * k)
    cr.stroke()


def draw_mark(cr, m: dict, picture: Callable[[dict], object] | None = None, screen: bool = True) -> None:
    """One mark. `screen=False` (the saved file) leaves out notes: they become real PDF comments."""
    kind, color = m["kind"], m.get("color", "#000000")
    x, y, w, h = m.get("x", 0), m.get("y", 0), m.get("w", 0), m.get("h", 0)
    width = m.get("width", 1.5) or 1.5
    cr.save()
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)
    if kind == "highlight":
        cr.set_source_rgba(*rgb(m.get("color", HIGHLIGHT)), m.get("opacity", .45) or .45)
        for rx, ry, rw, rh in m.get("rects", []):
            cr.rectangle(rx, ry, rw, rh)
        cr.fill()
    elif kind in ("underline", "strike"):
        cr.set_source_rgb(*rgb(m.get("color", "#d32f2f" if kind == "strike" else "#1565c0")))
        for rx, ry, rw, rh in m.get("rects", []):
            cr.set_line_width(max(0.8, rh * 0.07))
            yy = ry + rh * (0.95 if kind == "underline" else 0.55)
            cr.move_to(rx, yy)
            cr.line_to(rx + rw, yy)
        cr.stroke()
    elif kind == "note":
        if screen:
            draw_note_icon(cr, x, y)
    elif kind == "field":  # a new form field: on screen only (the saved file gets a real field)
        if screen:
            cr.rectangle(x, y, w, h)  # (the tint comes with the form's other fields: draw_field_values)
            cr.set_source_rgba(0.13, 0.45, 0.85, 0.9)
            cr.set_line_width(0.8)
            cr.stroke()
            if m.get("ftype") != "check" and m.get("text"):
                cr.set_source_rgba(0.13, 0.45, 0.85, 0.9)
                cr.move_to(x + 2, y - 9)
                PangoCairo.show_layout(cr, text_layout(cr, m["text"], 6.5, None))
    elif kind == "text":
        cr.set_source_rgb(*rgb(color))
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, text_layout(cr, m.get("text", ""), m.get("size", 11) or 11, w or None,
                                               font=m.get("font") or FONT))
    elif kind == "ink":
        pts = m.get("points", [])
        if pts:
            cr.set_source_rgb(*rgb(color))
            cr.set_line_width(width)
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            if len(pts) == 1:
                cr.line_to(pts[0][0] + .01, pts[0][1])
            cr.stroke()
    elif kind in ("rect", "ellipse"):
        cr.set_source_rgb(*rgb(color))
        cr.set_line_width(width)
        if kind == "rect":
            cr.rectangle(min(x, x + w), min(y, y + h), abs(w), abs(h))
        elif abs(w) > 0.1 and abs(h) > 0.1:
            cr.save()
            cr.translate(x + w / 2, y + h / 2)
            cr.scale(abs(w) / 2, abs(h) / 2)
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
        cr.stroke()
    elif kind in ("line", "arrow"):
        cr.set_source_rgb(*rgb(color))
        cr.set_line_width(width)
        cr.move_to(x, y)
        cr.line_to(x + w, y + h)
        cr.stroke()
        if kind == "arrow":
            _arrow_head(cr, x, y, x + w, y + h, 6 + width * 2)
    elif kind == "stamp":
        r, g, b = rgb(m.get("color", "#c62828"))
        cr.set_source_rgba(r, g, b, .9)
        cr.set_line_width(2)
        rad = min(6, h / 4)
        cr.new_sub_path()
        cr.arc(x + w - rad, y + rad, rad, -math.pi / 2, 0)
        cr.arc(x + w - rad, y + h - rad, rad, 0, math.pi / 2)
        cr.arc(x + rad, y + h - rad, rad, math.pi / 2, math.pi)
        cr.arc(x + rad, y + rad, rad, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.stroke()
        layout = text_layout(cr, m.get("text", "").upper(), max(6, h * .45), None, bold=True)
        _ink, logical = layout.get_pixel_extents()
        scale = min(1.0, (w - 8) / max(1, logical.width))
        cr.move_to(x + (w - logical.width * scale) / 2, y + (h - logical.height * scale) / 2)
        cr.scale(scale, scale)
        PangoCairo.show_layout(cr, layout)
    elif kind == "image":
        pix = picture(m) if picture else None
        if pix is not None and w > 0 and h > 0:
            from gi.repository import Gdk

            cr.translate(x, y)
            cr.scale(w / pix.get_width(), h / pix.get_height())
            Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
            cr.paint()
    elif kind == "whiteout":
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(x, y, w, h)
        cr.fill()
    elif kind == "redact":
        cr.set_source_rgb(0, 0, 0)
        cr.rectangle(x, y, w, h)
        cr.fill()
    elif kind == "check":
        s = m.get("size", 12) or 12
        cr.set_source_rgb(*rgb(color))
        cr.set_line_width(max(1.2, s / 8))
        cr.move_to(x + s * .12, y + s * .55)
        cr.line_to(x + s * .42, y + s * .85)
        cr.line_to(x + s * .9, y + s * .15)
        cr.stroke()
    cr.restore()


NUMBER_SPOTS = ("bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left")


def draw_extras(cr, edits, i: int, w: float, h: float) -> None:
    """Page numbers and the watermark, on the page as shown (after rotation)."""
    wm = edits.watermark
    if wm.get("text"):
        cr.save()
        cr.set_source_rgba(.5, .5, .5, wm.get("opacity", .15))
        layout = text_layout(cr, wm["text"], min(w, h) / 7, None, bold=True)
        _ink, logical = layout.get_pixel_extents()
        cr.translate(w / 2, h / 2)
        cr.rotate(-math.atan2(h, w))
        cr.move_to(-logical.width / 2, -logical.height / 2)
        PangoCairo.show_layout(cr, layout)
        cr.restore()
    num = edits.numbers
    if num.get("on"):
        n = num.get("start", 1) + i
        try:
            text = num.get("format", "{n}").format(n=n, total=len(edits.pages) + num.get("start", 1) - 1)
        except (KeyError, IndexError, ValueError):
            text = str(n)
        cr.save()
        cr.set_source_rgb(0, 0, 0)
        layout = text_layout(cr, text, 10, None)
        _ink, logical = layout.get_pixel_extents()
        where = num.get("where", "bottom-center")
        tx = {"left": 36, "right": w - 36 - logical.width}.get(where.split("-")[-1], (w - logical.width) / 2)
        ty = 22 if where.startswith("top") else h - 22 - logical.height
        cr.move_to(tx, ty)
        PangoCairo.show_layout(cr, layout)
        cr.restore()


def rotate_to_view(cr, rotate: int, w: float, h: float) -> None:
    """Turn `cr` (on the page as shown) so drawing in stored-page points lands right. w, h: stored size."""
    if rotate == 90:
        cr.translate(h, 0)
        cr.rotate(math.pi / 2)
    elif rotate == 180:
        cr.translate(w, h)
        cr.rotate(math.pi)
    elif rotate == 270:
        cr.translate(0, w)
        cr.rotate(-math.pi / 2)


def to_stored(rotate: int, w: float, h: float, vx: float, vy: float) -> tuple[float, float]:
    """A point on the page as shown -> the same point on the stored page (w, h: stored size)."""
    if rotate == 90:
        return vy, h - vx
    if rotate == 180:
        return w - vx, h - vy
    if rotate == 270:
        return w - vy, vx
    return vx, vy


def draw_field_values(cr, spots: list, values: dict[str, str], boxes: bool = False) -> None:
    """Form field values drawn where the fields are: spots are (field, widget number, (x, y, w, h)).
    `boxes` tints the fields (on screen), so it shows where to fill in."""
    for f, k, (x, y, w, h) in spots:
        if boxes:
            cr.set_source_rgba(.25, .45, .95, .10)
            cr.rectangle(x, y, w, h)
            cr.fill()
        value = values.get(f["name"], f["value"])
        cr.set_source_rgb(0, 0, 0)
        if f["kind"] in ("check", "radio"):
            on = f["on"][k] if k < len(f["on"]) else "/Yes"
            if value == on:
                draw_mark(cr, {"kind": "check", "x": x + w * .1, "y": y + h * .1, "size": min(w, h) * .8})
        elif value:
            layout = text_layout(cr, value, max(6.0, min(12.0, h * .7)), None)
            cr.move_to(x + 2, y + (h - layout.get_pixel_extents()[1].height) / 2)
            PangoCairo.show_layout(cr, layout)
