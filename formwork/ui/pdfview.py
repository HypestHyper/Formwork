"""Rasterize PDF bytes with Poppler (used by the preview). Safe to call from a worker thread."""

from __future__ import annotations

from dataclasses import dataclass

import gi

gi.require_version("Poppler", "0.18")
from gi.repository import GLib, Poppler  # noqa: E402

import cairo  # noqa: E402


@dataclass
class RasterPage:
    width: int
    height: int
    stride: int
    data: bytes  # premultiplied BGRA, as cairo ARGB32 on little-endian


def open_pdf(data: bytes) -> Poppler.Document:
    return Poppler.Document.new_from_bytes(GLib.Bytes.new(data), None)


def rasterize(data: bytes, width_px: int) -> list[RasterPage]:
    doc = open_pdf(data)
    pages = []
    for i in range(doc.get_n_pages()):
        page = doc.get_page(i)
        w, h = page.get_size()
        scale = width_px / w
        pw, ph = max(1, round(w * scale)), max(1, round(h * scale))
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, pw, ph)
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(pw / w, ph / h)
        page.render(cr)
        surf.flush()
        pages.append(RasterPage(pw, ph, surf.get_stride(), bytes(surf.get_data())))
    return pages


def page_texts(data: bytes) -> list[str]:
    """The text layer of each page (empty for a scanned page)."""
    doc = open_pdf(data)
    return [doc.get_page(i).get_text() or "" for i in range(doc.get_n_pages())]
