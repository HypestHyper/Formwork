"""The Home screen, also what File opens: Office's backstage.

Left: the File menu (Home, New, Open, Info, Save a copy, Print, Close, settings). Right: the chosen page:
Home = New tiles and recent files; New = every way to start; Open = everything in the library, searchable;
Info = facts about the open document or PDF.
"""

from __future__ import annotations

import time

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..index.fts import KIND_DOCUMENT, KIND_SCAN  # noqa: E402
from ..core import templates as t  # noqa: E402
from .icons import icon  # noqa: E402
from .selectable import selectable  # noqa: E402
from .thumbnail import thumbnail  # noqa: E402
from ..i18n import _, ngettext
from .printing import ORIENTATIONS

RECENT = 12
TEMPLATES = 4


def _when(ts: float) -> str:
    return time.strftime("%d %b %Y, %H:%M", time.localtime(ts))


def _tile(title: str, picture: Gtk.Widget, fn, tip: str = "") -> Gtk.Button:
    b = Gtk.Button(tooltip_text=tip or title)
    b.add_css_class("home-tile")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    frame = Gtk.CenterBox()
    frame.add_css_class("home-sheet")
    frame.set_size_request(112, 150)
    frame.set_center_widget(picture)
    box.append(frame)
    lab = Gtk.Label(label=title, wrap=True, max_width_chars=14, justify=Gtk.Justification.CENTER)
    lab.add_css_class("tiny")
    box.append(lab)
    b.set_child(box)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tip or title])
    last = [0]

    def clicked(_b) -> None:
        now = GLib.get_monotonic_time()
        if now - last[0] > 500_000:  # a double or triple click starts one document, not three
            last[0] = now
            fn()

    b.connect("clicked", clicked)
    return b


def _heading(text: str) -> Gtk.Label:
    h = selectable(Gtk.Label(label=text, xalign=0))
    h.add_css_class("heading")
    return h


