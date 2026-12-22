"""The document editor: tool bar, the page canvas, side panels, properties, PDF export and printing."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Adw, GLib, Gtk  # noqa: E402

from ...core.decor import clean_decor  # noqa: E402
from ...core.localization import locales  # noqa: E402
from ...core.model import PAGE_SIZE_NAMES  # noqa: E402
from ...core.session import BlockSession, EditSession  # noqa: E402
from .. import printing  # noqa: E402
from ..icons import icon  # noqa: E402
from ..jobs import render_async  # noqa: E402
from ..export import ExportDialog  # noqa: E402
from ..tools import BatchDialog, HistoryDialog, RolloverDialog, choose_open, import_table  # noqa: E402
from ..findbar import FindBar  # noqa: E402
from ...render.options import ExportOptions  # noqa: E402
from .. import spellui  # noqa: E402
from ..page.canvas import PageCanvas  # noqa: E402
from ..page.shapes import shape_panel  # noqa: E402
from ..page.metrics import MAX_ZOOM, MIN_ZOOM  # noqa: E402
from ..page.insert import QUICK_BLOCKS, TableGridPicker, make_table  # noqa: E402
from ..preview import PreviewPane  # noqa: E402
from ..ribbon import Ribbon, RibbonGroup, _show_labels, big_button, big_menu_button  # noqa: E402
from ..resize import resizable  # noqa: E402
from ..formatbar import FormatBar  # noqa: E402
from ..page.formatting import target_for  # noqa: E402
from .blocks import spec_for  # noqa: E402
from .widgets import EditorContext, calm, dropdown, entry, labeled, segmented, spin  # noqa: E402
from ..selectable import selectable
from ..menu import scrolled as menu_scroll
from ..signature import choose_picture, signature_popover
from ... import i18n
from ...i18n import _, ngettext

AUTOSAVE_MS = 800
PAGE_SIZES = ["A3", "A4", "A5", "A6", "Letter", "Legal",
              *(n for n in PAGE_SIZE_NAMES if n not in ("A3", "A4", "A5", "A6", "Letter", "Legal"))]


MARGIN_PRESETS = ((_("Normal (2.5 cm)"), (25.4, 25.4, 25.4, 25.4)), (_("Narrow (1.27 cm)"), (12.7, 12.7, 12.7, 12.7)),
                  (_("Moderate"), (25.4, 19.1, 25.4, 19.1)), (_("Wide"), (25.4, 50.8, 25.4, 50.8)))  # top, right, bottom, left


PAGE_COLORS = [(_("No colour"), ""), (_("Cream"), "#fff8e1"), (_("Peach"), "#fff3e0"), (_("Rose"), "#fce4ec"), (_("Mint"), "#e8f5e9"),
               (_("Sky"), "#e3f2fd"), (_("Lavender"), "#ede7f6"), (_("Sand"), "#efebe9"), (_("Mist"), "#eceff1"), (_("Grey"), "#f5f5f5")]


def _swatch(cr, w: float, h: float, color: str) -> None:
    cr.rectangle(0.5, 0.5, w - 1, h - 1)
    if color:
        cr.set_source_rgb(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    else:
        cr.set_source_rgb(1, 1, 1)
    cr.fill_preserve()
    cr.set_source_rgba(0, 0, 0, 0.25)
    cr.set_line_width(1)
    cr.stroke()
    if not color:  # "no colour": a red slash, as Word shows it
        cr.set_source_rgb(0.8, 0.2, 0.2)
        cr.move_to(3, h - 3)
        cr.line_to(w - 3, 3)
        cr.stroke()


class EditorView(Gtk.Box):
    """Edits one EditSession. Emits nothing; the window passes callbacks."""

    def __init__(self, app, session: EditSession, on_title: Callable[[str], None], toast: Callable[[str], None],
                 on_status: Callable[[str], None] | None = None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.session, self.on_title, self.toast = app, session, on_title, toast
        self.on_status = on_status or (lambda _t: None)
        self._save_timer = 0
        self._closed = False
        self._syncing_title = False
        self._format_pending = False
        self._count_timer = 0
        self._ctx = self._make_ctx()
        self.is_block = isinstance(session, BlockSession)  # a saved block on a page of its own
        # the last text field with the cursor: a ribbon menu takes the focus as it opens, before it can ask
        self._last_text: Gtk.Widget | None = None
        self._focus_watch = (None, 0)
        self.connect("map", self._watch_focus)
        self.connect("unmap", self._unwatch_focus)

        self.ribbon = self._build_ribbon()
        self.append(self.ribbon)
        self.findbar = FindBar(self)
        self.append(self.findbar)

        self.spelling = spellui.SpellingService(self.session)
        self.spelling.on_ready = self.refresh_spelling
        self._spell_timer = 0
        self.canvas = PageCanvas(self.app, self.session, self._ctx, self._on_page_select, self.toast)
        self.canvas.spelling = self.spelling
        self.canvas.on_format_moved = self._format_soon
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._format_key)
        self.canvas.add_controller(keys)
        self.canvas.after_rebuild = lambda: (self._spell_soon(), self._count_soon())
        self.canvas.rebuild()
        self.preview = PreviewPane(lambda: self.session.doc.to_dict(), self.app.library.path)
        self.spell_panel = spellui.SpellingPanel(self, self.spelling, lambda: self.set_spelling(False))
        self.side = Gtk.Stack()  # the right panel shows one thing at a time
        self.side.add_named(self.preview, "preview")
        self.side.add_named(self.spell_panel, "spelling")
        self.split = Adw.OverlaySplitView(sidebar_position=Gtk.PackType.END, show_sidebar=False, min_sidebar_width=340,
                                          max_sidebar_width=760, sidebar_width_fraction=0.42,
                                          content=self.canvas)
        width = self.app.settings.panel_width
        panel, self.set_panel_width = resizable(self.split, self.side, True, 280, 1100,
                                                int(width) if width.isdigit() else 0, self._remember_panel_width)
        self.split.set_sidebar(panel)
        # Narrow windows: the preview slides over the editor instead of sitting beside it.
        bin_ = Adw.BreakpointBin(width_request=320, height_request=200, vexpand=True)
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 840sp"))
        bp.add_setter(self.split, "collapsed", True)
        bin_.add_breakpoint(bp)
        # The ribbon gets compact (icons only) as the editor narrows, so its groups fit instead of scrolling away.
        bp2 = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 1000sp"))
        bp2.add_setter(self.ribbon.row, "compact", True)
        bin_.add_breakpoint(bp2)
        bin_.set_child(self.split)
        self.append(bin_)
        self.append(self._build_status())

        self._unsub = session.subscribe(self._on_session)
        self._update_buttons()
        self._on_page_select(None)
        self.on_status(_("All changes saved"))
        self.spelling.refresh()

    # ------------------------------------------------------------ plumbing
    def _make_ctx(self) -> EditorContext:
        from ...core.formulas import SimpleEngine

        loc = locales.get(self.session.doc.locale) or locales["en"]
        return EditorContext(self.session, loc, SimpleEngine())

    def _on_session(self, kind: str) -> None:
        if self._closed:  # the last save on closing mustn't start the timers again
            return
        if kind == "structure":
            # Undo/redo (or a locale change) replaced the document: refresh everything derived from it.
            self._ctx = self._make_ctx()
            self._syncing_title = True
            self.title_entry.set_text(self.session.doc.title)
            self._syncing_title = False
            self.on_title(self.session.doc.title)
            self.canvas.ctx = self._ctx
            self.canvas.rebuild()
            self._on_page_select(self.canvas.selected_block)
        self._update_buttons()
        self._spell_soon()
        self._count_soon()
        self.canvas.repaginate_soon()
        if self.session.dirty:
            self.on_status(_("Saving…"))
        self.preview.schedule()
        if self._save_timer:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(AUTOSAVE_MS, self._autosave)

    def _autosave(self) -> bool:
        self._save_timer = 0
        self._try_save()
        return False

    def _try_save(self) -> bool:
        """Save; on failure tell the user (once per failure streak) and stay dirty so we retry."""
        import sqlite3

        try:
            self.session.save()
            self._save_failed = False
            self.on_status(_("All changes saved"))
            return True
        except (sqlite3.Error, OSError) as e:
            if not getattr(self, "_save_failed", False):
                self.toast(_("Can't save changes: {e}. Your edits stay open; Formwork keeps retrying.").format(e=e))
            self._save_failed = True
            if self._closed:  # nothing left to retry from: don't keep a stale copy saving in the background
                self.toast(_("The last changes couldn't be saved."))
                return False
            self.on_status(_("Not saved. Retrying…"))
            self._save_timer = GLib.timeout_add(5000, self._autosave)
            return False

    def close(self) -> None:
        """Flush pending edits; call before discarding the view."""
        self.commit_typing()
        self._closed = True
        if self._spell_timer:
            GLib.source_remove(self._spell_timer)
            self._spell_timer = 0
        if self._count_timer:
            GLib.source_remove(self._count_timer)
            self._count_timer = 0
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_timer = 0
        self._try_save()
        self.canvas.release()
        self.preview.set_active(False)
        self.spell_panel.set_active(False)
        self._unsub()

    # ------------------------------------------------------------ toolbar
    def _build_title(self, r: Ribbon) -> None:
        """The document's name, renamed where it shows: the window puts this entry in the title bar (as Word)."""
        self.title_entry = entry(self.session.doc.title, self._set_title, _("Document title"), "doc-title", width_chars=2,
                                 max_width_chars=40, hexpand=False, xalign=0.5)
        self.title_entry.set_valign(Gtk.Align.CENTER)

    def _build_ribbon(self) -> Gtk.Widget:
        r = Ribbon()
        r.add_file_button(lambda: self.get_root().show_home())
        self._build_title(r)
        self.export_btn = Gtk.Button(tooltip_text=_("Export to PDF or print (Ctrl+P)"), focus_on_click=False)
        inner = Gtk.Box(spacing=6)
        inner.append(icon("picture_as_pdf"))
        lab = Gtk.Label(label=_("Export / Print"))
        lab.add_css_class("rb-label")
        inner.append(lab)
        self.export_btn.set_child(inner)
        self.export_btn.add_css_class("rb-primary")
        self.export_btn.connect("clicked", lambda *_: self.show_export())
        r.end.append(self.export_btn)

        # ---- Home: undo, clipboard, text formatting, find
        edit = r.add_group("edit", _("Undo"), tab="home")
        self.undo_btn = big_button(_("Undo"), "undo", self.session.undo, _("Undo (Ctrl+Z)"))
        self.redo_btn = big_button(_("Redo"), "redo", self.session.redo, _("Redo (Ctrl+Shift+Z)"))
        edit.add(self.undo_btn)
        edit.add(self.redo_btn)
        clip = r.add_group("clipboard", _("Clipboard"), tab="home")
        clip.add(big_button(_("Paste"), "content_paste", lambda: self.clipboard("paste"), _("Paste (Ctrl+V)"), large=True))
        for label, ic, action, tip in ((_("Cut"), "content_cut", "cut", _("Cut (Ctrl+X)")),
                                       (_("Copy"), "content_copy", "copy", _("Copy (Ctrl+C)"))):
            clip.add(big_button(label, ic, lambda a=action: self.clipboard(a), tip))
        self.formatbar = FormatBar(r)
        self.formatbar.on_unsupported = lambda message: self.toast(message)
        find = r.add_group("find", _("Editing"), tab="home")
        find.add(big_button(_("Find"), "search", lambda: self.findbar.open(), _("Find (Ctrl+F)")))
        find.add(big_button(_("Replace"), "find_replace", lambda: self.findbar.open(), _("Find and replace (Ctrl+H)")))
        find.add(big_button(_("Spelling"), "spellcheck", lambda: self.spell_btn.set_active(not self.spell_btn.get_active()),
                            _("Check spelling (F7)")))

        # ---- Insert
        r.add_tab("insert", _("Insert"))
        pages = r.add_group("insert-pages", _("Pages"))
        self.add_page_btn = big_button(_("Blank page"), "note_add", lambda: self.session.add_page(), _("Add a page after the last one"),
                                       large=True)
        pages.add(self.add_page_btn)
        pages.add(big_button(_("Page break"), "insert_page_break", lambda: self.canvas.page_break(),
                             _("Start a new page here; in a paragraph, at the cursor (Ctrl+Enter)"), large=True))
        tables = r.add_group("insert-table", _("Tables"))
        ins = r.add_group("insert", _("Text"))
        for label, ic, factory in sorted(QUICK_BLOCKS[:3], key=lambda q: q[0] != _("Text")):
            ins.add(big_button(label, ic, lambda f=factory: self.canvas.insert_after_selection(f()), _("Add {value}").format(value=label if i18n.language == "de" else label.lower()),
                               large=label == _("Text")))
        pop = Gtk.Popover()
        picker_box = Gtk.Box(margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        picker = TableGridPicker(lambda c, rows, pop=pop: (pop.popdown(),
                                                           self.canvas.insert_after_selection(make_table(rows, c))))
        picker_box.set_orientation(Gtk.Orientation.VERTICAL)
        picker_box.set_spacing(8)
        picker_box.append(picker)
        from_file = Gtk.Button(label=_("From Excel or CSV…"))
        from_file.add_css_class("tonal")
        from_file.add_css_class("small")
        from_file.connect("clicked", lambda *_, pop=pop: (pop.popdown(), choose_open(
            self, "Import a table", lambda name, data: import_table(self.canvas, name, data), self.toast)))
        picker_box.append(from_file)
        pop.set_child(picker_box)
        self.table_btn = big_menu_button(_("Table"), "table_chart", pop, tooltip=_("Insert a table: hover to choose the size"), large=True)
        tables.add(self.table_btn)
        more = r.add_group("insert-more", _("Illustrations"))
        sig = signature_popover(self.app.library, lambda data, mime: self.canvas.add_picture(data, mime), self, self.toast)
        self.signature_btn = big_menu_button(_("Signature"), "signature", sig, tooltip=_("Place a signature on the page"), large=True)
        self.picture_btn = big_button(_("Picture"), "image", lambda: self.add_photo(), _("Insert a photo; the text wraps around it"),
                                      large=True)
        more.add(self.picture_btn)
        more.add(self.signature_btn)
        shape = Gtk.Popover()
        shape.connect("show", lambda p: p.set_child(shape_panel(self.canvas, self.canvas.sheet_in_view(), p.popdown)))
        self.shape_btn = big_menu_button(_("Shape"), "shapes", shape, tooltip=_("Draw the shape text stays inside"), large=True)
        more.add(self.shape_btn)
        for label, ic, factory in QUICK_BLOCKS[3:]:
            ins.add(big_button(label, ic, lambda f=factory: self.canvas.insert_after_selection(f()), _("Add {value}").format(value=label if i18n.language == "de" else label.lower())))
        for label, ic, tip, build in (
                (_("Date & time"), "date_range", _("Type today's date or the time where the cursor is"), self._date_menu),
                (_("Symbol"), "special_character", _("Type a symbol where the cursor is: © € ° ± × → ✓ …"), self._symbol_menu)):
            pop = Gtk.Popover()
            # what had the cursor before the menu took the focus, to type into it afterwards
            pop.connect("show", lambda p, b=build: (setattr(self, "_typing_in", self._text_focus or self._last_text),
                                                    setattr(self, "_typing_at", self.canvas._cursor()), p.set_child(b(p))))
            ins.add(big_menu_button(label, ic, pop, tooltip=tip))
        hf = r.add_group("insert-hf", _("Header & footer"))
        hf.add(big_button(_("Header & footer"), "page_header", lambda: self.get_root().show_templates(),
                          _("Header, footer, logo and page numbers come from the page template"), large=True))
        numbers = Gtk.Popover()
        numbers.connect("show", lambda p: p.set_child(self._numbers_menu(p)))
        hf.add(big_menu_button(_("Page numbers"), "tag", numbers, tooltip=_("Number the pages, and choose the first number"),
                               large=True))

        # ---- Layout: paper, template, arranging blocks
        r.add_tab("layout", _("Layout"))
        page = r.add_group("template", _("Page setup"))
        for label, ic, tip, items in (
                (_("Margins"), "border_all", _("Page margins"), [(n, ("margins", m)) for n, m in MARGIN_PRESETS]),
                (_("Orientation"), "rotate_right", _("Portrait or landscape"),
                 [(_("Portrait"), ("orientation", "portrait")), (_("Landscape"), ("orientation", "landscape"))]),
                (_("Size"), "description", _("Paper size"), [(n, ("page_size", n)) for n in PAGE_SIZES]),
                (_("Copies"), "splitscreen", _("Copies of the form per sheet (2 = two half-page copies)"),
                 [(_("{n} per sheet").format(n=n), ("copies_per_page", n)) for n in (1, 2, 3, 4)])):
            page.add(big_menu_button(label, ic, self._choices(items), tooltip=tip, large=True))
        # Word's dialog launcher: the small button in the group's corner opens every page setting at once
        props = self.props_btn = Gtk.MenuButton(focus_on_click=False, tooltip_text=_("All page settings: paper, margins, copies, "
                                                "template, language"), valign=Gtk.Align.END)
        props.set_child(icon("open_in_new"))
        props.add_css_class("rb-launcher")
        props.update_property([Gtk.AccessibleProperty.LABEL], [_("Page setup")])
        pp = Gtk.Popover()
        pp.connect("show", lambda p: p.set_child(self._build_properties()))  # fresh: letterheads may have changed
        props.set_popover(pp)
        page.add_launcher(props)
        bg = r.add_group("background", _("Page background"))
        for label, ic, tip, build in (
                (_("Watermark"), "water_drop", _("Faint words across every page: DRAFT, CONFIDENTIAL, …"), self._watermark_menu),
                (_("Page colour"), "palette", _("A light colour behind the whole page"), self._color_menu),
                (_("Page borders"), "border_outer", _("A line round every page"), self._border_menu)):
            pop = Gtk.Popover()
            pop.connect("show", lambda p, b=build: p.set_child(b(p)))
            bg.add(big_menu_button(label, ic, pop, tooltip=tip, large=True))
        tpl = r.add_group("templates", _("Template"))
        tpl.add(big_button(_("Templates"), "space_dashboard", lambda: self.get_root().show_templates(),
                           _("Page templates: header, footer, page numbers, binding"), large=True))
        arr = r.add_group("arrange", _("Arrange"))
        specs = [
            (_("Up"), "arrow_upward", _("Move the selected block up"), lambda: self._act(lambda b: self.session.move_block(b, -1))),
            (_("Down"), "arrow_downward", _("Move the selected block down"), lambda: self._act(lambda b: self.session.move_block(b, 1))),
            (_("Duplicate"), "library_add", _("Duplicate the selected block"), lambda: self._act(self.session.duplicate_block)),
            (_("Save block"), "bookmark_add", _("Save the selected block to Blocks"), lambda: self._act(self.canvas.save_block_as)),
            (_("Delete"), "delete", _("Delete the selected block"), lambda: self._act(self.session.remove_block)),
            (_("Position"), "open_with", _("Position the selected block freely, or put it back in line with the text"),
             lambda: self._act(lambda b: self.canvas.unplace(b) if b.id in self.canvas.held else self.canvas.place_freely(b))),
        ]
        # two groups, so a narrow window can wrap them onto two lines
        block = r.add_group("arrange-block", _("Block"))
        self.arrange_buttons = [(arr if label in (_("Up"), _("Down"), _("Position")) else block).add(big_button(label, ic, fn, tip))
                                for label, ic, tip, fn in specs]

        # ---- Review
        r.add_tab("review", _("Review"))
        rev = r.add_group("review", _("Proofing"))
        self.spell_btn = big_button(_("Spelling"), "spellcheck", None, _("Check spelling and missing accents (F7)"), toggle=True,
                                    large=True)
        self.spell_btn.connect("toggled", lambda b: self.set_spelling(b.get_active()))
        rev.add(self.spell_btn)
        rev.add(big_button(_("Find and replace"), "find_replace", lambda: self.findbar.open(), _("Find and replace (Ctrl+H)")))
        rev.add(big_button(_("Word count"), "article", lambda: self.toast(self.words_label.get_label() or _("No words yet")),
                           _("How many words the document has")))
        hist = r.add_group("history", _("Versions"))
        self.history_btn = big_button(_("Version history"), "history", lambda: self.show_tool(HistoryDialog),
                                      _("Earlier saved versions of this document"), large=True)
        hist.add(self.history_btn)
        lang = r.add_group("language", _("Language"))
        lang.add(big_menu_button(_("Language"), "translate", self._choices(
            [(_("English"), ("locale", "en")), (_("Română"), ("locale", "ro"))]),
            tooltip=_("The document's language: spelling, dates and numbers (1,5 or 1.5)"), large=True))
        self.tags_btn = big_button(_("Tags"), "sell", lambda: self.get_root().edit_tags(self.session.doc.id),
                                   _("Tags to find this document by in the library"), large=True)
        lang.add(self.tags_btn)

        # ---- Fill: filling many copies (Word's Mailings)
        r.add_tab("fill", _("Fill"))
        fill = r.add_group("fill", _("Fill in"))
        self.batch_btn = big_button(_("Fill from a list"), "data_table", lambda: self.show_tool(BatchDialog),
                                    _("One filled copy per row of a spreadsheet or CSV file"), large=True)
        self.rollover_btn = big_button(_("Next copy"), "post_add", lambda: self.show_tool(RolloverDialog),
                                       _("A new copy for next time, carrying values over (next month's form)"), large=True)
        fill.add(self.batch_btn)
        fill.add(self.rollover_btn)
        out = r.add_group("fill-print", _("Print"))
        out.add(big_button(_("Blank form"), "edit_note", lambda: self.show_export("blank"),
                           _("Print or save the form empty, with lines to write on"), large=True))
        out.add(big_button(_("Filled form"), "print", lambda: self.show_export("filled"),
                           _("Print or save the form with its values and totals"), large=True))
        out.add(big_menu_button(_("Copies per sheet"), "splitscreen", self._choices(
            [(_("{n} per sheet").format(n=n), ("copies_per_page", n)) for n in (1, 2, 3, 4)]),
            tooltip=_("Copies of the form per sheet (2 = two half-page copies)")))

        # ---- View
        r.add_tab("view", _("View"))
        view = r.add_group("view", _("Zoom"))
        view.add(big_button(_("Fit"), "fit_width", lambda: self.canvas.zoom_to_fit(), _("Fit the page to the window"), large=True))
        view.add(big_button("100%", "aspect_ratio", lambda: self.canvas.set_zoom(1.0), _("Real size")))
        view.add(big_button(_("Zoom in"), "zoom_in", lambda: self.canvas.zoom_by(1), _("Zoom in (Ctrl+scroll)")))
        view.add(big_button(_("Zoom out"), "zoom_out", lambda: self.canvas.zoom_by(-1), _("Zoom out (Ctrl+scroll)")))
        self.zoom_label = selectable(Gtk.Label(label="100%", width_chars=5, valign=Gtk.Align.CENTER))
        self.zoom_label.add_css_class("rb-zoom")
        view.add(self.zoom_label)
        show = r.add_group("show", _("Show"))
        self.guides_btn = big_button(_("Guides"), "grid_guides", None, _("Show margins, holes and folds on screen (never printed from here)"),
                                     toggle=True)
        self.guides_btn.set_active(self.app.settings.guides != "0")
        self.guides_btn.connect("toggled", lambda b: self.set_guides(b.get_active()))
        show.add(self.guides_btn)
        self.preview_btn = big_button(_("Print preview"), "visibility", None, _("Show the exact printed result beside the page (F9)"),
                                      toggle=True, large=True)
        self.preview_btn.connect("toggled", lambda b: self.set_preview(b.get_active()))
        show.add(self.preview_btn)
        nav = Gtk.Popover()
        nav.connect("show", lambda p: p.set_child(self._navigation(p)))
        show.add(big_menu_button(_("Navigation"), "toc", nav, tooltip=_("The document's headings: click one to go there"),
                                 large=True))
        lib = big_button(_("Library"), "left_panel_open", None, _("Show or hide the library (F8)"))
        lib.set_action_name("app.toggle-sidebar")
        show.add(lib)
        win_group = r.add_group("window", _("Window"))
        full = big_button(_("Full screen"), "fullscreen", None, _("Full screen (F11)"), large=True)
        full.set_action_name("app.fullscreen")
        win_group.add(full)

        # ---- the selected block's own tools (Table, Picture, ...)
        r.add_tab("context", _("Format"), context=True)
        self.format_group = r.add_group("format", _("Format"))
        self.context_groups: list[RibbonGroup] = []

        if self.is_block:  # a block has no template, paper, extra pages, signatures or fill tools of its own
            for key in ("template", "templates", "fill", "fill-print", "history", "language", "show", "insert-pages", "insert-hf"):
                r.groups[key].set_visible(False)
            r.tabs["fill"].set_visible(False)
            for w in (self.add_page_btn, self.signature_btn, self.picture_btn, self.shape_btn, self.props_btn):
                w.set_visible(False)
        r.show_tab("home")
        return r

    def clipboard(self, action: str) -> None:
        """Cut, Copy, Paste from the ribbon act on the text with the cursor, like the keys do."""
        root = self.get_root()
        focus = root.get_focus() if root else None
        if action == "paste" and hasattr(root, "_on_paste_key") and \
                root._on_paste_key(None, Gdk.KEY_v, 0, Gdk.ModifierType.CONTROL_MASK):
            return
        if focus is None or not focus.activate_action(f"clipboard.{action}", None):
            self.toast(_("Click in the text first") if action == "paste" else _("Select some text first"))

    def _watch_focus(self, *_a) -> None:
        root = self.get_root()
        if root is not None and self._focus_watch[0] is None:
            self._focus_watch = (root, root.connect("notify::focus-widget", self._note_focus))

    def _unwatch_focus(self, *_a) -> None:
        root, handler = self._focus_watch
        if root is not None:
            root.disconnect(handler)
        self._focus_watch = (None, 0)

    def _note_focus(self, *_a) -> None:
        if self._text_focus is not None:
            self._last_text = self._text_focus

    @property
    def _text_focus(self) -> Gtk.Widget | None:
        root = self.get_root()
        focus = root.get_focus() if root else None
        return focus if isinstance(focus, (Gtk.TextView, Gtk.Editable)) and focus.is_ancestor(self.canvas) else None

    def type_text(self, text: str) -> None:
        """Insert/Date and Insert/Symbol: type `text` where the cursor was, as if typed."""
        w = getattr(self, "_typing_in", None) or self._text_focus
        where = getattr(self, "_typing_at", None)
        if (w is None or w.get_root() is None) and where:  # the page was laid out again meanwhile: same place
            self.canvas._restore_cursor(where)
            w = self._text_focus
        if w is None or w.get_root() is None:
            self.toast(_("Click in the text first"))
            return
        if isinstance(w, Gtk.TextView):
            w.grab_focus()
            buf = w.get_buffer()
            buf.delete_selection(True, True)
            buf.insert_at_cursor(text)
        else:
            sel, pos = w.get_selection_bounds(), w.get_position()
            # plain grab_focus() selects the whole field, and the text would replace it
            (w.grab_focus_without_selecting if hasattr(w, "grab_focus_without_selecting") else w.grab_focus)()
            if sel:
                w.delete_text(*sel)
                pos = sel[0]
            w.set_position(w.insert_text(text, pos))

    def _menu_rows(self, pop: Gtk.Popover, items: list[tuple[str, str]]) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)
        for label, text in items:
            b = Gtk.Button(label=label)
            b.add_css_class("menu-row")
            b.get_child().set_xalign(0)
            b.connect("clicked", lambda *_, t=text: (pop.popdown(), self.type_text(t)))
            box.append(b)
        return box

    def _date_menu(self, pop: Gtk.Popover) -> Gtk.Widget:
        import datetime
        loc = locales.get(self.session.doc.locale) or locales.get("en")
        now = datetime.datetime.now()
        day = now.strftime(loc.date_format)
        texts = dict.fromkeys([day, now.strftime("%H:%M"), f"{day} {now:%H:%M}", now.date().isoformat()])
        return self._menu_rows(pop, [(t, t) for t in texts])

    def _symbol_menu(self, pop: Gtk.Popover) -> Gtk.Widget:
        grid = Gtk.Grid(margin_top=6, margin_bottom=6, margin_start=6, margin_end=6, row_spacing=2, column_spacing=2)
        for i, ch in enumerate("©®™€£$¥°±×÷≈≠≤≥½¼¾²³§¶•…–—„“”«»‹›→←↑↓✓✗☐☑µΩπΣ∞√‰№"):
            b = Gtk.Button(label=ch, tooltip_text=unicodedata.name(ch, ch).title())
            b.add_css_class("flat")
            b.add_css_class("rb-symbol")
            b.connect("clicked", lambda *_, c=ch: (pop.popdown(), self.type_text(c)))
            grid.attach(b, i % 10, i // 10, 1, 1)
        return grid

    def _navigation(self, pop: Gtk.Popover) -> Gtk.Widget:
        """Word's navigation pane, as a menu: the headings, indented by level."""
        heads = [b for b in self.session.doc.blocks() if b.type == "header" and b.text.strip()]
        if not heads:
            return selectable(Gtk.Label(label=_("No headings yet: use the Heading styles on Home."), margin_top=12,
                                        margin_bottom=12, margin_start=12, margin_end=12))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)
        for b in heads:
            row = Gtk.Button(label=b.text)
            row.add_css_class("menu-row")
            row.get_child().set_xalign(0)
            row.get_child().set_margin_start(12 * (b.level - 1))
            row.connect("clicked", lambda *_, blk=b: (pop.popdown(), self.reveal(blk)))
            box.append(row)
        return menu_scroll(box, pop)

    def show_tool(self, kind):
        self.commit_typing()
        if not self._try_save():
            return None
        dialog = kind(self)
        dialog.present(self.get_root())
        return dialog

    def add_photo(self) -> None:
        choose_picture(self, lambda data, mime: self.canvas.add_picture(data, mime, photo=True), self.toast)

    def _format_soon(self) -> None:
        """The caret or the focused box moved: update what the formatting row shows."""
        if not self._format_pending:
            self._format_pending = True
            GLib.idle_add(self._format_now)

    def _format_now(self) -> bool:
        self._format_pending = False
        if not self._closed:
            self.formatbar.show(target_for(self.canvas.selected_block, self.canvas))
        return False

    def _format_key(self, _c, keyval: int, _code: int, state) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.CONTROL_MASK:
            self.canvas.page_break()  # Word's Ctrl+Enter
            return True
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and not state & Gdk.ModifierType.CONTROL_MASK:
            # in a bulleted or numbered line Tab makes a sub-item and Shift+Tab goes back, as in Word
            self._format_now()
            target = self.formatbar.target
            if target is not None and hasattr(target, "in_list") and target.in_list():
                target.apply("indent", -1 if state & Gdk.ModifierType.SHIFT_MASK or keyval == Gdk.KEY_ISO_Left_Tab else 1)
                return True
            return False
        if not state & Gdk.ModifierType.CONTROL_MASK or state & Gdk.ModifierType.SHIFT_MASK:
            return False
        key = {Gdk.KEY_b: "bold", Gdk.KEY_i: "italic", Gdk.KEY_u: "underline"}.get(keyval)
        if key is None:
            return False
        self._format_now()
        return self.formatbar.toggle(key)  # nothing to format (a table, say): let Ctrl+I import as usual

    def italic_key(self) -> bool:
        """Ctrl+I. True when the cursor is in the document, where it means italic (never "import")."""
        root = self.get_root()
        focus = root.get_focus() if root else None
        if focus is None or not focus.is_ancestor(self.canvas):
            return False
        self._format_now()
        self.formatbar.toggle("italic")
        return True

    def commit_typing(self) -> None:
        """Boxes that take their value on Enter or on leaving (a column name) take it now."""
        root = self.get_root()
        focus = root.get_focus() if root else None
        while focus is not None and focus is not self:
            if getattr(focus, "commits", False):
                focus.emit("activate")
                return
            focus = focus.get_parent()

    def _act(self, fn) -> None:
        block = self.canvas.selected_block
        if block is None:  # (the tools stay usable and say what they need, as Word does)
            self.toast(_("Click a block on the page first"))
            return
        fn(block)

    def _on_page_select(self, block) -> None:
        """Selection changed (or zoom did): the Format group shows tools for what is selected."""
        tools = self.canvas.tools_for(block) if block is not None else []
        row = self.ribbon.rows["context"]
        for g in self.context_groups:
            row.remove(g)
        self.context_groups = []
        grouped = bool(tools) and isinstance(tools[0], tuple)  # [(group title, widgets)]: one group each, like Excel
        self.format_group.set_visible(not grouped)
        self.format_group.set_widgets([] if grouped else tools)
        for title, widgets in tools if grouped else []:
            g = RibbonGroup(title)
            row.append(g)
            for w in widgets:
                g.add(w)
            self.context_groups.append(g)
        name = spec_for(block)[0] if block is not None else ""
        self.format_group.caption.set_label(_("Format · {name}").format(name=name) if block is not None else _("Format"))
        self.ribbon.set_context("context", name if tools else None)
        self.formatbar.show(target_for(block, self.canvas))
        self.add_page_btn.set_sensitive(True)
        self.zoom_label.set_label(f"{round(self.canvas.zoom * 100)}%")
        self.status_zoom.set_label(f"{round(self.canvas.zoom * 100)}%")
        self._zoom_sync = True
        self.zoom_scale.set_value(self.canvas.zoom * 100)
        self._zoom_sync = False

    # ------------------------------------------------------------ status bar
    def _build_status(self) -> Gtk.Widget:
        """Word's status bar: where you are, how much is written, and the zoom."""
        bar = Gtk.Box(spacing=8)
        bar.add_css_class("statusbar")
        self.page_label = selectable(Gtk.Label(label=_("Page 1 of 1")))
        self.words_label = selectable(Gtk.Label(label=""))
        self.format_label = selectable(Gtk.Label(label="", ellipsize=3))  # paper and language, as Word's status bar
        for lab in (self.page_label, self.words_label, self.format_label):
            lab.add_css_class("tiny")
            bar.append(lab)
        bar.append(Gtk.Box(hexpand=True))
        out = big_button(_("Zoom out"), "remove", lambda: self.canvas.zoom_by(-1), _("Zoom out (Ctrl+scroll)"))
        self.zoom_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, MIN_ZOOM * 100, MAX_ZOOM * 100, 5)
        self.zoom_scale.set_size_request(120, -1)
        self.zoom_scale.set_draw_value(False)
        self.zoom_scale.set_tooltip_text(_("Zoom"))
        self.zoom_scale.update_property([Gtk.AccessibleProperty.LABEL], [_("Zoom")])
        self.zoom_scale.add_mark(100, Gtk.PositionType.BOTTOM, None)
        self._zoom_sync = False
        self.zoom_scale.connect("value-changed", self._on_zoom_scale)
        inn = big_button(_("Zoom in"), "add", lambda: self.canvas.zoom_by(1), _("Zoom in (Ctrl+scroll)"))
        self.status_zoom = Gtk.Button(label="100%", tooltip_text=_("Fit the page to the window"), focus_on_click=False)
        self.status_zoom.add_css_class("rb-big")
        self.status_zoom.connect("clicked", lambda *_: self.canvas.zoom_to_fit())
        for w in (out, self.zoom_scale, inn, self.status_zoom):
            bar.append(w)
        for w in (out, inn):
            _show_labels(w, False)
        self.canvas.get_vadjustment().connect("value-changed", lambda *_: self._update_page_label())
        self._count_soon()  # once the sheets are laid out
        return bar

    def _on_zoom_scale(self, scale: Gtk.Scale) -> None:
        if not self._zoom_sync:
            self.canvas.set_zoom(scale.get_value() / 100)

    def _update_page_label(self) -> None:
        count = max(1, len(self.canvas.sheets))
        self.page_label.set_label(_("Page {value} of {count}").format(value=min(self.canvas.sheet_in_view(), count), count=count))

    def _count_soon(self) -> None:
        if self._count_timer:
            GLib.source_remove(self._count_timer)
        self._count_timer = GLib.timeout_add(500, self._count_now)

    def _count_now(self) -> bool:
        self._count_timer = 0
        if self._closed:
            return False
        words = sum(len(re.findall(r"\w+", b.search_text())) for b in self.session.doc.blocks())
        self.words_label.set_label(ngettext("{n} word", "{n} words", words).format(n=words))
        lay = self.session.doc.layout
        self.format_label.set_label(f"{lay.page_size} {printing.ORIENTATIONS.get(lay.orientation, lay.orientation)}, {_('Romanian') if self.session.doc.locale == 'ro' else _('English')}")
        self._update_page_label()
        return False

    # ------------------------------------------------------------ spelling
    def _spell_soon(self) -> None:
        if self._spell_timer:
            GLib.source_remove(self._spell_timer)
        self._spell_timer = GLib.timeout_add(700, self._spell_now)

    def _spell_now(self) -> bool:
        self._spell_timer = 0
        self.refresh_spelling()
        return False

    def refresh_spelling(self) -> None:
        """Re-underline mistakes on the page (cheap when the dictionary isn't loaded: it clears them)."""
        if self._closed:
            return
        self.spelling.refresh()
        spellui.mark_all(self.canvas, self.spelling.checker)
        if self.spell_panel.active and not self.spell_panel.findings and not self.spell_panel.busy:
            self.spell_panel.refresh()  # the dictionary has just finished loading

    def _remember_panel_width(self, width: int) -> None:
        self.app.settings.panel_width = str(width)
        self.app.settings.save()

    def show_spelling(self) -> None:
        self.set_spelling(True)

    def set_spelling(self, show: bool) -> None:
        if self.spell_btn.get_active() != show:
            self.spell_btn.set_active(show)
            return
        if show and self.preview_btn.get_active():
            self.preview_btn.set_active(False)
        if show:
            self.side.set_visible_child_name("spelling")
        if show or self.side.get_visible_child_name() == "spelling":
            self.split.set_show_sidebar(show)
        self.spell_panel.set_active(show)

    def apply_spelling(self, fix) -> int:
        """Run a batch of text fixes as one undo step, and redraw the text they changed."""
        n = fix()
        self.session.changed(None)
        self.canvas.rebuild()
        self.refresh_spelling()
        return n

    def reveal(self, block) -> None:
        """Select a block, scroll to it and flash it."""
        def go() -> bool:
            slot = self.canvas.slots.get(block.id)
            if slot is not None:
                self.canvas.select(slot.block)
                self.canvas._scroll_to(slot)
                slot.add_css_class("flash")
                GLib.timeout_add(1800, lambda: (slot.remove_css_class("flash"), False)[1])
            return False

        GLib.timeout_add(80, go)

    def set_guides(self, shown: bool) -> None:
        self.app.settings.guides = "" if shown else "0"
        self.app.settings.save()
        self.canvas.set_guides(shown)

    def set_preview(self, show: bool) -> None:
        if self.preview_btn.get_active() != show:
            self.preview_btn.set_active(show)
            return
        if show and self.spell_btn.get_active():
            self.spell_btn.set_active(False)
        if show:
            self.side.set_visible_child_name("preview")
        if show or self.side.get_visible_child_name() == "preview":
            self.split.set_show_sidebar(show)
        self.preview.set_active(show)

    def _set_title(self, text: str) -> None:
        if self._syncing_title:
            return
        self.session.doc.title = text or _("Untitled")
        self.session.changed("title")
        self.on_title(self.session.doc.title)

    def _update_buttons(self) -> None:
        self.undo_btn.set_sensitive(self.session.can_undo)
        self.redo_btn.set_sensitive(self.session.can_redo)

    # ------------------------------------------------------------ page setup popover
    def _build_properties(self) -> Gtk.Widget:
        doc, lib = self.session.doc, self.app.library
        layout = doc.layout
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=14, margin_bottom=14, margin_start=14, margin_end=14)
        box.set_size_request(320, -1)

        def put(attr: str, v) -> None:
            setattr(layout, attr, v)
            self.session.changed(f"layout:{attr}")
            GLib.idle_add(lambda: (self.canvas.rebuild(), False)[1])

        box.append(labeled(_("Paper"), dropdown([(s, s) for s in PAGE_SIZES], layout.page_size, lambda v: put("page_size", v))))
        box.append(labeled(_("Orientation"), segmented([("portrait", _("Portrait"), ""), ("landscape", _("Landscape"), "")],
                                                    layout.orientation, lambda v: put("orientation", v))))
        box.append(labeled(_("Copies per sheet"), spin(layout.copies_per_page, 1, 4, 1, lambda v: put("copies_per_page", int(v)))))

        box.append(labeled(_("Language and number format"), dropdown([("en", _("English")), ("ro", _("Română"))], doc.locale,
                                                                   self.set_locale)))

        from ...spelling import store as spell_store
        from ...spelling.names import display_name

        spell_opts = [("auto", _("Match the language above")), ("off", _("Off"))] + \
            [(i, display_name(i)) for i in sorted(spell_store.installed(), key=display_name)]

        def set_spelling(v: str) -> None:
            if v == "auto":
                doc.meta.pop("spelling", None)
            else:
                doc.meta["spelling"] = v
            self.session.changed("spelling-language")
            self.spelling.refresh()

        box.append(labeled(_("Spelling dictionary"), dropdown(spell_opts, doc.meta.get("spelling", "auto"), set_spelling)))

        heads = [("", _("None"))] + [(lh.id, lh.name or _("Untitled")) for lh in lib.list_letterheads()]

        def set_lh(v: str) -> None:
            doc.letterhead_id = v or None
            self.session.changed("letterhead")
            GLib.idle_add(lambda: (self.canvas.rebuild(), False)[1])

        box.append(labeled(_("Template"), dropdown(heads, doc.letterhead_id or "", set_lh)))

        # margins: the template's, until changed here or by dragging the dashed lines on the page
        margins = Gtk.Box(spacing=6, homogeneous=True)
        shown = self.canvas.metrics.margins_mm

        def set_margin(i: int, value: float) -> None:
            m = list(self.canvas.metrics.margins_mm if not layout.own_margins else layout.margins_mm)
            m[i] = value
            layout.margins_mm, layout.own_margins = tuple(m), True
            self.session.changed("margins")
            self.canvas.rebuild()

        for i, name in ((0, _("Top")), (2, _("Bottom")), (3, _("Left")), (1, _("Right"))):
            margins.append(labeled(name, spin(shown[i], 0, 100, 0.5, lambda v, i=i: set_margin(i, v), digits=1)))
        box.append(labeled(_("Margins (mm)"), margins))
        if layout.own_margins and doc.letterhead_id:
            reset = Gtk.Button(label=_("Use the template's margins"), halign=Gtk.Align.START)
            reset.add_css_class("text")
            reset.connect("clicked", lambda *_: self.reset_margins())
            box.append(reset)
        return box

    def _choices(self, items: list[tuple[str, tuple[str, object]]]) -> Gtk.Popover:
        """A drop-down list for the quick buttons (Margins, Orientation, Size, Copies, Language); the current one ticked."""
        pop = Gtk.Popover()

        def current(attr: str):
            if attr == "locale":
                return self.session.doc.locale
            value = self.canvas.metrics.margins_mm if attr == "margins" else getattr(self.session.doc.layout, attr)
            return tuple(value) if attr == "margins" else value

        def more() -> None:
            GLib.idle_add(lambda: (self.props_btn.popup(), False)[1])

        def fill(p: Gtk.Popover) -> None:
            rows = [(name, lambda a=attr, v=value: self.set_layout(a, v),
                     current(attr) == (tuple(value) if attr == "margins" else value)) for name, (attr, value) in items]
            p.set_child(self._rows(p, [*rows, None, (_("More page settings…"), more, False)]))

        pop.connect("show", fill)
        return pop

    # ------------------------------------------------------------ page background (core/decor.py)
    def set_decor(self, key: str, value) -> None:
        layout = self.session.doc.layout
        decor = dict(layout.decor or {})
        if value is None:
            decor.pop(key, None)
        else:
            decor[key] = value
        layout.decor = clean_decor(decor)
        self.session.changed(f"decor:{key}")
        self.canvas.rebuild()

    def _rows(self, pop: Gtk.Popover, rows: list) -> Gtk.Widget:
        """Menu rows (label, action, ticked); None = a separator."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)
        for row in rows:
            if row is None:
                box.append(Gtk.Separator(margin_top=2, margin_bottom=2))
                continue
            label, fn, ticked = row
            inner = Gtk.Box(spacing=8)
            tick = icon("check")
            tick.set_opacity(1 if ticked else 0)
            inner.append(tick)
            inner.append(Gtk.Label(label=label, xalign=0, hexpand=True))
            b = Gtk.Button(child=inner)
            b.add_css_class("menu-row")
            b.update_property([Gtk.AccessibleProperty.LABEL], [label + (" (chosen)" if ticked else "")])
            b.connect("clicked", lambda *_, f=fn: (pop.popdown(), f()))
            box.append(b)
        return box

    def _watermark_menu(self, pop: Gtk.Popover) -> Gtk.Widget:
        now = (self.session.doc.layout.decor or {}).get("watermark")
        text = now["text"] if now else ""
        diagonal = now["diagonal"] if now else True

        def put(words: str, slant: bool = diagonal) -> None:
            self.set_decor("watermark", {"text": words, "diagonal": slant, "color": "#888888", "opacity": 0.18})

        def custom() -> None:
            from ..dialogs import ask_text
            ask_text(self.get_root(), _("Watermark text"), text or "", _("Use"), lambda t: t.strip() and put(t.strip()),
                     placeholder="DRAFT")

        rows = [(w, lambda w=w: put(w), text == w) for w in ("DRAFT", "CONFIDENTIAL", "COPY", "SAMPLE", "URGENT")]
        rows += [(_("Custom text…"), custom, bool(text) and text not in ("DRAFT", "CONFIDENTIAL", "COPY", "SAMPLE", "URGENT"))]
        if now:
            rows += [None, (_("Diagonal"), lambda: put(text, True), diagonal), (_("Across"), lambda: put(text, False), not diagonal),
                     None, (_("Remove watermark"), lambda: self.set_decor("watermark", None), False)]
        return self._rows(pop, rows)

    def _color_menu(self, pop: Gtk.Popover) -> Gtk.Widget:
        now = (self.session.doc.layout.decor or {}).get("color", "")
        grid = Gtk.Grid(margin_top=8, margin_bottom=8, margin_start=8, margin_end=8, row_spacing=4, column_spacing=4)
        for i, (name, color) in enumerate(PAGE_COLORS):
            swatch = Gtk.DrawingArea(content_width=28, content_height=28)
            swatch.set_draw_func(lambda _a, cr, w, h, c=color: _swatch(cr, w, h, c))
            b = Gtk.Button(child=swatch, tooltip_text=name)
            b.add_css_class("rb-swatch")
            if color == now or (not color and not now):
                b.add_css_class("chosen")
            b.update_property([Gtk.AccessibleProperty.LABEL], [name])
            b.connect("clicked", lambda *_, c=color: (pop.popdown(), self.set_decor("color", c or None)))
            grid.attach(b, i % 5, i // 5, 1, 1)
        return grid

    def _border_menu(self, pop: Gtk.Popover) -> Gtk.Widget:
        now = (self.session.doc.layout.decor or {}).get("border")
        kinds = [(_("Thin line"), {"width": 0.4, "style": "solid"}), (_("Thick line"), {"width": 1.5, "style": "solid"}),
                 (_("Double line"), {"width": 1.2, "style": "double"}), (_("Dashed"), {"width": 0.5, "style": "dashed"}),
                 (_("Dotted"), {"width": 0.8, "style": "dotted"})]
        rows = [(_("None"), lambda: self.set_decor("border", None), not now)]
        rows += [(name, lambda k=k: self.set_decor("border", {**k, "color": "#000000", "inset": 8.0}),
                  bool(now) and now["style"] == k["style"] and abs(now["width"] - k["width"]) < 0.01) for name, k in kinds]
        return self._rows(pop, rows)

    def set_locale(self, value: str) -> None:
        self.session.doc.locale = value
        self.session.changed("locale")
        self._ctx = self.canvas.ctx = self._make_ctx()
        GLib.idle_add(lambda: (self.canvas.rebuild(), False)[1])

    def set_layout(self, attr: str, value) -> None:
        layout = self.session.doc.layout
        if attr == "locale":  # (the Review tab's Language menu)
            self.set_locale(value)
            return
        if attr == "margins":
            layout.margins_mm, layout.own_margins = tuple(value), True
        else:
            setattr(layout, attr, value)
        self.session.changed(f"layout:{attr}")
        self.canvas.rebuild()

    def reset_margins(self) -> None:
        self.session.doc.layout.own_margins = False
        self.session.changed("margins-reset")
        self.canvas.rebuild()
        self.props_btn.popdown()

    # ------------------------------------------------------------ finding
    def highlight(self, query: str) -> None:
        """Scroll to the first block that matches a search query and flash it."""
        def fold(t: str) -> str:
            return "".join(c for c in unicodedata.normalize("NFKD", t.casefold()) if not unicodedata.combining(c))

        words = [fold(w) for w in re.findall(r"\w+", query)]
        if not words:
            return
        for block in self.session.doc.blocks():
            text = fold(block.search_text())
            if all(w in text for w in words):
                self.reveal(block)
                return

    # ------------------------------------------------------------ export and print
    def _numbers_menu(self, pop: Gtk.Popover) -> Gtk.Widget:
        """Insert > Page numbers: on or off for the whole document, and the first number."""
        c = self.canvas
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=6)
        if not c.has_numbers():
            label, act = _("Add page numbers"), c.add_numbers
        elif self.session.doc.layout.number:
            label, act = _("Remove page numbers"), c.reset_number
        else:  # the template's own numbers
            label, act = _("Change them in the template…"), lambda: self.get_root().show_templates()
        b = Gtk.Button(label=label)
        b.add_css_class("menu-row")
        b.get_child().set_xalign(0)
        b.connect("clicked", lambda *_: (pop.popdown(), act()))
        box.append(b)
        line = Gtk.Box(spacing=8, margin_start=12, margin_end=8, margin_top=4)
        line.append(Gtk.Label(label=_("Start at"), hexpand=True, xalign=0))
        spin = Gtk.SpinButton.new_with_range(0, 100000, 1)
        calm(spin).set_value(self.session.doc.layout.number_start)
        spin.update_property([Gtk.AccessibleProperty.LABEL], [_("First page number")])
        spin.connect("value-changed", lambda w: c._set_number_start(w.get_value_as_int()))
        line.append(spin)
        box.append(line)
        hint = selectable(Gtk.Label(label=_("Right-click a page for more: hide one page's number, start numbering there"),
                                    wrap=True, max_width_chars=30, xalign=0, margin_start=12, margin_end=12, margin_top=6))
        hint.add_css_class("dim")
        hint.add_css_class("small")
        box.append(hint)
        return box

    def show_export(self, mode: str = "filled") -> ExportDialog:
        dialog = ExportDialog(self, mode)
        dialog.present(self.get_root())
        return dialog

    def save_pdf(self, path: Path, mode: str = "filled", options: ExportOptions | None = None) -> None:
        def done(pdf, _pages, error) -> None:
            if error or pdf is None:
                self.toast(_("Export failed: {error}").format(error=error))
                return
            try:
                path.write_bytes(pdf)
            except OSError as e:
                self.toast(_("Can't write {name}: {strerror}").format(name=path.name, strerror=e.strerror))
                return
            self.toast(_("Saved"), path)
            if not self._closed:
                self.session.doc.meta["exported_to"] = str(path)  # shown under Details
                self.session.changed("exported")

        render_async(self.app.library.path, self.session.doc.to_dict(), mode, done, options=options)

    def print_doc(self, mode: str, action=Gtk.PrintOperationAction.PRINT_DIALOG, export_path: str | None = None,
                  options: ExportOptions | None = None) -> None:
        doc = self.session.doc

        def done(pdf, _pages, error) -> None:
            if error or pdf is None:
                self.toast(_("Can't print: {error}").format(error=error))
                return
            printing.print_pdf(self.get_root(), pdf, doc.title or _("Formwork"), doc.layout.page_size, doc.layout.orientation,
                               on_done=lambda r: r == "error" and self.toast(_("Printing failed")),
                               action=action, export_path=export_path)

        render_async(self.app.library.path, doc.to_dict(), mode, done, options=options)
