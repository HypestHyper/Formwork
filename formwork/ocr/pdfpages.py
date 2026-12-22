"""PDF pages as text and images, through Poppler (GObject introspection, loaded lazily)."""

from __future__ import annotations

from .backend import OcrError
from ..i18n import _

MAX_SIDE_PX = 6000


class PdfPages:
    def __init__(self, data: bytes) -> None:
        try:
            import gi

            gi.require_version("Poppler", "0.18")
            import cairo
            from gi.repository import GLib, Poppler
        except (ImportError, ValueError) as e:
            raise OcrError(_("Reading PDF scans needs poppler-glib and pycairo.")) from e
        self._cairo = cairo
        try:
            self.doc = Poppler.Document.new_from_bytes(GLib.Bytes.new(data), None)
        except GLib.Error as e:
            raise OcrError(_("Can't open that PDF: {message}").format(message=e.message)) from None

    def __len__(self) -> int:
        return self.doc.get_n_pages()

    def text(self, i: int) -> str:
        """The page's existing text layer (empty for a pure scan)."""
        return (self.doc.get_page(i).get_text() or "").strip()

    def png(self, i: int, dpi: int = 300) -> bytes:
        import io

        page = self.doc.get_page(i)
        w, h = page.get_size()  # points
        scale = min(dpi / 72, MAX_SIDE_PX / max(w, h))
        cairo = self._cairo
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, max(1, round(w * scale)), max(1, round(h * scale)))
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(scale, scale)
        page.render(cr)
        buf = io.BytesIO()
        surf.write_to_png(buf)
        return buf.getvalue()
