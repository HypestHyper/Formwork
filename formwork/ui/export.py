"""The Export window: see the pages as they will come out, switch things off, pick pages, then save a PDF
or print. Nothing here changes the document."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .dialogs import local_path  # noqa: E402
from ..render.options import ExportOptions
from .editor.widgets import segmented
from .icons import icon
from .jobs import render_async
from .selectable import selectable
from ..i18n import _

THUMB = 250  # px wide on screen
RASTER = 500


class ExportDialog:
    def __init__(self, view, mode: str = "filled") -> None:
        self.view = view
        doc = view.session.doc
        self.mode = mode
        self.options = ExportOptions()
        self.included: dict[int, Gtk.CheckButton] = {}
        self.switches: dict[str, Gtk.Switch] = {}
        self.page_count = 0
        self.renders = 0
        self._timer = 0
        self._running = False
        self._again = False
        self._closed = False

        self.dialog = Adw.Dialog(title=_("Export"), content_width=980, content_height=700)
        frame = Adw.ToolbarView()
        frame.add_top_bar(Adw.HeaderBar())
        body = Gtk.Box()

        self.pages = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START, column_spacing=14,
                                 row_spacing=14, max_children_per_line=4, margin_top=14, margin_bottom=14,
                                 margin_start=14, margin_end=14, homogeneous=True)
        self.status = selectable(Gtk.Label(label=_("Preparing the preview…"), margin_top=20))
        self.status.add_css_class("dim")
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        left.append(self.status)
        left.append(self.pages)
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=left)
        scroll.add_css_class("pg-desk")
        body.append(scroll)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14, margin_bottom=14,
                       margin_start=16, margin_end=16)
        side.set_size_request(300, -1)
        side.set_hexpand(False)
        side.append(segmented([("filled", _("Filled in"), ""), ("blank", _("Blank to write on"), "")], self.mode, self.set_mode))

        lh = view.canvas.lh
        wanted = [("template", _("Header, footer and logo"), lh is not None and any(e["kind"] != "number" for e in lh.elements)),
                  ("numbers", _("Page numbers"), view.canvas.has_numbers()),
                  ("photos", _("Photos"), any(p["role"] == "photo" for p in doc.pictures)),
                  ("signatures", _("Signatures"), any(p["role"] == "signature" for p in doc.pictures)
                   or any(any(getattr(b, "drawings", [])) or any(i.get("drawing") for i in getattr(b, "items", []))
                          for b in doc.blocks())),
                  ("marks", _("Hole, staple and fold marks"), lh is not None and bool(lh.binding or lh.staple or lh.fold)),
                  ("outlines", _("Lines around text shapes"), any(v.get("frames") for v in doc.layout.pages.values()))]
        starting = {"marks": bool(lh and (lh.print_binding or lh.print_fold)),
                    "outlines": any(f["outline"] for v in doc.layout.pages.values() for f in v.get("frames", []))}
        present = [(key, label) for key, label, there in wanted if there]
        if present:
            head = selectable(Gtk.Label(label=_("Include"), xalign=0, margin_top=6))
            head.add_css_class("heading")
            side.append(head)
        for key, label in present:
            row = Gtk.Box(spacing=12)
            row.append(selectable(Gtk.Label(label=label, xalign=0, hexpand=True, wrap=True)))
            switch = Gtk.Switch(active=starting.get(key, True), valign=Gtk.Align.CENTER)
            switch.update_property([Gtk.AccessibleProperty.LABEL], [label])
            switch.connect("notify::active", lambda w, _p, key=key: self.set_option(key, w.get_active()))
            self.switches[key] = switch
            row.append(switch)
            side.append(row)
        if any(b.type in ("field", "table") for b in doc.blocks()):
            row = Gtk.Box(spacing=12, margin_top=6)
            row.append(selectable(Gtk.Label(label=_("PDF that can be filled in on a computer"), xalign=0, hexpand=True, wrap=True)))
            switch = Gtk.Switch(active=False, valign=Gtk.Align.CENTER)
            switch.update_property([Gtk.AccessibleProperty.LABEL], [_("Fillable PDF")])
            switch.connect("notify::active", lambda w, _p: setattr(self.options, "fillable", w.get_active()))
            self.switches["fillable"] = switch
            row.append(switch)
            side.append(row)
        hint = selectable(Gtk.Label(label=_("Untick a page under the preview to leave it out."), xalign=0, wrap=True, margin_top=6))
        hint.add_css_class("tiny")
        hint.add_css_class("dim")
        side.append(hint)
        side.append(Gtk.Box(vexpand=True))

        self.save_button = self._button(_("Save as PDF…"), "picture_as_pdf", "filled", self.choose_file)
        self.print_button = self._button(_("Print…"), "print", "tonal", self.print)
        side.append(self.save_button)
        side.append(self.print_button)
        body.append(side)
        frame.set_content(body)
        self.dialog.set_child(frame)
        self.dialog.connect("closed", lambda *_: setattr(self, "_closed", True))
        self._render()

    def _button(self, label: str, ic: str, style: str, action) -> Gtk.Button:
        b = Gtk.Button()
        inner = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        inner.append(icon(ic))
        inner.append(Gtk.Label(label=label))
        b.set_child(inner)
        b.add_css_class(style)
        b.connect("clicked", lambda *_: action())
        return b

    def present(self, parent: Gtk.Widget) -> None:
        self.dialog.present(parent)

    def close(self) -> None:
        self.dialog.close()

    # ------------------------------------------------------------ choices
    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._busy()
        self._soon()

    def set_option(self, key: str, value: bool) -> None:
        setattr(self.options, key, value)
        self._busy()
        self._soon()

    def _busy(self) -> None:
        """The page ticks belong to the preview being replaced: wait for the new one."""
        self.save_button.set_sensitive(False)
        self.print_button.set_sensitive(False)

    def chosen(self) -> ExportOptions:
        """The options for the real export: the switches plus the ticked pages."""
        ticked = tuple(n for n, check in sorted(self.included.items()) if n <= self.page_count and check.get_active())
        everything = len(ticked) == self.page_count
        return ExportOptions(**{**self.options.__dict__, "pages": None if everything else ticked})

    def _update_buttons(self) -> None:
        any_page = self.page_count == 0 or self.chosen().pages != ()
        self.save_button.set_sensitive(any_page)
        self.print_button.set_sensitive(any_page)

    # ------------------------------------------------------------ preview
    def _soon(self) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(150, self._render)

    def _render(self) -> bool:
        self._timer = 0
        if self._closed:
            return False
        if self._running:
            self._again = True
            return False
        self._running = True
        render_async(self.view.app.library.path, self.view.session.doc.to_dict(), self.mode, self._done, RASTER,
                     options=ExportOptions(**{**self.options.__dict__, "fillable": False}))
        return False

    def _done(self, _pdf, pages, error) -> None:
        self._running = False
        if self._closed:
            return
        self.renders += 1
        self.status.set_visible(bool(error))
        if error:
            self.status.set_label(_("Preview unavailable: {error}").format(error=error))
        else:
            self._show(pages)
        if self._again:
            self._again = False
            self._render()

    def _show(self, pages) -> None:
        unticked = {n for n, check in self.included.items() if not check.get_active()}
        while (child := self.pages.get_first_child()) is not None:
            self.pages.remove(child)
        self.included = {}
        self.page_count = len(pages)
        for n, p in enumerate(pages, 1):
            texture = Gdk.MemoryTexture.new(p.width, p.height, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                            GLib.Bytes.new(p.data), p.stride)
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
            picture = Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True)
            picture.set_size_request(THUMB, round(THUMB * p.height / p.width))
            picture.add_css_class("paper")
            picture.update_property([Gtk.AccessibleProperty.LABEL], [_("Page {n} preview").format(n=n)])
            column.append(picture)
            check = Gtk.CheckButton(label=_("Page {n}").format(n=n), active=n not in unticked, halign=Gtk.Align.CENTER)
            check.connect("toggled", lambda *_: self._update_buttons())
            self.included[n] = check
            column.append(check)
            self.pages.append(column)
        self._update_buttons()

    # ------------------------------------------------------------ out
    def choose_file(self) -> None:
        title = self.view.session.doc.title
        safe = "".join(ch for ch in title if ch not in '/\\:*?"<>|').strip() or "document"
        dialog = Gtk.FileDialog(title=_("Save as PDF"))
        dialog.set_initial_name(f"{safe}{'' if self.mode == 'filled' else ' (blank)'}.pdf")
        wanted = Gtk.FileFilter(name=_("PDF documents"))
        wanted.add_mime_type("application/pdf")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(wanted)
        dialog.set_filters(filters)

        def done(d, result) -> None:
            try:
                path = local_path(d.save_finish(result), self.view)
            except GLib.Error:
                return
            if path is None:
                return
            self.save(Path(path))

        dialog.save(self.view.get_root(), None, done)

    def save(self, path: Path) -> None:
        self.view.save_pdf(path, self.mode, self.chosen())
        self.close()

    def print(self) -> None:
        mode, options = self.mode, self.chosen()
        self.close()
        self.view.print_doc(mode, options=options)
