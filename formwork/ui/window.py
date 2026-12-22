"""Main window: library sidebar (with search) + content area."""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from ..core import events  # noqa: E402
from ..core import templates as t  # noqa: E402
from ..core.model import Document, Letterhead, Page  # noqa: E402
from ..core.library import Scan  # noqa: E402
from ..core.session import BlockSession, EditSession  # noqa: E402
from ..ocr import SCAN_MIMES, OcrError, language, ocr_document  # noqa: E402
from . import prefs  # noqa: E402
from .resize import resizable  # noqa: E402
from .discard import discard_later, widgets_of  # noqa: E402
from .files import show_in_folder, shown  # noqa: E402
from ..index.fts import KIND_BLOCK, KIND_DOCUMENT, KIND_LETTERHEAD, KIND_SCAN  # noqa: E402
from .home import HomePage  # noqa: E402
from .icons import button, icon  # noqa: E402
from . import dialogs  # noqa: E402
from . import clipboard  # noqa: E402
from .sidebar import Sidebar  # noqa: E402
from .discard import discard_later, widgets_of
from .editor.view import EditorView  # noqa: E402
from .page.paste import handle_ctrl_v  # noqa: E402
from .templateeditor import TemplateEditor  # noqa: E402
from .poster import PosterDialog  # noqa: E402
from .tools import BackupDialog  # noqa: E402
from ..core.library import clean_tags  # noqa: E402
from ..paths import data_dir  # noqa: E402
from .thumbnail import thumbnail  # noqa: E402
from .scanview import ScanView  # noqa: E402
from .pdfeditor import PdfEditor, open_as_pdf  # noqa: E402
from .pdfview import page_texts as open_pdf_text  # noqa: E402
from .util import snippet_markup  # noqa: E402
from .selectable import selectable, selectable_tree
from ..i18n import _, ngettext

MAX_SCAN_BYTES = 60_000_000
TABS = [  # key, label, icon, empty-state text
    ("documents", _("Documents"), "description", _("No documents yet.\nCreate one with the + button.")),
    ("blocks", _("Blocks"), "widgets", _("No saved blocks yet.\nMake one with “New block”, or save one\nfrom a document with the bookmark button.")),
    ("letterheads", _("Templates"), "space_dashboard", _("No templates yet.")),
    ("scans", _("PDFs & scans"), "picture_as_pdf", _("No PDFs or scans yet.\nOpen a PDF (Ctrl+O), or import a scanned page to make it searchable.")),
]
KIND_ICON = {KIND_DOCUMENT: "description", KIND_BLOCK: "widgets", KIND_LETTERHEAD: "space_dashboard", KIND_SCAN: "document_scanner"}
KIND_LABEL = {KIND_DOCUMENT: _("Documents"), KIND_BLOCK: _("Blocks"), KIND_LETTERHEAD: _("Templates"), KIND_SCAN: _("PDFs & scans")}


def _row(icon_name: str, title: str, subtitle: str = "", markup: bool = False) -> Gtk.ListBoxRow:
    box = Gtk.Box(spacing=12)
    box.add_css_class("item-row")
    tile = Gtk.CenterBox(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)  # centres the glyph without expanding
    tile.add_css_class("item-tile")
    tile.set_center_widget(icon(icon_name, "icon-in-tile"))
    tile.set_size_request(40, 40)
    box.append(tile)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
    t = Gtk.Label(label=title or _("Untitled"), xalign=0, ellipsize=3)
    t.add_css_class("body")
    text.append(t)
    if subtitle:
        s = Gtk.Label(xalign=0, ellipsize=3, use_markup=markup)
        s.set_markup(subtitle) if markup else s.set_label(subtitle)
        s.add_css_class("hit" if markup else "tiny")
        if not markup:
            s.add_css_class("dim")
        text.append(s)
    box.append(text)
    row = Gtk.ListBoxRow()
    row.set_child(box)
    row.title = title or _("Untitled")
    return row


def _template_row(lh, about: str, load_asset=None) -> Gtk.ListBoxRow:
    box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6)
    box.append(thumbnail(lh, load_asset=load_asset))
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER, hexpand=True)
    name = Gtk.Label(label=lh.name or _("Untitled"), xalign=0, wrap=True)
    name.add_css_class("body")
    text.append(name)
    sub = Gtk.Label(label=about, xalign=0, wrap=True)
    sub.add_css_class("tiny")
    sub.add_css_class("dim")
    text.append(sub)
    box.append(text)
    row = Gtk.ListBoxRow()
    row.set_child(box)
    row.title = lh.name or _("Untitled")
    return row


def _empty_label(text: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text, justify=Gtk.Justification.CENTER, wrap=True, margin_top=32, margin_start=16, margin_end=16)
    lbl.add_css_class("dim")
    return selectable(lbl)


