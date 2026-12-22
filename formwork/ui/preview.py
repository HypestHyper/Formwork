"""Live preview pane: the real PDF render, shown as page images beside the editor."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .editor.widgets import segmented  # noqa: E402
from .jobs import render_async  # noqa: E402
from .pdfview import RasterPage  # noqa: E402
from .selectable import selectable
from ..i18n import _, ngettext

DEBOUNCE_MS = 600
RASTER_WIDTH = 1100  # px; scaled down to fit the pane, crisp on HiDPI


class PreviewPane(Gtk.Box):
    def __init__(self, get_snapshot: Callable[[], dict], lib_path) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.get_snapshot, self.lib_path = get_snapshot, lib_path
        self.mode = "filled"
        self.active = False
        self._timer = 0
        self._running = False
        self._again = False
        self.pages: list[Gtk.Picture] = []
        self.last_pdf: bytes | None = None
        self.render_count = 0

        head = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=8)
        head.append(segmented([("filled", _("Filled"), ""), ("blank", _("Blank"), "")], self.mode, self._set_mode))
        self.status = selectable(Gtk.Label(xalign=1, hexpand=True))
        self.status.add_css_class("tiny")
        self.status.add_css_class("dim")
        head.append(self.status)
        self.append(head)

        self.column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=14, margin_end=14, margin_bottom=20, margin_top=4)
        self.error = selectable(Gtk.Label(wrap=True, xalign=0, visible=False, margin_start=14, margin_end=14))
        self.error.add_css_class("error-text")
        self.column.append(self.error)
        # EXTERNAL, not NEVER: with NEVER the pages' current width becomes the panel's minimum, so a panel
        # that was once made wide could never be made narrow again
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.EXTERNAL, child=self.column)
        self.append(self.scroll)
        self._ratios: list[float] = []  # height / width of each page
        self._fitted = 0
        # fires when the width changes; sizes are set after the layout pass that said so
        self.scroll.get_hadjustment().connect("changed", lambda *_: GLib.idle_add(self._fit_pages))

    def _fit_pages(self) -> bool:
        """Pages are as wide as the panel (up to a limit) and always keep the paper's shape."""
        width = self.scroll.get_width()
        if width and width != self._fitted and self.pages:
            self._fitted = width
            w = max(80, min(width - 28, 900))
            for pic, ratio in zip(self.pages, self._ratios):
                pic.set_size_request(w, round(w * ratio))
        return False

    # ------------------------------------------------------------ control
    def set_active(self, active: bool) -> None:
        self.active = active
        if active:
            self.refresh_now()
        elif self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        self.refresh_now()

    def schedule(self) -> None:
        """Document changed: re-render shortly, once typing pauses."""
        if not self.active:
            return
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(DEBOUNCE_MS, self._fire)

    def _fire(self) -> bool:
        self._timer = 0
        self._start()
        return False

    def refresh_now(self) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self._start()

    # ------------------------------------------------------------ rendering
    def _start(self) -> None:
        if not self.active:
            return
        if self._running:
            self._again = True  # re-render with the latest content when this one finishes
            return
        self._running = True
        self.status.set_label(_("Rendering…"))
        render_async(self.lib_path, self.get_snapshot(), self.mode, self._done, RASTER_WIDTH)

    def _done(self, pdf: bytes | None, pages: list[RasterPage], error: str | None) -> None:
        self._running = False
        self.render_count += 1
        if error:
            self.error.set_label(_("Preview unavailable: {error}").format(error=error))
            self.error.set_visible(True)
            self.status.set_label("")
        else:
            self.error.set_visible(False)
            self.last_pdf = pdf
            self._show(pages)
            self.status.set_label(ngettext("{n} page", "{n} pages", len(pages)).format(n=len(pages)))
        if self._again:
            self._again = False
            self._start()

    def _show(self, pages: list[RasterPage]) -> None:
        adj = self.scroll.get_vadjustment()
        pos = adj.get_value()
        while len(self.pages) > len(pages):  # drop surplus pages
            self.column.remove(self.pages.pop())
        self._ratios = [p.height / p.width for p in pages]
        self._fitted = 0
        GLib.idle_add(self._fit_pages)  # after the pages below are in place
        for i, p in enumerate(pages):
            tex = Gdk.MemoryTexture.new(p.width, p.height, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                        GLib.Bytes.new(p.data), p.stride)
            if i < len(self.pages):
                self.pages[i].set_paintable(tex)
            else:
                pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
                pic.add_css_class("paper")
                pic.set_paintable(tex)
                pic.update_property([Gtk.AccessibleProperty.LABEL], [_("Page {value} preview").format(value=i + 1)])
                self.column.append(pic)
                self.pages.append(pic)
        GLib.idle_add(lambda: (adj.set_value(pos), False)[1])  # keep the reading position
