"""View of one scan: the recognized text (editable, searchable) and the original pages."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..core.library import Scan  # noqa: E402
from .editor.widgets import entry, icon_button, segmented, text_area  # noqa: E402
from .pdfview import RasterPage, rasterize  # noqa: E402
from .selectable import selectable
from ..i18n import _, ngettext

SAVE_MS = 800


class ScanView(Gtk.Box):
    def __init__(self, app, scan: Scan, toast: Callable[[str], None], on_delete: Callable[[Scan], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.app, self.scan, self.toast = app, scan, toast
        self._timer = 0
        self._pages_loaded = False

        bar = Gtk.Box(spacing=8, margin_start=16, margin_end=16, margin_top=4)
        self.title_entry = entry(scan.title, self._set_title, _("Title"), "doc-title")
        bar.append(self.title_entry)
        bar.append(segmented([("text", _("Text"), ""), ("original", _("Original"), "")], "text", self._show))
        bar.append(icon_button("content_copy", _("Copy text"), self._copy))
        bar.append(icon_button("delete", _("Delete scan"), lambda: on_delete(scan)))
        self.append(bar)

        info = ngettext("{n} page", "{n} pages", scan.pages).format(n=scan.pages) + (_(" · read as {langs}").format(langs=scan.langs) if scan.langs else "")
        sub = selectable(Gtk.Label(label=info + _(" · The text is what search finds. Fix recognition mistakes here."), xalign=0,
                        margin_start=24, margin_end=16, wrap=True))
        sub.add_css_class("tiny")
        sub.add_css_class("dim")
        self.append(sub)

        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.text_view = text_area(scan.text, self._set_text)
        self.text_view.set_vexpand(True)
        self.text_view.add_css_class("scan-text")
        holder = Gtk.ScrolledWindow(child=self.text_view, margin_start=16, margin_end=16, margin_bottom=16, vexpand=True)
        self.stack.add_named(holder, "text")
        self.pages_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=16, margin_end=16, margin_bottom=20)
        self.pages_status = selectable(Gtk.Label(label=_("Loading pages…"), xalign=0))
        self.pages_status.add_css_class("dim")
        self.pages_box.append(self.pages_status)
        self.stack.add_named(Gtk.ScrolledWindow(child=self.pages_box, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), "original")
        self.append(self.stack)

    # ------------------------------------------------------------ editing
    def _set_title(self, v: str) -> None:
        self.scan.title = v or _("Untitled scan")
        self._schedule()

    def _set_text(self, v: str) -> None:
        self.scan.text = v
        self._schedule()

    def _schedule(self) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(SAVE_MS, self._flush)

    def _flush(self) -> bool:
        self._timer = 0
        self.app.library.save_scan(self.scan)
        return False

    def close(self) -> None:
        """Flush pending edits; call before discarding the view."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._flush()

    def _copy(self) -> None:
        self.get_clipboard().set(self.scan.text)
        self.toast(_("Text copied"))

    # ------------------------------------------------------------ original pages
    def _show(self, which: str) -> None:
        self.stack.set_visible_child_name(which)
        if which == "original" and not self._pages_loaded:
            self._pages_loaded = True
            self._load_pages()

    def _load_pages(self) -> None:
        try:
            _name, mime, data = self.app.library.get_asset(self.scan.asset_id)
        except KeyError:
            self.pages_status.set_label(_("The original file is missing."))
            return
        if mime != "application/pdf":
            try:
                self._add_texture(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))
                self.pages_status.set_visible(False)
            except GLib.Error:
                self.pages_status.set_label(_("Can't display this image."))
            return

        def work() -> None:
            try:
                pages, err = rasterize(data, 1100), None
            except Exception as e:  # noqa: BLE001
                pages, err = [], str(e)
            GLib.idle_add(lambda: (self._pages_ready(pages, err), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _pages_ready(self, pages: list[RasterPage], err: str | None) -> None:
        if err:
            self.pages_status.set_label(_("Can't display this PDF: {err}").format(err=err))
            return
        self.pages_status.set_visible(False)
        for p in pages:
            self._add_texture(Gdk.MemoryTexture.new(p.width, p.height, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                                    GLib.Bytes.new(p.data), p.stride))

    def _add_texture(self, tex: Gdk.Texture) -> None:
        pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True)
        pic.add_css_class("paper")
        pic.set_paintable(tex)
        self.pages_box.append(pic)