def _fresh_edits(src: str, sizes: list, data: bytes) -> PdfEdits:
    """A new PDF's edit list, with the bookmarks the file already has."""
    from ..core.pdfedits import PdfEdits
    from ..render.pdfout import outline_of

    edits = PdfEdits.for_source(src, sizes)
    for n, title in outline_of(data):
        if n < len(edits.pages):
            edits.add_bookmark(n, title)
    return edits


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app) -> None:
        super().__init__(application=app, title=_("Formwork"), default_width=1100, default_height=720)
        self.app = app
        self._restoring = True  # don't rewrite the saved tab list while reopening it
        self.kind_filter: str | None = None
        self._tab = "documents"
        self._ready = False

        # OverlaySplitView: the library can be hidden (F8), and in a narrow window it slides over the document.
        self.split = Adw.OverlaySplitView(min_sidebar_width=300, max_sidebar_width=380, sidebar_width_fraction=0.3)
        panel, self.set_sidebar_width = resizable(self.split, self._build_sidebar(), False, 240, 620,
                                                  _int(app.settings.sidebar_width), self._remember_sidebar_width)
        self.split.set_sidebar(panel)
        self.split.set_content(self._build_content())
        # on the window, so Ctrl+V works on the page even when no text box has the cursor
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_paste_key)
        self.add_controller(keys)
        self.toasts = Adw.ToastOverlay(child=self.split)
        self.set_content(self.toasts)
        self.connect("close-request", self._on_close)
        bus = app.library.bus
        self._unsubs = [
            bus.subscribe(events.DOCUMENT_SAVED, self._on_saved),
            bus.subscribe(events.LETTERHEAD_SAVED, self._on_template_saved),
            *(bus.subscribe(ev, self._on_library_changed) for ev in (
                events.BLOCK_SAVED, events.BLOCK_DELETED, events.LETTERHEAD_SAVED, events.LETTERHEAD_DELETED,
                events.SCAN_SAVED, events.SCAN_DELETED)),
        ]

        self.fit_min_width()
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 760sp"))
        bp.add_setter(self.split, "collapsed", True)
        bp.add_setter(self.split, "show-sidebar", False)  # narrow: the document first, the library on demand
        self.add_breakpoint(bp)

        self._ready = True
        self.refresh()
        if app.settings.sidebar_hidden != "0":  # like Office: the document gets the window; the library is on File
            self.split.set_show_sidebar(False)
        self.split.connect("notify::show-sidebar", lambda *_: self._sync_sidebar_button())
        self._sync_sidebar_button()
        self._restore_tabs()

    # ------------------------------------------------------------ the open document(s)
    @property
    def view(self) -> EditorView | None:
        """The editor in the selected tab (None when there are no tabs, or the tab shows a scan)."""
        page = self.tabs.get_selected_page()
        child = page.get_child() if page else None
        return child if isinstance(child, EditorView) else None

    @property
    def scan_view(self) -> ScanView | None:
        page = self.tabs.get_selected_page()
        child = page.get_child() if page else None
        return child if isinstance(child, ScanView) else None

    @property
    def pdf_view(self) -> PdfEditor | None:
        page = self.tabs.get_selected_page()
        child = page.get_child() if page else None
        return child if isinstance(child, PdfEditor) else None

    @property
    def current_doc(self) -> Document | None:
        v = self.view
        return v.session.doc if v else None

    def _pages(self) -> list[Adw.TabPage]:
        return [self.tabs.get_nth_page(i) for i in range(self.tabs.get_n_pages())]

    def _find_tab(self, kind: str, ident: str) -> Adw.TabPage | None:
        for page in self._pages():
            child = page.get_child()
            if kind == "doc" and isinstance(child, EditorView) and not child.is_block and child.session.doc.id == ident:
                return page
            if kind == "block" and isinstance(child, EditorView) and child.is_block and child.session.saved_id == ident:
                return page
            if kind == "scan" and isinstance(child, ScanView) and child.scan.id == ident:
                return page
            if kind == "pdf" and isinstance(child, PdfEditor) and child.scan.id == ident:
                return page
            if kind == "template" and isinstance(child, TemplateEditor) and child.lh.id == ident:
                return page
        return None

    # ------------------------------------------------------------ sidebar
    def _build_sidebar(self) -> Gtk.Widget:
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_title=False, show_end_title_buttons=False)  # window buttons live on the content side
        title = Gtk.Label(label=_("Library"), margin_start=10)
        title.add_css_class("app-title")
        header.pack_start(title)
        new = button(None, "add", "flat", tooltip=_("New document (Ctrl+N)"))
        new.set_action_name("app.new-document")
        header.pack_end(new)
        view.add_top_bar(header)

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=12, margin_end=12, margin_bottom=12)
        self.search = Gtk.SearchEntry(placeholder_text=_("Search documents and blocks"))
        self.search.connect("search-changed", lambda *_: self.refresh())
        col.append(self.search)

        self.chips = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        wraps = hasattr(Adw, "WrapBox")  # chips wrap in a narrow library panel (Libadwaita 1.7+), else scroll
        chip_row = Adw.WrapBox(child_spacing=6, line_spacing=6) if wraps else Gtk.Box(spacing=6)
        first_chip = None
        for key, label in (("", _("All")), *KIND_LABEL.items()):
            chip = Gtk.ToggleButton(label=label)
            chip.add_css_class("filter")
            if first_chip is None:
                first_chip, _unused = chip, chip.set_active(True)
            else:
                chip.set_group(first_chip)
            chip.connect("toggled", self._on_chip, key)
            chip_row.append(chip)
        self.chips.set_child(chip_row if wraps else Gtk.ScrolledWindow(
            child=chip_row, vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC))
        col.append(self.chips)

        bar = Gtk.Box(spacing=2)  # not homogeneous: the active tab shows its name, the others stay icon-sized
        bar.add_css_class("tabbar")
        self.tab_buttons: dict[str, Gtk.ToggleButton] = {}
        first = None
        for key, label, ic, _empty in TABS:
            b = Gtk.ToggleButton(tooltip_text=label, hexpand=True)
            inner = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            inner.append(icon(ic))
            text = Gtk.Label(label=label, visible=False)
            inner.append(text)
            b.set_child(inner)
            b.tab_label = text
            b.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", self._on_tab, key)
            self.tab_buttons[key] = b
            bar.append(b)
        first.set_active(True)
        col.append(bar)

        self.tag_filter = ""
        self.tag_chips = Gtk.Box(spacing=6)
        self.tag_bar = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                    child=Gtk.ScrolledWindow(child=self.tag_chips, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                                             propagate_natural_height=True))
        col.append(self.tag_bar)

        self.new_lh = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        nl = button(_("New template"), "add", "tonal")
        nl.connect("clicked", lambda *_: self.edit_letterhead(None))
        self.new_lh.set_child(nl)
        col.append(self.new_lh)

        self.new_blk = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        nb = button(_("New block"), "add", "tonal")
        nb.connect("clicked", lambda *_: self.new_block())
        self.new_blk.set_child(nb)
        col.append(self.new_blk)

        self.scan_box = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        sb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        imp = button(_("Import scan or PDF…"), "upload_file", "tonal")
        imp.connect("clicked", lambda *_: self.choose_scans())
        sb.append(imp)
        form = button(_("Import form from picture…"), "document_scanner", "tonal",
                      tooltip=_("Turn a photo or PDF of a form into a document you can fill (Ctrl+I)"))
        form.set_action_name("app.import-form")
        sb.append(form)
        self.scan_status = Gtk.Box(spacing=8, visible=False)
        self.scan_status.append(Gtk.Spinner(spinning=True))
        self.scan_status_label = selectable(Gtk.Label(xalign=0, ellipsize=3, hexpand=True))
        self.scan_status_label.add_css_class("small")
        self.scan_status.append(self.scan_status_label)
        sb.append(self.scan_status)
        self.scan_box.set_child(sb)
        col.append(self.scan_box)

        self.lists: dict[str, Gtk.ListBox] = {}
        self.sidebar = Sidebar(self)
        self.list_stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        for key, _label, _icon, empty in TABS + [("results", "", "", _("No matches."))]:
            lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=True)
            lb.add_css_class("items")
            lb.set_placeholder(_empty_label(empty))
            lb.connect("row-activated", self._on_row)
            self.lists[key] = lb
            if key != "results":
                self.sidebar.attach(lb, key)
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=lb)
            self.list_stack.add_named(scroll, key)
        col.append(self.list_stack)

        pane = Gtk.Box()
        pane.add_css_class("pane")
        col.set_hexpand(True)
        pane.append(col)
        view.set_content(pane)
        return view

    def _on_tab(self, btn: Gtk.ToggleButton, key: str) -> None:
        btn.tab_label.set_visible(btn.get_active())  # the active tab names itself; the others are icons with tooltips
        if btn.get_active():
            self._tab = key
            if self._ready:
                self.tag_bar.set_reveal_child(key == "documents" and self.tag_chips.get_first_child() is not None)
                self.new_lh.set_reveal_child(key == "letterheads")
                self.new_blk.set_reveal_child(key == "blocks")
                self.scan_box.set_reveal_child(key == "scans")
                self.refresh()

    def fit_min_width(self) -> None:
        """With breakpoints Adwaita lets the window shrink to 360px, below what Home and the ribbon need (they'd be cut off)."""
        # shortcut: follows the Size preference, not the system text size; measure the content if that ever clips.
        from .style import SIZES
        self.set_size_request(round(530 * SIZES.get(self.app.settings.size, 1.0)), 294)

    def focus_search(self) -> None:
        self.split.set_show_sidebar(True)
        self.search.grab_focus()

    # ------------------------------------------------------------ content
    def _build_content(self) -> Gtk.Widget:
        view = Adw.ToolbarView()
        self.content_title = Adw.WindowTitle(title=_("Formwork"), subtitle="")
        # the open document's name (its own entry, to rename it right there) over the save state
        self.title_slot = Gtk.Box(halign=Gtk.Align.CENTER)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        head.add_css_class("doc-head")
        head.append(self.title_slot)
        head.append(self.content_title)
        header = Adw.HeaderBar(title_widget=head)
        self.sidebar_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self.sidebar_btn.add_css_class("circle")
        self.sidebar_btn.add_css_class("flat")
        self.sidebar_btn.set_action_name("app.toggle-sidebar")
        header.pack_start(self.sidebar_btn)
        view.add_top_bar(header)

        self.content_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        # Home (also what File opens): new from blank or a template, recent documents, the File menu.
        # The stack page keeps its old name, "empty": it is what shows when no document is open.
        self.home = HomePage(self)
        self.content_stack.add_named(self.home, "empty")

        self.tabs = Adw.TabView()
        # Ctrl+Home and Ctrl+End belong to the text being written, not to "first tab" and "last tab"
        self.tabs.remove_shortcuts(Adw.TabViewShortcuts.CONTROL_HOME | Adw.TabViewShortcuts.CONTROL_END
                                   | Adw.TabViewShortcuts.CONTROL_SHIFT_HOME | Adw.TabViewShortcuts.CONTROL_SHIFT_END)
        self.tabs.set_menu_model(self._tab_menu())
        self.tabs.connect("setup-menu", lambda _tv, page: setattr(self, "_menu_page", page))
        self.tabs.connect("close-page", self._on_close_page)
        self.tabs.connect("notify::selected-page", lambda *_: self._on_tab_selected())
        self.tabs.connect("notify::n-pages", lambda *_: self._sync_tabs())
        self.tabs.connect("page-reordered", lambda *_: self._remember_tabs())
        self.tab_bar = Adw.TabBar(view=self.tabs, autohide=False, expand_tabs=False)
        plus = button(None, "add", "flat", "small", tooltip=_("New document (Ctrl+T)"))
        plus.set_action_name("app.new-document")
        self.tab_bar.set_end_action_widget(plus)
        tabbed = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        tabbed.append(self.tab_bar)
        self.tabs.set_vexpand(True)
        tabbed.append(self.tabs)
        self.content_stack.add_named(tabbed, "tabs")

        pane = Gtk.Box()
        pane.add_css_class("pane")
        pane.add_css_class("content")
        self.content_stack.set_hexpand(True)
        pane.append(self.content_stack)
        view.set_content(pane)
        return view

    def open_document(self, doc_id: str, highlight: str = "") -> None:
        """Show the document in its tab, opening one if it isn't open yet."""
        page = self._find_tab("doc", doc_id)
        if page is None:
            doc = self.app.library.load_document(doc_id)
            session = EditSession(doc, library=self.app.library)
            holder: dict = {}
            view = EditorView(self.app, session, lambda t: self._on_title(holder["view"], t), self.toast,
                              lambda s: self._on_status(holder.get("view"), s))
            holder["view"] = view
            view.status = _("All changes saved")
            page = self.tabs.append(view)
            page.set_title(doc.title or _("Untitled"))
        self.tabs.set_selected_page(page)
        self._on_tab_selected()
        self._reveal_content()
        if highlight and self.view:
            self.view.highlight(highlight)
        self._remember_tabs()

    def close_document(self) -> None:
        """Flush and close the selected tab (an editor or a scan)."""
        page = self.tabs.get_selected_page()
        if page is not None:
            self.tabs.close_page(page)

    def close_all_tabs(self) -> None:
        for page in self._pages():
            self.tabs.close_page(page)

    def _on_close_page(self, tabs: Adw.TabView, page: Adw.TabPage) -> bool:
        child = page.get_child()
        child.close()  # flush pending edits before the widget goes away
        parts = widgets_of(child)  # listed now: GTK takes the tree apart as the tab goes
        tabs.close_page_finish(page, True)
        self._remember_tabs()
        discard_later(parts)
        return True

    def open_scan(self, scan_id: str) -> None:
        """A PDF opens in the PDF editor; a scanned picture shows its recognized text."""
        scan = self.app.library.load_scan(scan_id)
        try:
            mime = self.app.library.get_asset(scan.asset_id)[1]
        except KeyError:
            mime = ""
        if scan.edits or mime == "application/pdf":
            if self.open_pdf_editor(scan):
                return
        self.open_scan_text(scan_id)

    def open_scan_text(self, scan_id: str) -> None:
        page = self._find_tab("scan", scan_id)
        if page is None:
            scan = self.app.library.load_scan(scan_id)
            view = ScanView(self.app, scan, self.toast, self.delete_scan)
            page = self.tabs.append(view)
            page.set_title(scan.title)
        self.tabs.set_selected_page(page)
        self._on_tab_selected()
        self._reveal_content()

    def open_pdf_editor(self, scan: Scan) -> PdfEditor | None:
        from ..render.pdfout import normalize

        page = self._find_tab("pdf", scan.id)
        if page is None:
            if not scan.edits:  # first time: keep an upright copy to edit on (the original stays as it was)
                try:
                    name, _mime, data = self.app.library.get_asset(scan.asset_id)
                    fixed, sizes = normalize(data)
                except (KeyError, ValueError) as e:
                    self.toast(_("Can't open this PDF for editing: {e}").format(e=e))
                    return None
                except Exception as e:  # noqa: BLE001 - pypdf's errors for damaged files
                    self.toast(_("Can't read this PDF: {e}").format(e=e))
                    return None
                src = scan.asset_id if fixed is data else self.app.library.add_asset(name, "application/pdf", fixed)
                scan.edits = _fresh_edits(src, sizes, fixed).to_json()
                self.app.library.save_scan_edits(scan.id, scan.edits)
            view = PdfEditor(self.app, scan, self.toast, self.delete_scan)
            view.on_status = lambda text, v=view: self._on_status(v, text)
            page = self.tabs.append(view)
            page.set_title(scan.title)
            page.set_icon(Gio.ThemedIcon.new("x-office-document"))
        self.tabs.set_selected_page(page)
        self._on_tab_selected()
        self._reveal_content()
        return page.get_child()
    def delete_document(self, doc_id: str):
        title = next((i.title for i in self.app.library.list_documents() if i.id == doc_id), _("Untitled"))

        def go() -> None:
            page = self._find_tab("doc", doc_id)
            if page is not None:
                self.tabs.close_page(page)  # closing saves, so it has to happen before the delete
            self.app.library.delete_document(doc_id)
            self._remember_tabs()
            self.refresh()
            self.toast(_("Deleted “{title}”").format(title=title))

        return dialogs.confirm(self, _("Delete “{title}”?").format(title=title), _("The document is removed from the library. This can't be undone."),
                               _("Delete"), go)

    def _document_row(self, info) -> Gtk.ListBoxRow:
        row = _row("description", info.title, " · ".join([_ago(info.updated), *info.tags]))
        return row

    @property
    def template_view(self) -> TemplateEditor | None:
        page = self.tabs.get_selected_page()
        child = page.get_child() if page else None
        return child if isinstance(child, TemplateEditor) else None

    def close_template(self, editor: TemplateEditor) -> None:
        page = self.tabs.get_page(editor)
        if page is not None:
            self.tabs.close_page(page)

    def _on_template_saved(self, letterhead) -> None:
        """Open documents that use the template show the change at once."""
        for page in self._pages():
            child = page.get_child()
            if isinstance(child, EditorView) and child.session.doc.letterhead_id == letterhead.id:
                child.canvas.rebuild()
                child.preview.schedule()

    def delete_scan(self, scan) -> None:
        def go() -> None:
            for kind in ("scan", "pdf"):
                page = self._find_tab(kind, scan.id)
                if page is not None:
                    self.tabs.close_page(page)
            self.app.library.delete_scan(scan.id)

        dialogs.confirm(self, _("Delete “{title}”?").format(title=scan.title), _("The scan and its text are removed from the library."), _("Delete"), go)

    # ------------------------------------------------------------ tabs
    def _tab_menu(self) -> Gio.Menu:
        group = Gio.SimpleActionGroup()
        for name, fn in (("close", lambda: self._menu_page and self.tabs.close_page(self._menu_page)),
                         ("close-others", lambda: self._menu_page and self.tabs.close_other_pages(self._menu_page))):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_, fn=fn: fn())
            group.add_action(act)
        self.insert_action_group("tab", group)
        self._menu_page = None
        menu = Gio.Menu()
        menu.append(_("Close"), "tab.close")
        menu.append(_("Close other tabs"), "tab.close-others")
        return menu

    def _sync_tabs(self) -> None:
        if not self.tabs.get_n_pages():
            self.home.refresh()
        self.content_stack.set_visible_child_name("tabs" if self.tabs.get_n_pages() else "empty")
        if not self.tabs.get_n_pages():
            self._show_title_entry(None)
            self.content_title.set_title(_("Formwork"))
            self.content_title.set_subtitle("")

    def save_now(self) -> None:
        """Ctrl+S: everything saves by itself; say so, and save right away."""
        if self.view is not None:
            self.view.commit_typing()
            if self.view._try_save():
                self.toast(_("Saved. Formwork saves every change by itself."))

    def show_home(self) -> None:
        """File: the Home screen over the open documents (Back or Escape returns)."""
        if self.view is not None:
            self.view.commit_typing()
        self.home.refresh()
        self.home.show("home")
        self.content_stack.set_visible_child_name("empty")
        self._show_title_entry(None)
        self.content_title.set_title(_("Formwork"))
        self.content_title.set_subtitle("")

    def leave_home(self) -> None:
        if self.tabs.get_n_pages():
            self.content_stack.set_visible_child_name("tabs")
            self._on_tab_selected()

    def choose_open_file(self) -> None:
        """Open a file from disk: a PDF opens to fill, sign and mark up; a picture becomes a scan."""
        dialog = Gtk.FileDialog(title=_("Open a PDF or picture"))
        filt = Gtk.FileFilter(name=_("PDFs and pictures"))
        for m in SCAN_MIMES:
            filt.add_mime_type(m)
        dialog.set_default_filter(filt)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            path = dialogs.local_path(f, self) if f else None
            if path:
                self.open_file(path)

        dialog.open(self, None, done)

    def open_file(self, path: str) -> None:
        """Open a PDF (or a picture, made into a one-page PDF) in the PDF editor. It is kept in the library
        with its text, so it can be found again; a PDF without text is read with OCR in the background."""
        from pathlib import Path

        from ..render.pdfout import normalize

        name = Path(path).name
        try:
            data = Path(path).read_bytes()
            if len(data) > MAX_SCAN_BYTES:
                raise ValueError("That file is larger than 60 MB.")
            ctype, _uncertain = Gio.content_type_guess(name, data)
            mime = Gio.content_type_get_mime_type(ctype) if ctype else ""
            if mime != "application/pdf" and not mime.startswith("image/"):
                raise ValueError("Formwork opens PDFs and pictures.")
            pdf = open_as_pdf(data, mime)
            fixed, sizes = normalize(pdf)
        except OSError as e:
            self.toast(_("Can't open {name}: {strerror}").format(name=name, strerror=e.strerror))
            return
        except (ValueError, GLib.Error) as e:
            self.toast(_("Can't open {name}: {e}").format(name=name, e=e))
            return
        except Exception as e:  # noqa: BLE001 - pypdf's errors for damaged files
            self.toast(_("Can't read {name}: {e}").format(name=name, e=e))
            return
        lib = self.app.library
        original = lib.add_asset(name, mime, data)
        src = original if fixed is data else lib.add_asset(name, "application/pdf", fixed)
        text = "\n".join(open_pdf_text(fixed))
        scan = Scan(Path(name).stem or name, original, text, "", len(sizes), edits=_fresh_edits(src, sizes, fixed).to_json())
        lib.save_scan(scan)
        view = self.open_pdf_editor(scan)
        if view is not None and not text.strip() and self.app.ocr_backend.available():
            self._read_later(view, fixed)

    def _read_later(self, view: PdfEditor, pdf: bytes) -> None:
        """OCR a PDF that has no text, so search finds it; the editor stays usable meanwhile."""
        import threading

        backend = self.app.ocr_backend
        wanted, narrow = language.plan(self.app.settings.ocr_mode, self.app.settings.ocr_langs)

        def finish(outcome) -> None:
            if outcome is not None and outcome.text:
                view.scan.text, view.scan.langs = outcome.text, outcome.languages
                self.app.library.save_scan(view.scan)

        def work() -> None:
            try:
                outcome = ocr_document(pdf, "application/pdf", backend, wanted, narrow=narrow)
            except Exception:  # noqa: BLE001 - reading text is a bonus here; the PDF is already open
                outcome = None
            GLib.idle_add(lambda: (finish(outcome), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _show_title_entry(self, entry: Gtk.Widget | None) -> None:
        while (old := self.title_slot.get_first_child()) is not None:
            self.title_slot.remove(old)
        if entry is not None:
            if entry.get_parent() is not None:
                entry.get_parent().remove(entry)
            self.title_slot.append(entry)
            self.content_title.set_title("")
        self.title_slot.set_visible(entry is not None)

    def _on_tab_selected(self) -> None:
        self._sync_tabs()
        self._show_title_entry(self.view.title_entry if self.view is not None else
                               self.pdf_view.title_entry if self.pdf_view is not None else None)
        if self.view is not None:
            self._update_subtitle()
            self.content_title.set_subtitle(getattr(self.view, "status", ""))
            if self._ready and not self.view.is_block:
                self._select("documents", self.view.session.doc.id)
        elif self.template_view is not None:
            self.content_title.set_title(_("Template"))
            self.content_title.set_subtitle(self.template_view.status)
        elif self.pdf_view is not None:
            self.content_title.set_subtitle(self.pdf_view.status)
        elif self.scan_view is not None:
            s = self.scan_view.scan
            self.content_title.set_title(_("Scan"))
            self.content_title.set_subtitle(ngettext("{n} page", "{n} pages", s.pages).format(n=s.pages))
        self._remember_tabs()

    def next_tab(self, step: int) -> None:
        n = self.tabs.get_n_pages()
        page = self.tabs.get_selected_page()
        if n > 1 and page is not None:
            self.tabs.set_selected_page(self.tabs.get_nth_page((self.tabs.get_page_position(page) + step) % n))

    def _remember_tabs(self) -> None:
        if self._restoring:
            return
        ids = []
        for p in self._pages():
            child = p.get_child()
            if isinstance(child, EditorView) and not child.is_block:
                ids.append(child.session.doc.id)
            elif isinstance(child, PdfEditor):
                ids.append("pdf:" + child.scan.id)  # PDFs reopen too
        v = self.view if self.view and not self.view.is_block else None
        self.app.settings.open_docs = ",".join(ids)
        self.app.settings.active_doc = v.session.doc.id if v else ("pdf:" + self.pdf_view.scan.id if self.pdf_view else "")
        self.app.settings.save()

    def _restore_tabs(self) -> None:
        """Reopen the documents that were open last time (missing or unreadable ones are skipped)."""
        ids = [i for i in self.app.settings.open_docs.split(",") if i]
        active = self.app.settings.active_doc
        for doc_id in ids:
            try:
                if doc_id.startswith("pdf:"):
                    self.open_pdf_editor(self.app.library.load_scan(doc_id[4:]))
                else:
                    self.open_document(doc_id)
            except (KeyError, ValueError):
                continue
        kind, ref = ("pdf", active[4:]) if active.startswith("pdf:") else ("doc", active)
        if active and (page := self._find_tab(kind, ref)) is not None:
            self.tabs.set_selected_page(page)
        self._restoring = False
        self._sync_tabs()
        self._remember_tabs()

    # ------------------------------------------------------------ library panel
    def _remember_sidebar_width(self, width: int) -> None:
        self.app.settings.sidebar_width = str(width)
        self.app.settings.save()

    def toggle_sidebar(self) -> None:
        self.split.set_show_sidebar(not self.split.get_show_sidebar())
        if not self.split.get_collapsed():  # in a narrow window opening the library is momentary, not a preference
            self.app.settings.sidebar_hidden = "0" if self.split.get_show_sidebar() else "1"
            self.app.settings.save()

    def _reveal_content(self) -> None:
        """In a narrow window the library covers the document: get it out of the way."""
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def _sync_sidebar_button(self) -> None:
        shown = self.split.get_show_sidebar()
        self.sidebar_btn.set_child(icon("left_panel_close" if shown else "left_panel_open"))
        text = (_("Hide the library (F8)") if shown else _("Show the library (F8)"))
        self.sidebar_btn.set_tooltip_text(text)
        self.sidebar_btn.update_property([Gtk.AccessibleProperty.LABEL], [text])

    # ------------------------------------------------------------ picture -> editable form
    def show_backups(self) -> BackupDialog:
        dialog = BackupDialog(self.app, self, data_dir() / "backups")
        dialog.present()
        return dialog

    def edit_tags(self, doc_id: str) -> None:
        info = next((i for i in self.app.library.list_documents() if i.id == doc_id), None)
        if info is None:
            return

        def ok(text: str) -> None:
            self.set_tags(doc_id, text.split(","))

        dialogs.ask_text(self, _("Tags for “{title}”").format(title=info.title), ", ".join(info.tags), _("Save"), ok, _("e.g. water, 2027, archive"),
                         allow_empty=True)

    def set_tags(self, doc_id: str, tags: list[str]) -> None:
        page = self._find_tab("doc", doc_id)
        session = page.get_child().session if page else None
        doc = session.doc if session else self.app.library.load_document(doc_id)
        cleaned = list(clean_tags(tags))
        if cleaned:
            doc.meta["tags"] = cleaned
        else:
            doc.meta.pop("tags", None)
        if session:
            session.changed(None)
            session.save()
        else:
            self.app.library.save_document(doc)
        self.refresh()

    def show_poster(self) -> PosterDialog:
        dialog = PosterDialog(self.toast)
        dialog.present(self)
        return dialog

    def choose_form_picture(self) -> None:
        dlg = Gtk.FileDialog(title=_("Choose a picture or PDF of a form"))
        filt = Gtk.FileFilter(name=_("Pictures and PDFs"))
        for m in SCAN_MIMES:
            filt.add_mime_type(m)
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(filt)
        dlg.set_filters(store)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            path = dialogs.local_path(f, self)
            if path:
                self.ask_import_style(path)

        dlg.open(self, None, done)

    def ask_import_style(self, path: str) -> Adw.AlertDialog:
        from ..importer.pipeline import import_styles

        body = "\n".join(f"{s.label} {s.says}" for _n, s in reversed(list(import_styles.items())))
        dlg = Adw.AlertDialog(heading=_("How should it come in?"), body=body)
        dlg.set_extra_child(prefs.reading_language(self.app))
        for name, style in import_styles.items():
            dlg.add_response(name, style.label)
        dlg.set_response_appearance("exact", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("exact")
        dlg.set_close_response("close")
        dlg.connect("response", lambda _d, r: r in import_styles and self.import_form_file(path, r))
        selectable_tree(dlg)
        dlg.present(self)
        return dlg

    def import_form_file(self, path: str, style: str = "exact") -> None:
        """Turn a picture of a form into an editable document (in a worker thread), then open it."""
        import threading
        from pathlib import Path

        from ..importer import import_form

        backend = self.app.ocr_backend
        langs, narrow = language.plan(self.app.settings.ocr_mode, self.app.settings.ocr_langs)
        if not backend.available():
            self.toast(_("Tesseract isn't installed. Install the tesseract package to read pictures."))
            return
        name = Path(path).name
        progress = Adw.Toast(title=_("Reading the form…"), timeout=0)
        self.toasts.add_toast(progress)

        def say(text: str) -> None:
            GLib.idle_add(lambda: (progress.set_title(text + "…"), False)[1])

        def finish(data, mime, result, err) -> None:
            progress.dismiss()
            if err:
                self.toast(f"{name}: {err}")
                return
            lib = self.app.library
            asset = lib.add_asset(name, mime, data)
            scan = Scan(Path(name).stem or name, asset, result.text, langs, 1)
            lib.save_scan(scan)  # keep the original: searchable, and there to compare against
            result.document.meta["imported_from_scan"] = scan.id
            lib.save_document(result.document)
            self.search.set_text("")
            self.tab_buttons["documents"].set_active(True)
            self.open_document(result.document.id)
            self._show_import_notes(result)

        def work() -> None:
            data = mime = result = err = None
            try:
                data = Path(path).read_bytes()
                if len(data) > MAX_SCAN_BYTES:
                    raise OcrError("That file is larger than 60 MB.")
                ctype, _uncertain = Gio.content_type_guess(name, data)
                mime = Gio.content_type_get_mime_type(ctype) if ctype else ""
                if mime not in SCAN_MIMES:
                    raise OcrError("Use a picture (PNG, JPEG, TIFF, BMP, WebP) or a PDF.")
                result = import_form(data, mime, backend, langs, self.app.settings.locale, Path(name).stem, say, style, narrow)
            except OcrError as e:
                err = str(e)
            except OSError as e:
                err = e.strerror or _("can't read the file")
            except Exception as e:  # noqa: BLE001 - shown to the user
                err = _("unexpected error: {e}").format(e=e)
            GLib.idle_add(lambda: (finish(data, mime, result, err), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def _show_import_notes(self, result) -> None:
        dlg = Adw.AlertDialog(heading=_("Imported “{title}”").format(title=result.document.title),
                              body="\n".join(result.notes + [
                                  _("Reading is not perfect: check the text. Click the page, then “Original” in the "
                                    "tool bar to compare.")
                                  if any(b.type == "exact" for b in result.document.blocks()) else
                                  _("Check the text and tables, then print or export it.")]))
        dlg.add_response("ok", _("Start editing"))
        dlg.set_default_response("ok")
        selectable_tree(dlg)
        dlg.present(self)

    # ------------------------------------------------------------ scan import (OCR)
    def choose_scans(self) -> None:
        dlg = Gtk.FileDialog(title=_("Import scans"))
        filt = Gtk.FileFilter(name=_("Images and PDFs"))
        for m in SCAN_MIMES:
            filt.add_mime_type(m)
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(filt)
        dlg.set_filters(store)

        def done(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return
            paths = [dialogs.local_path(files.get_item(i), self) for i in range(files.get_n_items())]
            self.import_scans([p for p in paths if p])

        dlg.open_multiple(self, None, done)

    def import_scans(self, paths: list[str]) -> None:
        """Read each file with OCR in a worker thread; store results on the main thread."""
        import threading
        from pathlib import Path

        backend = self.app.ocr_backend
        wanted, narrow = language.plan(self.app.settings.ocr_mode, self.app.settings.ocr_langs)
        if not backend.available():
            self.toast(_("Tesseract isn't installed. Install the tesseract package to read scans."))
            return
        self.scan_status.set_visible(True)
        total = len(paths)

        def status(text: str) -> None:
            GLib.idle_add(lambda: (self.scan_status_label.set_label(text), False)[1])

        def finish(item) -> None:
            name, data, mime, outcome, err = item
            if err:
                self.toast(f"{name}: {err}")
            else:
                aid = self.app.library.add_asset(name, mime, data)
                scan = Scan(Path(name).stem or name, aid, outcome.text, outcome.languages, outcome.pages)
                self.app.library.save_scan(scan)
                self.toast(ngettext("Read “{title}” ({n} page)", "Read “{title}” ({n} pages)", outcome.pages).format(title=scan.title, n=outcome.pages)
                           + ("" if outcome.text else _(", but found no text")))

        def work() -> None:
            for n, path in enumerate(paths, 1):
                name = Path(path).name
                outcome = err = data = mime = None
                try:
                    data = Path(path).read_bytes()
                    if len(data) > MAX_SCAN_BYTES:
                        raise OcrError("That file is larger than 60 MB.")
                    ctype, _uncertain = Gio.content_type_guess(name, data)
                    mime = Gio.content_type_get_mime_type(ctype) if ctype else ""
                    outcome = ocr_document(
                        data, mime, backend, wanted, narrow=narrow,
                        progress=lambda d, t, n=n, name=name: status(_("{name} ({n}/{total}): page {d}/{t}").format(name=name, n=n, total=total, d=d, t=t)))
                except OcrError as e:
                    err = str(e)
                except OSError as e:
                    err = e.strerror or _("can't read the file")
                except Exception as e:  # noqa: BLE001
                    err = _("unexpected error: {e}").format(e=e)
                GLib.idle_add(lambda item=(name, data, mime, outcome, err): (finish(item), False)[1])
            GLib.idle_add(lambda: (self.scan_status.set_visible(False), False)[1])

        status(_("Reading {name}…").format(name=Path(paths[0]).name))
        threading.Thread(target=work, daemon=True).start()

    def _update_subtitle(self) -> None:
        if self.view is not None:  # the name is in the title bar's entry; paper and language in the status bar
            self.content_title.set_title("")

    def _on_status(self, view, text: str) -> None:
        """Save state ('Saved', 'Saving…', or why it failed), shown for the selected tab."""
        if view is None:
            return
        view.status = text
        if view is self.view or view is self.template_view or view is self.pdf_view:
            self.content_title.set_subtitle(text)

    def _on_title(self, view, title: str) -> None:
        page = self.tabs.get_page(view)
        if page is not None:
            page.set_title(title)

    def _on_saved(self, document) -> None:
        # Keep the sidebar in step with autosave without losing the selection or re-reading everything.
        self._refresh_documents()
        if self.view and document.id == self.view.session.doc.id:
            self._select("documents", document.id)
            self._update_subtitle()

    def toast(self, text: str, saved=None) -> Adw.Toast:
        """`saved` is the file just written: the message says where it is and offers its folder."""
        if saved is not None:
            text = f"{text}: {shown(saved)}"
        t = Adw.Toast(title=text, timeout=3)
        if saved is not None:
            t.set_timeout(10)
            t.set_button_label(_("Show in folder"))
            t.connect("button-clicked", lambda *_: show_in_folder(saved, self))
        if "language data" in text:  # a missing OCR language: offer the fix right there
            t.set_timeout(10)
            t.set_button_label(_("Get languages"))
            t.set_action_name("app.preferences")
        # our own label instead of the built-in one, so messages (errors above all) can be copied
        label = Gtk.Label(label=text, xalign=0, ellipsize=2 if saved is not None else 3, tooltip_text=text,
                          max_width_chars=60 if saved is not None else -1)
        t.set_custom_title(selectable(label))
        self.toasts.add_toast(t)
        return t

    def _on_paste_key(self, _c, keyval: int, _code: int, mods) -> bool:
        if keyval not in (Gdk.KEY_v, Gdk.KEY_V) or not mods & Gdk.ModifierType.CONTROL_MASK or mods & Gdk.ModifierType.SHIFT_MASK:
            return False
        view, focus = self.view, self.get_focus()
        if view is None or self.get_visible_dialog() is not None:
            return False
        if clipboard.holds_object() and not isinstance(focus, (Gtk.Text, Gtk.TextView)):
            clipboard.read(view.canvas.paste_object)  # wherever the focus is: a tab was probably just switched
            return True
        if focus is not None and not (focus is view.canvas or focus.is_ancestor(view.canvas)):
            return False
        return handle_ctrl_v(view.canvas, focus)

    def _text_undo(self, action: str) -> bool:
        """Ctrl+Z inside a plain text field (search, preferences) undoes typing, not the document."""
        focus = self.get_focus()
        if isinstance(focus, Gtk.Editable) and focus.get_enable_undo():
            focus.activate_action(f"text.{action}", None)
            return True
        return False

    def undo(self) -> None:
        if self._text_undo("undo"):
            return
        if self.pdf_view:
            self.pdf_view.undo()
        elif self.view:
            self.view.session.undo()
        elif self.template_view:
            self.template_view.undo()

    def redo(self) -> None:
        if self._text_undo("redo"):
            return
        if self.pdf_view:
            self.pdf_view.redo()
        elif self.view:
            self.view.session.redo()
        elif self.template_view:
            self.template_view.redo()

    def _on_close(self, *_args) -> bool:
        for off in self._unsubs:
            off()
        self._remember_tabs()
        self._restoring = True  # keep the saved list: these closes are the app shutting, not the person closing tabs
        self.close_all_tabs()
        return False

    def new_document(self) -> None:
        from ..core.blocks import TextBlock

        first = TextBlock()  # somewhere to type straight away, as in a word processor
        doc = Document(title=_("Untitled document"), locale=self.app.settings.locale)
        doc.pages[0].blocks = [first]
        self.app.library.save_document(doc)
        self.search.set_text("")
        self.tab_buttons["documents"].set_active(True)
        self.refresh()
        self.open_document(doc.id)
        self._select("documents", doc.id)
        if self.view is not None:
            self.view.canvas.focus_block(first.id)

    # ------------------------------------------------------------ data
    def _select(self, key: str, ref: str) -> None:
        lb, i = self.lists[key], 0
        while (row := lb.get_row_at_index(i)) is not None:
            if row.ref[1] == ref:
                lb.unselect_all()
                lb.select_row(row)
                return
            i += 1

    def _fill(self, key: str, rows: list[tuple[str, str, Gtk.ListBoxRow]]) -> None:
        if key != "results":
            self.sidebar.fill(key, rows)
            return
        lb = self.lists[key]
        lb.remove_all()
        for kind, ref, row in rows:
            row.ref = (kind, ref)
            lb.append(row)

    def _tagged(self, documents: list) -> list:
        """The tag chips, and the documents the chosen one leaves."""
        tags = sorted({t for d in documents for t in d.tags}, key=str.casefold)
        if self.tag_filter not in tags:
            self.tag_filter = ""
        while (child := self.tag_chips.get_first_child()) is not None:
            self.tag_chips.remove(child)
        for tag in tags:
            chip = Gtk.ToggleButton(label=tag, active=tag == self.tag_filter)
            chip.add_css_class("filter")
            chip.connect("clicked", lambda b, tag=tag: self.show_tag(tag if b.get_active() else ""))
            self.tag_chips.append(chip)
        self.tag_bar.set_reveal_child(bool(tags) and self._tab == "documents")
        return [d for d in documents if not self.tag_filter or self.tag_filter in d.tags]

    def show_tag(self, tag: str) -> None:
        self.tag_filter = tag
        GLib.idle_add(lambda: (self.refresh(), False)[1])

    def _refresh_documents(self) -> None:
        if self.search.get_text().strip():
            return  # the visible list is search results; they refresh when the query changes
        self._fill("documents", [
            (KIND_DOCUMENT, i.id, self._document_row(i)) for i in self._tagged(self.app.library.list_documents())
        ])

    def refresh(self) -> None:
        lib, query = self.app.library, self.search.get_text().strip()
        if query:
            rows = []
            kinds = [self.kind_filter] if self.kind_filter else None
            for h in self.app.index.search(query, kinds=kinds):
                rows.append((h.kind, h.ref, _row(KIND_ICON.get(h.kind, "description"), h.title, snippet_markup(h.snippet), markup=True)))
            self.chips.set_reveal_child(True)
            self._fill("results", rows)
            self.list_stack.set_visible_child_name("results")
            return
        self.chips.set_reveal_child(False)
        self._fill("scans", [(KIND_SCAN, sc.id, _row("picture_as_pdf" if sc.edits else "document_scanner", sc.title,
                                                     f"{sc.pages} p · {_ago(sc.created)}"))
                             for sc in lib.list_scans(with_text=False)])
        self._fill("documents", [
            (KIND_DOCUMENT, i.id, self._document_row(i)) for i in self._tagged(lib.list_documents())
        ])
        self._fill("blocks", [(KIND_BLOCK, s.id, _row("widgets", s.name, _describe(s.block))) for s in lib.list_blocks()])
        mine = lib.list_letterheads()
        have = {lh.id for lh in mine}
        cards = [(KIND_LETTERHEAD, lh.id, _template_row(lh, _("Your template"), lib.get_asset)) for lh in mine]
        cards += [(KIND_LETTERHEAD, t.PREFIX + key, _template_row(t.builtin(key, _), _(about)))
                  for key, (_name, about, _f) in t.BUILTIN.items() if t.PREFIX + key not in have]
        self._fill("letterheads", cards)
        self.list_stack.set_visible_child_name(self._tab)

    def _on_chip(self, btn: Gtk.ToggleButton, key: str) -> None:
        if btn.get_active():
            self.kind_filter = key or None
            if self._ready:
                self.refresh()

    def _on_row(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        kind, ref = row.ref
        self.sidebar.alone(_lb, row)
        if kind == "folder":
            self.sidebar.toggle(ref)
            return
        query = self.search.get_text().strip()
        if kind == KIND_DOCUMENT:
            self.open_document(ref, highlight=query)
        elif kind == KIND_SCAN:
            self.open_scan(ref)
        elif kind == KIND_BLOCK:
            self._block_menu(row, ref)
        elif kind == KIND_LETTERHEAD:
            if _lb is self.lists["letterheads"]:
                self.template_menu(row, ref)  # use it, or edit it
            else:
                self.edit_letterhead(self.template(ref))

    def _on_library_changed(self, **_kw) -> None:
        self.refresh()

    # ------------------------------------------------------------ saved blocks (Insert tab)
    def _block_menu(self, row: Gtk.ListBoxRow, block_id: str) -> None:
        pop = Gtk.Popover(has_arrow=False)
        pop.set_parent(row)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        can_insert = self.view is not None and self._find_tab("block", block_id) is not self.tabs.get_selected_page()
        for label, ic, fn, enabled in (
            (_("Edit"), "tune", lambda: self.open_block(block_id), True),
            (_("Insert"), "add", lambda: self.insert_saved(block_id, empty=False), can_insert),
            (_("Insert a blank copy"), "add_circle", lambda: self.insert_saved(block_id, empty=True), can_insert),
            (_("Rename…"), "edit", lambda: self.rename_saved(block_id), True),
            (_("Delete"), "delete", lambda: self.delete_saved(block_id), True),
        ):
            b = button(label, ic, "flat")
            b.get_child().set_halign(Gtk.Align.START)
            b.set_sensitive(enabled)
            b.connect("clicked", lambda *_, fn=fn: (pop.popdown(), fn()))
            box.append(b)
        if not can_insert:
            hint = selectable(Gtk.Label(label=_("Open a document to insert"), margin_start=12, margin_end=12, margin_bottom=4))
            hint.add_css_class("tiny")
            hint.add_css_class("dim")
            box.append(hint)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def open_block(self, block_id: str | None) -> EditorView:
        """Edit a saved block (a new one when None) on a page of its own, in a tab."""
        page = self._find_tab("block", block_id) if block_id else None
        if page is None:
            saved = self.app.library.load_block(block_id) if block_id else None
            session = BlockSession(saved, self.app.library, locale=self.app.settings.locale)
            holder: dict = {}
            view = EditorView(self.app, session, lambda t: self._on_title(holder["view"], t), self.toast,
                              lambda s: self._on_status(holder.get("view"), s))
            holder["view"] = view
            view.status = _("All changes saved") if saved else _("Add something to the page; it is saved as a block")
            page = self.tabs.append(view)
            page.set_title(session.doc.title)
        self.tabs.set_selected_page(page)
        self._on_tab_selected()
        self._reveal_content()
        return page.get_child()

    def new_block(self) -> EditorView:
        return self.open_block(None)

    def insert_saved(self, block_id: str, empty: bool) -> None:
        if self.view is None:
            self.toast(_("Open a document first"))
            return
        saved = self.app.library.load_block(block_id)
        parts = saved.instantiate_all(empty=empty)
        if parts[0].type == "shape":
            self.view.canvas.paste_object("shape", {**parts[0].frame, "held": parts[0].held})
        else:
            for part in parts:
                self.view.session.add_block(part)
            self.view.reveal(parts[0])
        self.toast(_("Inserted “{name}”").format(name=saved.name) + (" (empty)" if empty else ""))

    def save_block_as(self, block) -> None:
        """Ask for a name, then store a copy of `block` in the library."""
        from ..core.library import SavedBlock
        from ..core.model import block_from_dict

        def ok(name: str) -> None:
            copy = block_from_dict(block.to_dict())
            self.app.library.save_block(SavedBlock(name, copy))
            self.toast(_("Saved “{name}” to Blocks").format(name=name))

        dialogs.ask_text(self, _("Save block for reuse"), "", _("Save"), ok, _("Name, e.g. Water meter reading"))

    def rename_saved(self, block_id: str) -> None:
        saved = self.app.library.load_block(block_id)

        def ok(name: str) -> None:
            saved.name = name
            self.app.library.save_block(saved)
            page = self._find_tab("block", block_id)
            if page is not None:
                page.get_child().title_entry.set_text(name)

        dialogs.ask_text(self, _("Rename block"), saved.name, _("Rename"), ok)

    def delete_saved(self, block_id: str) -> None:
        saved = self.app.library.load_block(block_id)
        def go() -> None:
            page = self._find_tab("block", block_id)
            if page is not None:
                page.get_child().session.deleted = True
                self.tabs.close_page(page)
            self.app.library.delete_block(block_id)

        dialogs.confirm(self, _("Delete “{name}”?").format(name=saved.name), _("Documents that already use it keep their copy."), _("Delete"), go)

    # ------------------------------------------------------------ letterheads
    def template(self, ref: str):
        """The stored template, or a fresh copy of a ready-made one."""
        try:
            return self.app.library.load_letterhead(ref)
        except KeyError:
            return t.builtin(ref.removeprefix(t.PREFIX), _)

    def keep_template(self, ref: str):
        """A ready-made template is stored the first time it is used."""
        lh = self.template(ref)
        if all(other.id != lh.id for other in self.app.library.list_letterheads()):
            self.app.library.save_letterhead(lh)
        return lh

    def new_from_template(self, ref: str) -> None:
        lh = self.keep_template(ref)
        doc = Document(title=_("New document ({value})").format(value=lh.name.lower()), locale=self.app.settings.locale, letterhead_id=lh.id,
                       pages=[Page()])
        self.app.library.save_document(doc)
        self.tab_buttons["documents"].set_active(True)
        self.open_document(doc.id)

    def apply_template(self, ref: str) -> None:
        if self.view is None or self.view.is_block:
            self.toast(_("Open a document first"))
            return
        lh = self.keep_template(ref)
        self.view.session.doc.letterhead_id = lh.id
        self.view.session.changed("template")
        self.view.canvas.rebuild()
        self.toast(_("“{name}” applied").format(name=lh.name))

    def remove_template(self, ref: str) -> None:
        lh = self.template(ref)
        page = self._find_tab("template", ref)
        if page is not None:
            page.get_child()._deleted = True
            self.tabs.close_page(page)
        self.app.library.delete_letterhead(ref)
        used = {a for other in self.app.library.list_letterheads() for a in other.assets()}
        for asset in set(lh.assets()) - used:
            self.app.library.delete_asset(asset)

    def delete_template(self, ref: str) -> None:
        lh = self.template(ref)

        def go() -> None:
            self.remove_template(ref)

        dialogs.confirm(self, _("Delete “{name}”?").format(name=lh.name), _("Documents that use it will have no template."), _("Delete"), go)

    def template_menu(self, row: Gtk.Widget, ref: str) -> Gtk.Popover:
        stored = any(lh.id == ref for lh in self.app.library.list_letterheads())
        actions = [(_("New document with it"), "note_add", lambda: self.new_from_template(ref)),
                   (_("Use on the open document"), "check", lambda: self.apply_template(ref)),
                   (_("Edit…") if stored else _("Customise…"), "edit", lambda: self.edit_letterhead(self.keep_template(ref)))]
        if stored:
            actions.append((_("Delete"), "delete", lambda: self.delete_template(ref)))
        pop = Gtk.Popover(position=Gtk.PositionType.RIGHT)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4, margin_start=4, margin_end=4)
        for label, ic, action in actions:
            b = Gtk.Button()
            inner = Gtk.Box(spacing=8, halign=Gtk.Align.START)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=label))
            b.set_child(inner)
            b.add_css_class("menu-row")
            b.connect("clicked", lambda *_, action=action: (pop.popdown(), GLib.idle_add(lambda: (action(), False)[1])))
            box.append(b)
        pop.set_child(box)
        pop.set_parent(row)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()
        return pop

    def show_templates(self) -> None:
        """Bring the Templates tab up (from the tool bar)."""
        self.split.set_show_sidebar(True)
        self.search.set_text("")
        self.tab_buttons["letterheads"].set_active(True)

    def edit_letterhead(self, lh) -> TemplateEditor:
        """Open a template (a new one when `lh` is None) in the visual editor, in a tab."""
        if lh is None:
            lh = Letterhead(name="New template")
            self.app.library.save_letterhead(lh)
        page = self._find_tab("template", lh.id)
        if page is None:
            holder: dict = {}
            view = TemplateEditor(self.app, lh, self.toast, lambda s: self._on_status(holder.get("view"), s),
                                  lambda name: self._on_title(holder["view"], name))
            holder["view"] = view
            page = self.tabs.append(view)
            page.set_title(lh.name or _("Template"))
        self.tabs.set_selected_page(page)
        self._on_tab_selected()
        self._reveal_content()
        return page.get_child()


def _describe(block) -> str:
    """What a saved block is, in words."""
    if hasattr(block, "parts"):
        return f"{len(block.blocks)} parts"
    return {"header": "Heading", "text": "Text", "field": "Field", "table": "Table", "signature": "Sign line",
            "spacer": "Space", "exact": "Imported page"}.get(block.type, block.type)


def _int(text: str) -> int:
    return int(text) if text.isdigit() else 0


def _ago(ts: float) -> str:
    dt = GLib.DateTime.new_from_unix_local(int(ts))
    return dt.format("%x %H:%M") if dt else ""
