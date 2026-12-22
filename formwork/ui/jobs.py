"""Run document rendering off the UI thread."""

from __future__ import annotations

import threading
from typing import Callable

from gi.repository import GLib

from .pdfview import RasterPage, rasterize
from ..i18n import _


def render_async(
    lib_path,
    doc_dict: dict,
    mode: str,
    done: Callable[[bytes | None, list[RasterPage], str | None], None],
    raster_width: int | None = None,
    options=None,
) -> None:
    """Render a document snapshot to PDF (and optionally to page images) in a thread.

    `done(pdf, pages, error)` is called on the main thread. The worker opens its own library
    connection because sqlite connections can't cross threads. `lib_path` must be a real file.
    """

    def work() -> None:
        pdf, pages, error = None, [], None
        try:
            from ..core.library import Library
            from ..core.model import Document
            from ..render import render_pdf

            lib = Library(lib_path)
            try:
                pdf = render_pdf(Document.from_dict(doc_dict), mode, library=lib, options=options)
            finally:
                lib.close()
            if raster_width:
                pages = rasterize(pdf, raster_width)
        except ImportError as e:
            error = _("Needs {value} (is WeasyPrint installed?)").format(value=e.name or 'a missing dependency')
        except Exception as e:  # noqa: BLE001 - shown to the user
            error = str(e) or e.__class__.__name__
        GLib.idle_add(lambda: (done(pdf, pages, error), False)[1])

    threading.Thread(target=work, daemon=True).start()