class HomePage(Gtk.Box):
    def __init__(self, win) -> None:
        super().__init__()
        self.win = win
        self.add_css_class("home")
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, k, *_: k == Gdk.KEY_Escape and bool(win.leave_home() or True))
        self.add_controller(keys)

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        nav.add_css_class("home-nav")
        self.back = self._nav(nav, _("Back"), "arrow_back", lambda: win.leave_home(), _("Back to the document (Escape)"))
        self.back.set_visible(False)
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120, hexpand=True)
        self.nav_buttons: dict[str, Gtk.Button] = {}
        for key, label, ic, tip in (("home", _("Home"), "home", _("Start: new and recent")),
                                    ("new", _("New"), "add", _("Start a document, from a template, a paper form or a PDF")),
                                    ("open", _("Open"), "folder_open", _("Everything in your library, and files on disk")),
                                    ("info", _("Info"), "info", _("About the open document"))):
            self.nav_buttons[key] = self._nav(nav, label, ic, lambda k=key: self.show(k), tip)
        self.doc_items = [
            self._nav(nav, _("Save a copy"), "save_as", self._save_copy, _("Save as PDF, Excel or a file to share (Ctrl+P)")),
            self._nav(nav, _("Print"), "print", self._print, _("Print (Ctrl+P)")),
            self._nav(nav, _("Close"), "close", self._close, _("Close the open document (Ctrl+W)")),
        ]
        nav.append(Gtk.Box(vexpand=True))
        self._nav(nav, _("Import paper form…"), "document_scanner", win.choose_form_picture,
                  _("Turn a photo or scan of a paper form into one you can fill (Ctrl+I)"))
        self._nav(nav, _("Print big…"), "open_with", win.show_poster, _("Print a picture at real size over several sheets"))
        self._nav(nav, _("Backups"), "history", win.show_backups)
        self._nav(nav, _("Options"), "settings", lambda: win.app.activate_action("preferences", None), _("Preferences"))
        self._nav(nav, _("Keyboard shortcuts"), "keyboard", lambda: win.app.activate_action("shortcuts", None))
        self._nav(nav, _("About"), "info", lambda: win.app.activate_action("about", None))
        self.append(nav)

        # Home: New tiles + Recent
        body = self._page("home", _("Home"))
        body.append(_heading(_("New")))
        self.tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False, column_spacing=12,
                                 row_spacing=12, max_children_per_line=12, valign=Gtk.Align.START)
        body.append(self.tiles)
        body.append(_heading(_("Recent")))
        self.recent = self._list(_("Nothing yet. Documents you make or open show up here."))
        body.append(self.recent)

        # New: everything you can start from
        body = self._page("new", _("New"))
        self.all_tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False, column_spacing=12,
                                     row_spacing=12, max_children_per_line=12, valign=Gtk.Align.START)
        body.append(self.all_tiles)

        # Open: the library, searchable, plus files on disk
        body = self._page("open", _("Open"))
        self.open_search = Gtk.SearchEntry(placeholder_text=_("Search by name"), hexpand=True)
        self.open_search.connect("search-changed", lambda *_: self._fill_open())
        body.append(self.open_search)
        top = Gtk.Box(spacing=8)
        self.open_kind = Gtk.DropDown.new_from_strings([_("Everything"), _("Documents"), _("PDFs & scans")])
        self.open_kind.connect("notify::selected", lambda *_: self._fill_open())
        top.append(self.open_kind)
        browse = Gtk.Button(label=_("Browse…"), tooltip_text=_("Open a PDF or a picture from disk (Ctrl+O)"))
        browse.add_css_class("suggested-action")
        browse.connect("clicked", lambda *_: win.choose_open_file())
        top.append(browse)
        body.append(top)
        self.open_list = self._list(_("Nothing found."))
        body.append(self.open_list)
        more = Gtk.Button(halign=Gtk.Align.START)
        more.set_child(Gtk.Label(label=_("Saved blocks, templates and folders are in the library panel (F8)"), wrap=True, xalign=0))
        more.add_css_class("flat")
        more.connect("clicked", lambda *_: (win.leave_home(), win.app.activate_action("toggle-sidebar", None)))
        body.append(more)

        # Info: the open document or PDF
        body = self._page("info", _("Info"))
        self.info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.append(self.info_box)
        self.append(self.pages)

    def _page(self, key: str, title: str) -> Gtk.Box:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=28, margin_bottom=28,
                       margin_start=36, margin_end=36, hexpand=True)
        head = selectable(Gtk.Label(label=title, xalign=0))
        head.add_css_class("display")
        body.append(head)
        self.pages.add_named(Gtk.ScrolledWindow(child=body, hexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), key)
        return body

    def _list(self, empty: str) -> Gtk.ListBox:
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("home-recent")
        lb.connect("row-activated", lambda _l, row: row.opener(row.ref))
        none = selectable(Gtk.Label(label=empty, xalign=0))
        none.add_css_class("dim")
        lb.set_placeholder(none)
        return lb

    def _nav(self, nav: Gtk.Box, label: str, ic: str, fn, tip: str = "") -> Gtk.Button:
        b = Gtk.Button(tooltip_text=tip or label)
        inner = Gtk.Box(spacing=10)
        inner.append(icon(ic))
        inner.append(Gtk.Label(label=label, xalign=0))
        b.set_child(inner)
        b.add_css_class("home-nav-item")
        b.connect("clicked", lambda *_: fn())
        nav.append(b)
        return b

    def show(self, key: str) -> None:
        self.pages.set_visible_child_name(key)
        for k, b in self.nav_buttons.items():
            (b.add_css_class if k == key else b.remove_css_class)("chosen")
        if key == "open":
            self._fill_open()
            self.open_search.grab_focus()
        elif key == "info":
            self._fill_info()

    # ------------------------------------------------------------ the open document
    def _save_copy(self) -> None:
        win = self.win
        if win.pdf_view is not None:
            win.leave_home()
            win.pdf_view.save_dialog()
        elif win.view is not None:
            win.leave_home()
            win.view.show_export()

    def _print(self) -> None:
        self.win.leave_home()
        self.win.app.activate_action("print", None)

    def _close(self) -> None:
        self.win.close_document()
        self.refresh()

    def _fill_info(self) -> None:
        box, win = self.info_box, self.win
        while (c := box.get_first_child()) is not None:
            box.remove(c)
        facts: list[tuple[str, str]] = []
        if win.view is not None:
            v, doc = win.view, win.view.session.doc
            layout = doc.layout
            facts = [(_("Title"), doc.title or _("Untitled")), (_("Kind"), _("Document")),
                     (_("Pages"), v.page_label.get_label().rpartition(" of ")[2] or "1"),
                     (_("Words"), v.words_label.get_label().split(" ")[0] or "0"),
                     (_("Paper"), f"{layout.page_size}, {ORIENTATIONS.get(layout.orientation, layout.orientation)}"),
                     (_("Language"), doc.locale), (_("Tags"), ", ".join(doc.meta.get("tags", [])) or _("None"))]
            actions = [(_("Version history"), "history", lambda: (win.leave_home(), v.history_btn.emit("clicked"))),
                       (_("Page setup"), "tune", lambda: (win.leave_home(), v.ribbon.show_tab("layout")))]
        elif win.pdf_view is not None:
            pv = win.pdf_view
            facts = [(_("Title"), pv.scan.title), (_("Kind"), "PDF"), (_("Pages"), str(len(pv.edits.pages))),
                     (_("Comments and marks"), str(len(pv.comments()))), (_("Added"), _when(pv.scan.created))]
            actions = [(_("Comments"), "chat", lambda: (win.leave_home(), pv.show_side("comments"))),
                       (_("Text of the PDF"), "description", lambda: win.open_scan_text(pv.scan.id))]
        if not facts:
            none = selectable(Gtk.Label(label=_("Open a document or a PDF to see its details here."), xalign=0, wrap=True))
            none.add_css_class("dim")
            box.append(none)
            return
        grid = Gtk.Grid(column_spacing=24, row_spacing=8)
        for i, (k, val) in enumerate(facts):
            key = selectable(Gtk.Label(label=k, xalign=0))
            key.add_css_class("dim")
            grid.attach(key, 0, i, 1, 1)
            grid.attach(selectable(Gtk.Label(label=val, xalign=0, wrap=True)), 1, i, 1, 1)
        box.append(grid)
        row = Gtk.Box(spacing=8, margin_top=8)
        for label, ic, fn in actions:
            b = Gtk.Button(tooltip_text=label)
            inner = Gtk.Box(spacing=8)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=label))
            b.set_child(inner)
            b.connect("clicked", lambda *_, f=fn: f())
            row.append(b)
        box.append(row)

    # ------------------------------------------------------------ filling
    def _rows(self, lb: Gtk.ListBox, items) -> None:
        lb.remove_all()
        for when, ic, title, ref, opener, about in items:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=12)
            box.add_css_class("home-recent-row")
            box.append(icon(ic))
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
            col.append(Gtk.Label(label=title or _("Untitled"), xalign=0, ellipsize=3))
            what = Gtk.Label(label=about, xalign=0, ellipsize=3)  # tells apart two items with the same name
            what.add_css_class("dim")
            what.add_css_class("tiny")
            col.append(what)
            box.append(col)
            stamp = Gtk.Label(label=_when(when), xalign=1)
            stamp.add_css_class("dim")
            stamp.add_css_class("tiny")
            box.append(stamp)
            row.set_child(box)
            row.ref, row.opener = ref, opener
            lb.append(row)

    def _items(self, kind: int = 0) -> list:
        win, lib = self.win, self.win.app.library
        items = []
        filed = lib.filing()
        folders = {**dict(lib.list_folders(KIND_DOCUMENT)), **dict(lib.list_folders(KIND_SCAN))}

        def about(what: str, ident: str) -> str:
            where = folders.get(filed.get(ident, ""))
            return _("{what}, folder {where}").format(what=what, where=where) if where else what

        if kind in (0, 1):
            items += [(i.updated, "description", i.title, i.id, win.open_document, about(_("Document"), i.id))
                      for i in lib.list_documents()]
        if kind in (0, 2):
            items += [(sc.created, "picture_as_pdf" if sc.edits else "document_scanner", sc.title, sc.id, win.open_scan,
                       about((ngettext("PDF, {n} page", "PDF, {n} pages", sc.pages) if sc.edits else
                              ngettext("Scan, {n} page", "Scan, {n} pages", sc.pages)).format(n=sc.pages), sc.id))
                      for sc in lib.list_scans(with_text=False) if sc.edits or kind == 2]
        return sorted(items, key=lambda x: x[0], reverse=True)

    def _fill_open(self) -> None:
        query = self.open_search.get_text().strip().casefold()
        items = [it for it in self._items(self.open_kind.get_selected()) if query in (it[2] or "").casefold()]
        self._rows(self.open_list, items)

    def _new_tiles(self, box: Gtk.FlowBox, limit: int | None) -> None:
        win, lib = self.win, self.win.app.library
        box.remove_all()
        box.append(_tile(_("Blank document"), Gtk.Box(), win.new_document, _("New blank document (Ctrl+N)")))
        box.append(_tile(_("Paper form"), icon("document_scanner", "big"), win.choose_form_picture,
                         _("Turn a photo or scan of a paper form into one you can fill (Ctrl+I)")))
        box.append(_tile(_("Open a PDF"), icon("picture_as_pdf", "big"), win.choose_open_file,
                         _("Open a PDF to fill, sign, mark up or rearrange its pages")))
        mine = lib.list_letterheads()
        have = {lh.id for lh in mine}
        shown = [(lh, lh.id, _("New document on “{name}”").format(name=lh.name), lib.get_asset) for lh in mine]
        shown += [(t.builtin(key, _), t.PREFIX + key, _(about), None) for key, (_n, about, _f) in t.BUILTIN.items()
                  if t.PREFIX + key not in have]
        for lh, ref, tip, assets in shown[:limit]:
            box.append(_tile(lh.name or _("Untitled"), thumbnail(lh, 96, assets), lambda ref=ref: win.new_from_template(ref), tip))
        if limit is not None and len(shown) > limit:
            box.append(_tile(_("More templates"), icon("space_dashboard", "big"), lambda: self.show("new"),
                             _("All {shown} templates").format(shown=len(shown))))

    def refresh(self) -> None:
        win = self.win
        has_tabs = win.tabs.get_n_pages() > 0
        self.back.set_visible(has_tabs)
        for b in self.doc_items:
            b.set_visible(win.view is not None or win.pdf_view is not None)
        self.nav_buttons["info"].set_visible(win.view is not None or win.pdf_view is not None)
        self._new_tiles(self.tiles, TEMPLATES)
        self._new_tiles(self.all_tiles, None)
        self._rows(self.recent, self._items()[:RECENT])
        self.show(self.pages.get_visible_child_name() or "home")
