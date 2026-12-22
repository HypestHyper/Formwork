"""Print a PDF through the system print dialog (Gtk.PrintOperation + Poppler)."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ..i18n import _
from ..render.css import PAGE_SIZES_MM
from .pdfview import open_pdf

ORIENTATIONS = {"portrait": _("portrait"), "landscape": _("landscape")}  # as shown in a sentence



def page_setup_for(page_size: str, orientation: str) -> Gtk.PageSetup:
    setup = Gtk.PageSetup()
    w, h = PAGE_SIZES_MM.get(page_size, PAGE_SIZES_MM["A4"])  # portrait mm, same table the PDF uses
    setup.set_paper_size(Gtk.PaperSize.new_custom(page_size, page_size, w, h, Gtk.Unit.MM))
    setup.set_orientation(Gtk.PageOrientation.LANDSCAPE if orientation == "landscape" else Gtk.PageOrientation.PORTRAIT)
    for side in ("top", "bottom", "left", "right"):
        getattr(setup, f"set_{side}_margin")(0, Gtk.Unit.POINTS)  # margins are part of the PDF
    return setup


def print_pdf(
    parent: Gtk.Window | None,
    pdf: bytes,
    title: str,
    page_size: str = "A4",
    orientation: str = "portrait",
    on_done: Callable[[str], None] | None = None,
    action: Gtk.PrintOperationAction = Gtk.PrintOperationAction.PRINT_DIALOG,
    export_path: str | None = None,
) -> Gtk.PrintOperation:
    """Open the print dialog for `pdf`. `on_done(result)` gets 'applied', 'cancelled', 'error' or 'in-progress'."""
    doc = open_pdf(pdf)
    op = Gtk.PrintOperation()
    op.set_job_name(title)
    op.set_unit(Gtk.Unit.POINTS)
    op.set_use_full_page(True)
    op.set_default_page_setup(page_setup_for(page_size, orientation))
    op.set_n_pages(doc.get_n_pages())
    if export_path:
        op.set_export_filename(export_path)

    def draw(_op, ctx, n):
        cr = ctx.get_cairo_context()
        sheet_w, sheet_h = ctx.get_width(), ctx.get_height()
        page = doc.get_page(n)
        w, h = page.get_size()
        s = min(sheet_w / w, sheet_h / h)  # fit to the paper the user picked
        cr.translate((sheet_w - w * s) / 2, (sheet_h - h * s) / 2)
        cr.scale(s, s)
        page.render_for_printing(cr)

    op.connect("draw-page", draw)
    if on_done:
        op.connect("done", lambda _op, result: on_done(result.value_nick))
    op.run(action, parent)
    return op
