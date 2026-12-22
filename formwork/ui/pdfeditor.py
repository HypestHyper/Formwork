"""The PDF editor (Acrobat-style): view a PDF, mark it up, fill and sign it, rearrange its pages, redact,
then save a new PDF or print. The original file is never changed; what was done is kept as PdfEdits.

Layout: ribbon (Home, Comment, Fill & Sign, Pages, Protect, View), page thumbnails on the left, the pages
in the middle, the form fields on the right when the PDF has any, and a status bar.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Adw, Gdk, GdkPixbuf, GLib, Gtk, Poppler  # noqa: E402
from ..i18n import _, ngettext

NO_WIDGETS = Poppler.RenderAnnotsFlags.ALL & ~Poppler.RenderAnnotsFlags.WIDGET  # (needs Poppler 21.12)

import cairo  # noqa: E402

from ..core.compare import compare_pages  # noqa: E402
from ..core.library import Scan  # noqa: E402
from ..core.pdfedits import PdfEdits  # noqa: E402
from ..render.pdfmarks import NOTE_SIZE, draw_extras, draw_field_values, draw_mark, rotate_to_view, text_layout, to_stored  # noqa: E402
from ..render.pdfout import SaveOptions, build_pdf, form_fields, normalize  # noqa: E402
from . import dialogs, printing  # noqa: E402
from .icons import icon  # noqa: E402
from .pdfview import open_pdf  # noqa: E402
from .ribbon import Ribbon, _show_labels, big_button, big_menu_button  # noqa: E402
from .selectable import selectable  # noqa: E402
from .signature import choose_picture, signature_popover  # noqa: E402
from .editor.widgets import entry  # noqa: E402

SAVE_MS = 800
GAP = 16
THUMB_W = 110
UNDO_KEPT = 100
COLORS = ["#c00000", "#0b61a4", "#1e7a34", "#000000", "#d96a00", "#6a1b9a"]  # the ink- swatches in style.py
STAMPS = [_("Approved"), _("Received"), _("Paid"), _("Draft"), _("Confidential"), _("Rejected")]
BOX_KINDS = ("text", "image", "stamp", "rect", "ellipse", "whiteout", "redact", "field")
DRAG_TOOLS = ("rect", "ellipse", "line", "arrow", "whiteout", "redact", "field-text", "field-multiline", "field-check",
              "crop")
FIELD_SIZES = {"text": (180, 20), "multiline": (240, 60), "check": (14, 14)}  # a click without dragging
TEXT_TOOLS = ("highlight", "underline", "strike")
MARK_NAMES = {"highlight": _("Highlight"), "underline": _("Underline"), "strike": _("Strike-out"), "note": _("Note"), "text": _("Text"),
              "ink": _("Drawing"), "rect": _("Rectangle"), "ellipse": _("Ellipse"), "line": _("Line"), "arrow": _("Arrow"), "stamp": _("Stamp"),
              "image": _("Picture"), "check": _("Tick")}
MARK_ICONS = {"highlight": "ink_highlighter", "underline": "format_underlined", "strike": "format_strikethrough",
              "note": "sticky_note_2", "text": "text_fields", "ink": "ink_pen", "rect": "rectangle", "ellipse": "circle",
              "line": "horizontal_rule", "arrow": "north_east", "stamp": "verified", "image": "image", "check": "check_box"}
HANDLE = 7  # px


def _measure_text(m: dict) -> float:
    """Height of a text mark at its wrap width, in points."""
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
    layout = text_layout(cairo.Context(surf), m.get("text", "") or " ", m.get("size", 11) or 11, m.get("w") or None)
    return layout.get_pixel_extents()[1].height


def _field_of(m: dict, i: int) -> dict:
    """A new field (a mark) as the form panel lists the PDF's own fields."""
    kind = "check" if m["ftype"] == "check" else "text"
    return {"name": m["text"], "kind": kind, "value": "", "choices": [], "spots": [(i, (m["x"], m["y"], m["w"], m["h"]))],
            "on": ["/Yes"] if kind == "check" else [], "label": ""}


def bbox(m: dict) -> tuple[float, float, float, float]:
    """A mark's bounds in stored-page points: x, y, w, h (w, h >= 0)."""
    k = m["kind"]
    if k in TEXT_TOOLS:
        rs = m.get("rects") or [[0, 0, 0, 0]]
        x0, y0 = min(r[0] for r in rs), min(r[1] for r in rs)
        return x0, y0, max(r[0] + r[2] for r in rs) - x0, max(r[1] + r[3] for r in rs) - y0
    if k == "ink":
        ps = m.get("points") or [[0, 0]]
        x0, y0 = min(p[0] for p in ps), min(p[1] for p in ps)
        return x0, y0, max(p[0] for p in ps) - x0, max(p[1] for p in ps) - y0
    if k == "note":
        return m["x"], m["y"], NOTE_SIZE, NOTE_SIZE
    if k == "check":
        s = m.get("size", 14)
        return m["x"], m["y"], s, s
    x, y, w, h = m.get("x", 0), m.get("y", 0), m.get("w", 0), m.get("h", 0)
    return min(x, x + w), min(y, y + h), abs(w), abs(h)


def shift(m: dict, dx: float, dy: float) -> None:
    if "rects" in m:
        m["rects"] = [[r[0] + dx, r[1] + dy, r[2], r[3]] for r in m["rects"]]
    if "points" in m:
        m["points"] = [[p[0] + dx, p[1] + dy] for p in m["points"]]
    if "x" in m:
        m["x"] += dx
        m["y"] += dy


class PdfEditor(Gtk.Box):
    def __init__(self, app, scan: Scan, toast: Callable[[str], None], on_delete: Callable[[Scan], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app, self.scan, self.toast, self.on_delete = app, scan, toast, on_delete
        self.edits = PdfEdits.from_json(scan.edits)
        self.status = _("All changes saved")
        self.on_status: Callable[[str], None] = lambda _t: None
        self._undo: list[str] = []
        self._redo: list[str] = []
        self._save_timer = 0
        self._closed = False
        self.zoom, self.fit = 1.0, True
        self.tool = "select"
        self.color = COLORS[0]
        self.selected: str | None = None  # mark id
        self.text_sel: tuple[int, list, str] | None = None  # page, rects, text
        self._drag: dict | None = None
        self._docs: dict[str, Poppler.Document] = {}
        self._raw: dict[str, bytes] = {}
        self._fields: dict[str, list[dict]] = {}  # source asset -> fields
        self._raster: dict[tuple, cairo.ImageSurface] = {}
        self._pix: dict[str, GdkPixbuf.Pixbuf | None] = {}
        self.areas: list[Gtk.DrawingArea] = []

        self.ribbon = self._build_ribbon()
        self.append(self.ribbon)

        self.thumbs = Gtk.ListBox(selection_mode=Gtk.SelectionMode.MULTIPLE, activate_on_single_click=True)
        self.thumbs.add_css_class("pdf-thumbs")
        self.thumbs.connect("row-activated", lambda _l, row: self.scroll_to(row.index))
        self.thumb_scroll = Gtk.ScrolledWindow(child=self.thumbs, hscrollbar_policy=Gtk.PolicyType.NEVER, width_request=THUMB_W + 40)
        self.thumb_scroll.add_css_class("pdf-rail")

        self.column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=GAP, halign=Gtk.Align.CENTER,
                              margin_top=GAP, margin_bottom=GAP)
        self.scroller = Gtk.ScrolledWindow(child=self.column, hexpand=True, vexpand=True)
        self.scroller.add_css_class("pg-desk")
        self.scroller.get_child().set_scroll_to_focus(False)  # clicking a tall page must not jump to its end
        self.scroller.get_vadjustment().connect("value-changed", lambda *_: self._update_status())
        self._seen_width = 0
        self.scroller.add_tick_callback(self._watch_width)  # fit to width whenever the window is resized
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", self._on_wheel)
        self.scroller.add_controller(wheel)

        self._listed_fields: list[str] = []
        self.fields_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=12,
                                  margin_start=12, margin_end=12)
        self.fields_panel = Gtk.ScrolledWindow(child=self.fields_box, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        # Acrobat's right pane: every tool by task, the comments list, the form fields
        self.side_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.side_stack.add_titled(self._tools_pane(), "tools", _("All tools"))
        self.comments_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=10, margin_bottom=12,
                                    margin_start=10, margin_end=10)
        self.side_stack.add_titled(Gtk.ScrolledWindow(child=self.comments_box, hscrollbar_policy=Gtk.PolicyType.NEVER),
                                   "comments", _("Comments"))
        self.side_stack.add_titled(self.fields_panel, "fields", _("Form"))
        self.bookmarks_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=10, margin_bottom=12,
                                     margin_start=10, margin_end=10)
        self.side_stack.add_titled(Gtk.ScrolledWindow(child=self.bookmarks_box, hscrollbar_policy=Gtk.PolicyType.NEVER),
                                   "bookmarks", _("Bookmarks"))
        self.side_stack.connect("notify::visible-child-name", lambda *_: self._fill_side())
        switcher = Gtk.StackSwitcher(stack=self.side_stack, margin_top=8, margin_start=8, margin_end=8)
        switcher.add_css_class("pdf-switch")
        self.side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=272, hexpand=False)  # (never takes the pages' room)
        self.side.add_css_class("pdf-side")
        self.side.append(switcher)
        self.side.append(self.side_stack)

        self.find_entry = Gtk.SearchEntry(placeholder_text=_("Find in this PDF"), width_chars=30)
        self.find_entry.connect("activate", lambda *_: self.find_next())
        self.find_entry.connect("search-changed", lambda *_: self.find(self.find_entry.get_text()))
        self.find_entry.connect("stop-search", lambda *_: self.findbar.set_search_mode(False))
        self.find_count = selectable(Gtk.Label(label=""))
        self.find_count.add_css_class("tiny")
        fb = Gtk.Box(spacing=8)
        fb.append(self.find_entry)
        fb.append(self.find_count)
        self.findbar = Gtk.SearchBar(child=fb, show_close_button=True)
        self.findbar.connect_entry(self.find_entry)
        self.hits: list[tuple[int, list]] = []
        self._hit_at = -1
        middle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        middle.append(self.findbar)
        middle.append(self.scroller)
        body = Gtk.Box(vexpand=True)
        body.append(self.thumb_scroll)
        body.append(middle)
        body.append(self.side)
        self.append(body)
        self.append(self._build_status())

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.rebuild()
        self.tool_buttons["select"].set_active(True)
        self.set_tool("select")
        self._update_buttons()
        if self.all_fields():
            self.show_fields(True)
        else:
            self.side_stack.set_visible_child_name("tools")

    # ------------------------------------------------------------ sources
    def _source(self, src: str) -> Poppler.Document | None:
        if not src:
            return None
        if src not in self._docs:
            self._raw[src] = self.app.library.get_asset(src)[2]
            self._docs[src] = open_pdf(self._raw[src])
            try:
                self._fields[src] = form_fields(self._raw[src])
            except Exception:  # noqa: BLE001 - a PDF pypdf can't read fields from still shows
                self._fields[src] = []
        return self._docs[src]

    def _load(self, src: str) -> bytes:
        self._source(src)
        return self._raw[src]

    def all_fields(self) -> list[dict]:
        out, seen = [], set()
        for p in self.edits.pages:
            if p["src"] and self._source(p["src"]) is not None:
                for f in self._fields.get(p["src"], []):
                    if f["name"] not in seen:
                        seen.add(f["name"])
                        if "title" not in f:
                            f["title"] = self._field_title(f, p["src"])
                        out.append(f)
        for i, p in enumerate(self.edits.pages):  # fields added here (Prepare form)
            for m in p["marks"]:
                if m["kind"] == "field" and m["text"] not in seen:
                    seen.add(m["text"])
                    out.append(_field_of(m, i))
        return out

    def _field_title(self, f: dict, src: str) -> str:
        """What to call a field: its tooltip, a readable name, else the words printed just before it on the page
        (many PDFs name fields with codes like 15a0d4…)."""
        def readable(text: str) -> bool:
            return bool(re.search(r"[^\W\d_]{2}", text)) and not re.fullmatch(r"[0-9a-fA-F_-]{12,}", text)

        name = f["name"].rsplit(".", 1)[-1].strip()
        for text in (f.get("label", "").strip(), name):
            if readable(text):
                return text
        doc = self._source(src)
        if doc is not None and f["spots"]:
            n, (x, y, w, h) = f["spots"][0]
            try:
                page = doc.get_page(n)
                for x1, y1, x2, y2 in ((x - 180, y - 2, x - 1, y + h + 2), (x, y - 18, x + w, y)):  # left, then above
                    r = Poppler.Rectangle()
                    r.x1, r.y1, r.x2, r.y2 = x1, y1, x2, y2
                    words = (page.get_selected_text(Poppler.SelectionStyle.WORD, r) or "").strip().splitlines()
                    if words and words[-1].strip(" :._"):
                        return words[-1].strip(" :._")[-40:]
            except (GLib.Error, IndexError, TypeError):
                pass
            return _("Field on page {value}").format(value=n + 1)
        return name or _("Field")

    def _spots(self, i: int) -> list[tuple[dict, int, tuple]]:
        """The form fields drawn on page i: (field, which widget, rect)."""
        p = self.edits.pages[i]
        added = [(_field_of(m, i), 0, (m["x"], m["y"], m["w"], m["h"])) for m in p["marks"] if m["kind"] == "field"]
        if not p["src"] or self._source(p["src"]) is None:
            return added
        return [(f, k, rect) for f in self._fields.get(p["src"], []) for k, (n, rect) in enumerate(f["spots"])
                if n == p["n"]] + added

    def picture(self, m: dict, scale: float = 1.0) -> GdkPixbuf.Pixbuf | None:
        key = f"{m.get('asset')}@{scale}"
        if key not in self._pix:
            try:
                _name, mime, data = self.app.library.get_asset(m.get("asset", ""))
                loader = GdkPixbuf.PixbufLoader()
                if "svg" in mime and scale != 1:
                    loader.connect("size-prepared", lambda ld, w, h: ld.set_size(int(w * scale), int(h * scale)))
                loader.write(data)
                loader.close()
                self._pix[key] = loader.get_pixbuf()
            except (KeyError, GLib.Error):
                self._pix[key] = None
        return self._pix[key]

    # ------------------------------------------------------------ ribbon
    def _tool_button(self, group, label: str, ic: str, tool: str, tip: str, large: bool = False) -> Gtk.ToggleButton:
        b = big_button(label, ic, None, tip, toggle=True, large=large)
        if self._first_tool is None:
            self._first_tool = b
        else:
            b.set_group(self._first_tool)
        b.connect("toggled", lambda w: w.get_active() and self.set_tool(tool))
        self.tool_buttons[tool] = b
        group.add(b)
        return b

    def _build_ribbon(self) -> Ribbon:
        r = Ribbon()
        self.tool_buttons: dict[str, Gtk.ToggleButton] = {}
        self._first_tool = None
        r.add_file_button(lambda: self.get_root().show_home())
        self.title_entry = entry(self.scan.title, self._set_title, _("PDF title"), "doc-title", width_chars=2,
                                 max_width_chars=40, hexpand=False, xalign=0.5)  # (shown in the title bar)
        self.title_entry.set_valign(Gtk.Align.CENTER)
        save = Gtk.Button(tooltip_text=_("Save as a new PDF (Ctrl+Shift+S)"), focus_on_click=False)
        inner = Gtk.Box(spacing=6)
        inner.append(icon("save"))
        lab = Gtk.Label(label=_("Save PDF"))
        lab.add_css_class("rb-label")
        inner.append(lab)
        save.set_child(inner)
        save.add_css_class("rb-primary")
        save.connect("clicked", lambda *_: self.save_dialog())
        r.end.append(save)
        self.save_btn = save

        # Home
        edit = r.add_group("edit", _("Undo"), tab="home")
        self.undo_btn = big_button(_("Undo"), "undo", self.undo, _("Undo (Ctrl+Z)"))
        self.redo_btn = big_button(_("Redo"), "redo", self.redo, _("Redo (Ctrl+Shift+Z)"))
        edit.add(self.undo_btn)
        edit.add(self.redo_btn)
        tools = r.add_group("tools", _("Tools"), labelled=True, tab="home")
        self._tool_button(tools, _("Select"), "arrow_selector_tool", "select",
                          _("Select text to copy or mark, or click a mark to move it (Escape)"), large=True)
        tools.add(big_button(_("Copy"), "content_copy", self.copy_text, _("Copy the selected text (Ctrl+C)")))
        quick = r.add_group("quick", _("Common tools"), tab="home")
        quick.add(big_button(_("Highlight"), "ink_highlighter", lambda: self.use_tool("highlight"), _("Highlight text"), large=True))
        quick.add(big_button(_("Add text"), "text_fields", lambda: self.use_tool("text"), _("Type text anywhere on the page"), large=True))
        quick.add(big_button(_("Comment"), "sticky_note_2", lambda: self.use_tool("note"), _("Add a sticky-note comment"), large=True))
        quick.add(big_menu_button(_("Sign"), "signature", signature_popover(self.app.library, self.place_picture, self, self.toast),
                                  tooltip=_("Place a signature"), large=True))
        pages = r.add_group("home-pages", _("Pages"), tab="home")
        pages.add(big_button(_("Organize"), "note_stack", lambda: self.ribbon.show_tab("pages"), _("Rotate, reorder, delete, insert"), large=True))
        pages.add(big_button(_("Combine"), "merge", self.insert_file, _("Add the pages of another PDF"), large=True))
        out = r.add_group("home-out", _("Share"), tab="home")
        out.add(big_button(_("Print"), "print", self.print_pdf, _("Print (Ctrl+P)"), large=True))
        out.add(big_button(_("Protect"), "lock", lambda: self.save_dialog(password=True), _("Save a copy that needs a password")))
        out.add(big_button(_("Compress"), "compress", lambda: self.save_dialog(compress=True), _("Save a smaller copy")))

        # Comment
        r.add_tab("comment", _("Comment"))
        mark = r.add_group("markup", _("Text"), labelled=True)
        self._tool_button(mark, _("Highlight"), "ink_highlighter", "highlight", _("Drag over text to highlight it"))
        self._tool_button(mark, _("Underline"), "format_underlined", "underline", _("Drag over text to underline it"))
        self._tool_button(mark, _("Strike out"), "format_strikethrough", "strike", _("Drag over text to strike it out"))
        notes = r.add_group("notes", _("Notes"), labelled=True)
        self._tool_button(notes, _("Note"), "sticky_note_2", "note", _("Click to add a comment (a sticky note)"), large=True)
        self._tool_button(notes, _("Text box"), "text_fields", "text", _("Click to type text on the page"), large=True)
        draw = r.add_group("draw", _("Draw"), labelled=True)
        self._tool_button(draw, _("Pen"), "ink_pen", "ink", _("Draw freehand"), large=True)
        self._tool_button(draw, _("Rectangle"), "rectangle", "rect", _("Drag to draw a rectangle"))
        self._tool_button(draw, _("Ellipse"), "circle", "ellipse", _("Drag to draw an ellipse"))
        self._tool_button(draw, _("Line"), "horizontal_rule", "line", _("Drag to draw a line"))
        self._tool_button(draw, _("Arrow"), "north_east", "arrow", _("Drag to draw an arrow"))
        style = r.add_group("style", _("Colour"), labelled=True)
        style.add(self._color_menu())
        style.add(big_button(_("Delete"), "delete", self.delete_selected, _("Delete the selected mark (Delete)")))
        style.add(big_button(_("All comments"), "chat", lambda: self.show_side("comments"), _("List every comment and mark")))

        # Fill & Sign
        r.add_tab("fill", _("Fill & Sign"))
        fill = r.add_group("fill", _("Fill"), labelled=True)
        self._tool_button(fill, _("Text"), "text_fields", "text", _("Click where the text goes"))
        self._tool_button(fill, _("Tick"), "check_box", "check", _("Click to put a tick mark"))
        self._tool_button(fill, _("Date"), "calendar_today", "date", _("Click to put today's date"))
        sign = r.add_group("sign", _("Sign"), labelled=True)
        sign.add(big_menu_button(_("Signature"), "signature", signature_popover(self.app.library, self.place_picture, self, self.toast),
                                 tooltip=_("Place a saved signature, or draw a new one"), large=True))
        sign.add(big_button(_("Picture"), "image", lambda: choose_picture(self, self.place_picture, self.toast),
                            _("Place a picture (a stamp or a logo)"), large=True))
        stamp = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        for text in STAMPS:
            b = Gtk.Button(label=text)
            b.add_css_class("menu-row")
            b.connect("clicked", lambda *_, t=text: (stamp.popdown(), self.use_tool("stamp", t)))
            box.append(b)
        own = Gtk.Button(label=_("Your own text…"))
        own.add_css_class("menu-row")
        own.connect("clicked", lambda *_: (stamp.popdown(), dialogs.ask_text(self.get_root(), "Stamp text", "", "Use",
                                                                             lambda t: t and self.use_tool("stamp", t))))
        box.append(own)
        stamp.set_child(box)
        sign.add(big_menu_button(_("Stamp"), "verified", stamp, tooltip=_("Stamp the page: Approved, Paid, Draft…"), large=True))
        hidden = Gtk.ToggleButton()  # the stamp tool has a menu, not a button: this keeps the tool buttons exclusive
        hidden.set_group(self._first_tool)
        hidden.connect("toggled", lambda w: w.get_active() and self.set_tool("stamp"))
        self.tool_buttons["stamp"] = hidden
        form = r.add_group("form", _("Form"), labelled=True)
        self.fields_btn = big_button(_("Form fields"), "input", None, _("Fill in the PDF's form fields"), toggle=True, large=True)
        self.fields_btn.connect("toggled", lambda b: self.show_fields(b.get_active()))
        form.add(self.fields_btn)
        prep = r.add_group("prepare", _("Prepare form"), labelled=True)
        self._tool_button(prep, _("Text field"), "text_fields", "field-text",
                          _("Drag (or click) to add a box people can type in"), large=True)
        self._tool_button(prep, _("Check box"), "check_box", "field-check", _("Click to add a box people can tick"))
        self._tool_button(prep, _("Text area"), "notes", "field-multiline", _("Drag to add a box for several lines"))

        # Pages
        r.add_tab("pages", _("Pages"))
        turn = r.add_group("turn", _("Rotate"), labelled=True)
        turn.add(big_button(_("Left"), "rotate_left", lambda: self.rotate(-90), _("Rotate the chosen pages left"), large=True))
        turn.add(big_button(_("Right"), "rotate_right", lambda: self.rotate(90), _("Rotate the chosen pages right"), large=True))
        order = r.add_group("order", _("Order"), labelled=True)
        order.add(big_button(_("Earlier"), "arrow_upward", lambda: self.move_pages(-1), _("Move the chosen pages earlier")))
        order.add(big_button(_("Later"), "arrow_downward", lambda: self.move_pages(1), _("Move the chosen pages later")))
        order.add(big_button(_("Delete"), "delete", self.delete_pages, _("Delete the chosen pages")))
        add = r.add_group("add", _("Add"), labelled=True)
        add.add(big_button(_("Blank page"), "note_add", self.insert_blank, _("Add a blank page after the current one"), large=True))
        add.add(big_button(_("Combine"), "merge", self.insert_file, _("Add the pages of another PDF (combine files)"), large=True))
        add.add(big_button(_("Extract"), "call_split", lambda: self.save_dialog(only_chosen=True),
                           _("Save the chosen pages as their own PDF (split)"), large=True))
        crop = r.add_group("crop", _("Crop"), labelled=True)
        self._tool_button(crop, _("Crop"), "crop", "crop", _("Drag a box round what to keep; the rest is cut off when saved"),
                          large=True)
        crop.add(big_button(_("Same on all"), "select_all", self.crop_all, _("Crop every page like the current one")))
        crop.add(big_button(_("Remove crop"), "crop_free", lambda: self.set_crop(self.chosen_pages(), None),
                            _("Show the chosen pages whole again")))
        extra = r.add_group("extras", _("Extras"), labelled=True)
        numbers = Gtk.Popover()
        numbers.connect("show", lambda p: p.set_child(self._numbers_panel()))
        extra.add(big_menu_button(_("Page numbers"), "tag", numbers, tooltip=_("Number the pages"), large=True))
        wm = Gtk.Popover()
        wm.connect("show", lambda p: p.set_child(self._watermark_panel()))
        extra.add(big_menu_button(_("Watermark"), "branding_watermark", wm, tooltip=_("Write a faint word across every page"), large=True))

        # Protect
        r.add_tab("protect", _("Protect"))
        hide = r.add_group("hide", _("Hide"), labelled=True)
        self._tool_button(hide, _("Redact"), "visibility_off", "redact",
                          _("Drag over what must go: it is blacked out and removed for good when you save"), large=True)
        self._tool_button(hide, _("White-out"), "ink_eraser", "whiteout", _("Drag to cover something with white"), large=True)
        lock = r.add_group("lock", _("Lock"), labelled=True)
        lock.add(big_button(_("Password"), "lock", lambda: self.save_dialog(password=True), _("Save a copy that needs a password to open"),
                            large=True))
        lock.add(big_button(_("Compress"), "compress", lambda: self.save_dialog(compress=True), _("Save a smaller copy"), large=True))

        # View
        r.add_tab("view", _("View"))
        zoom = r.add_group("zoom", _("Zoom"), labelled=True)
        zoom.add(big_button(_("Fit"), "fit_width", self.zoom_to_fit, _("Fit the page width to the window"), large=True))
        zoom.add(big_button(_("Zoom in"), "zoom_in", lambda: self.set_zoom(self.zoom * 1.2), _("Zoom in (Ctrl+scroll)")))
        zoom.add(big_button(_("Zoom out"), "zoom_out", lambda: self.set_zoom(self.zoom / 1.2), _("Zoom out (Ctrl+scroll)")))
        r.groups["tools"].add(big_button(_("Find"), "search", self.open_find, _("Find text in this PDF (Ctrl+F)")))
        show = r.add_group("show", _("Show"), labelled=True)
        self.thumbs_btn = big_button(_("Pages"), "note_stack", None, _("Show the page thumbnails"), toggle=True)
        self.thumbs_btn.set_active(True)
        self.thumbs_btn.connect("toggled", lambda b: self.thumb_scroll.set_visible(b.get_active()))
        show.add(self.thumbs_btn)
        self.side_btn = big_button(_("Tools pane"), "left_panel_open", None, _("Show the tools, comments and form pane"), toggle=True)
        self.side_btn.set_active(True)
        self.side_btn.connect("toggled", lambda b: self.side.get_visible() != b.get_active() and self.show_side(
            (self.side_stack.get_visible_child_name() or "tools") if b.get_active() else None))
        show.add(self.side_btn)
        show.add(big_button(_("Comments"), "chat", lambda: self.show_side("comments"), _("List every comment and mark")))
        show.add(big_button(_("Bookmarks"), "bookmark", lambda: self.show_side("bookmarks"), _("The PDF's bookmarks (its outline)")))
        show.add(big_button(_("Compare"), "compare", self.compare_file, _("See what text differs from another PDF")))
        show.add(big_button(_("Text"), "description", lambda: self.get_root().open_scan_text(self.scan.id),
                            _("The PDF's text, to read, search or copy")))
        show.add(big_button(_("Delete PDF"), "delete", lambda: self.on_delete(self.scan), _("Delete this PDF from the library")))
        r.show_tab("home")
        return r

    def _color_menu(self) -> Gtk.MenuButton:
        pop = Gtk.Popover()
        box = Gtk.Box(spacing=6, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
        for c in COLORS:
            b = Gtk.Button(tooltip_text=c)
            b.add_css_class("ink")
            b.add_css_class(f"ink-{c[1:]}")
            b.connect("clicked", lambda *_, c=c: (pop.popdown(), self.set_color(c)))
            box.append(b)
        pop.set_child(box)
        self.color_btn = big_menu_button(_("Colour"), "format_color_fill", pop, tooltip=_("Colour of new marks and of the selected one"))
        return self.color_btn

    def _numbers_panel(self) -> Gtk.Widget:
        from .editor.widgets import dropdown, labeled, spin

        num = dict(self.edits.numbers or {"on": False, "where": "bottom-center", "start": 1, "format": "{n}"})
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        on = Gtk.Switch(active=num.get("on", False), halign=Gtk.Align.START)

        def put(**kw):
            self._push()
            num.update(kw)
            self.edits.numbers = dict(num)
            self._changed()

        on.connect("notify::active", lambda s, _p: put(on=s.get_active()))
        box.append(labeled(_("Number the pages"), on))
        where = [("bottom-center", _("Bottom, centre")), ("bottom-right", _("Bottom, right")), ("bottom-left", _("Bottom, left")),
                 ("top-center", _("Top, centre")), ("top-right", _("Top, right")), ("top-left", _("Top, left"))]
        box.append(labeled(_("Where"), dropdown(where, num.get("where", "bottom-center"), lambda v: put(where=v, on=True))))
        styles = [("{n}", "1, 2, 3"), (_("Page {n}"), _("Page 1")), (_("Page {n} of {total}"), _("Page 1 of 9")), (_("{n} / {total}"), "1 / 9")]
        box.append(labeled(_("Style"), dropdown(styles, num.get("format", "{n}"), lambda v: put(format=v, on=True))))
        box.append(labeled(_("First number"), spin(num.get("start", 1), 0, 9999, 1, lambda v: put(start=int(v), on=True))))
        return box

    def _watermark_panel(self) -> Gtk.Widget:
        from .editor.widgets import labeled

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        text = Gtk.Entry(text=self.edits.watermark.get("text", ""), placeholder_text=_("e.g. COPY, DRAFT"))

        def apply(*_):
            self._push()
            t = text.get_text().strip()
            self.edits.watermark = {"text": t, "opacity": 0.15} if t else {}
            self._changed()

        text.connect("activate", apply)
        box.append(labeled(_("Watermark text (empty: none)"), text))
        ok = Gtk.Button(label=_("Apply"))
        ok.add_css_class("filled")
        ok.connect("clicked", apply)
        box.append(ok)
        return box

    def _build_status(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=8)
        bar.add_css_class("statusbar")
        self.page_label = selectable(Gtk.Label(label=""))
        self.page_label.add_css_class("tiny")
        bar.append(self.page_label)
        self.hint = selectable(Gtk.Label(label="", ellipsize=3, hexpand=True, xalign=0))
        self.hint.add_css_class("tiny")
        bar.append(self.hint)
        out = big_button(_("Zoom out"), "remove", lambda: self.set_zoom(self.zoom / 1.2), _("Zoom out"))
        inn = big_button(_("Zoom in"), "add", lambda: self.set_zoom(self.zoom * 1.2), _("Zoom in"))
        self.zoom_btn = Gtk.Button(label="100%", tooltip_text=_("Fit the page width to the window"), focus_on_click=False)
        self.zoom_btn.add_css_class("rb-big")
        self.zoom_btn.connect("clicked", lambda *_: self.zoom_to_fit())
        for w in (out, inn):
            _show_labels(w, False)
        for w in (out, self.zoom_btn, inn):
            bar.append(w)
        return bar

    # ------------------------------------------------------------ pages on screen
    def rebuild(self) -> None:
        """The page list changed (order, rotation, count): make the page and thumbnail widgets again."""
        while (c := self.column.get_first_child()) is not None:
            self.column.remove(c)
        self.thumbs.remove_all()
        self.areas = []
        for i in range(len(self.edits.pages)):
            area = Gtk.DrawingArea(halign=Gtk.Align.CENTER, focusable=True, accessible_role=Gtk.AccessibleRole.IMG)
            area.index = i
            area.add_css_class("pdf-page")
            area.set_draw_func(self._draw)
            area.update_property([Gtk.AccessibleProperty.LABEL], [_("Page {value} of {value2}").format(value=i + 1, value2=len(self.edits.pages))])
            drag = Gtk.GestureDrag()
            drag.connect("drag-begin", self._drag_begin, area)
            drag.connect("drag-update", self._drag_update, area)
            drag.connect("drag-end", self._drag_end, area)
            area.add_controller(drag)
            twice = Gtk.GestureClick()
            twice.connect("pressed", lambda g, n, x, y, a=area: n == 2 and self._double(a, x, y))
            area.add_controller(twice)
            self.column.append(area)
            self.areas.append(area)
            self.thumbs.append(self._thumb_row(i))
        self._size_areas()
        self._update_status()

    def _thumb_row(self, i: int) -> Gtk.ListBoxRow:
        w, h = self.edits.size(i)
        th = round(THUMB_W * h / w)
        area = Gtk.DrawingArea(content_width=THUMB_W, content_height=th, halign=Gtk.Align.CENTER)
        area.index = i
        area.add_css_class("pdf-thumb")
        area.set_draw_func(lambda a, cr, aw, ah: self._paint(cr, a.index, aw / self.edits.size(a.index)[0], thumb=True))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6, margin_bottom=6)
        box.append(area)
        lab = Gtk.Label(label=str(i + 1))
        lab.add_css_class("tiny")
        box.append(lab)
        row = Gtk.ListBoxRow(child=box)
        row.index = i
        row.update_property([Gtk.AccessibleProperty.LABEL], [_("Page {value}").format(value=i + 1)])
        # drag a thumbnail onto another to move the page there
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda _s, _x, _y, row=row: Gdk.ContentProvider.new_for_value(str(row.index)))
        row.add_controller(src)
        drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        drop.connect("drop", lambda _t, value, _x, y, row=row: self._dropped(int(value), row.index, y > row.get_height() / 2))
        row.add_controller(drop)
        return row

    def _dropped(self, frm: int, onto: int, after: bool) -> bool:
        chosen = self.chosen_pages()
        moving = chosen if frm in chosen else [frm]
        self._push()
        new = self.edits.move(moving, onto + (1 if after else 0))
        self._changed(structure=True)
        self.choose_pages(new)
        return True

    def _size_areas(self) -> None:
        for i, area in enumerate(self.areas):
            w, h = self.edits.size(i)
            area.set_content_width(round(w * self.zoom))
            area.set_content_height(round(h * self.zoom))
            area.queue_draw()

    def _watch_width(self, _w, _clock) -> bool:
        width = self.scroller.get_width()
        if width != self._seen_width:
            self._seen_width = width
            if self.fit:
                self.zoom_to_fit()
            self._update_status()
        return not self._closed

    def zoom_to_fit(self) -> None:
        self.fit = True
        width = self.scroller.get_width()
        if width > 50 and self.edits.pages:
            widest = max(self.edits.size(i)[0] for i in range(len(self.edits.pages)))
            z = max(0.2, min(3.0, (width - 2 * GAP - 20) / widest))
            if abs(z - self.zoom) > 0.01:
                self.zoom = z
                self._size_areas()
        self._update_status()

    def set_zoom(self, z: float) -> None:
        self.fit = False
        self.zoom = max(0.2, min(4.0, z))
        self._size_areas()
        self._update_status()

    def _on_wheel(self, ctrl, _dx: float, dy: float) -> bool:
        if ctrl.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self.set_zoom(self.zoom / 1.1 if dy > 0 else self.zoom * 1.1)
            return True
        return False

    def _tops(self) -> list[float]:
        """Where each page starts in the scrolled column (worked out from the sizes, not from layout)."""
        tops, y = [], GAP
        for i in range(len(self.edits.pages)):
            tops.append(y)
            y += round(self.edits.size(i)[1] * self.zoom) + GAP
        return tops

    def page_in_view(self) -> int:
        adj = self.scroller.get_vadjustment()
        middle = adj.get_value() + adj.get_page_size() / 2
        return max(0, sum(1 for t in self._tops() if t <= middle) - 1)

    def scroll_to(self, i: int) -> None:
        if not 0 <= i < len(self.areas):
            return
        self.scroller.get_vadjustment().set_value(self._tops()[i] - GAP)
        self.areas[i].grab_focus()

    def _update_status(self) -> None:
        n = len(self.edits.pages)
        self.page_label.set_label(_("Page {value} of {n}").format(value=min(self.page_in_view() + 1, n), n=n))
        self.zoom_btn.set_label(f"{round(self.zoom * 100)}%")

    # ------------------------------------------------------------ painting
    def _rendered(self, i: int, scale: float) -> cairo.ImageSurface | None:
        p = self.edits.pages[i]
        doc = self._source(p["src"])
        if doc is None:
            return None
        key = (p["src"], p["n"], round(scale, 3))
        if key not in self._raster:
            if len(self._raster) > 60:
                self._raster.clear()
            w, h = max(1, round(p["w"] * scale)), max(1, round(p["h"] * scale))
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            cr = cairo.Context(surf)
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            cr.scale(scale, scale)
            page = doc.get_page(p["n"])
            if self._spots(i):  # form fields are drawn with their current values: not the file's stale copy too
                page.render_full(cr, False, NO_WIDGETS)
            else:
                page.render(cr)
            self._raster[key] = surf
        return self._raster[key]

    def _paint(self, cr, i: int, scale: float, thumb: bool = False) -> None:
        """Page i as shown, `scale` pixels per point."""
        if i >= len(self.edits.pages):
            return
        p = self.edits.pages[i]
        cr.save()
        cr.scale(scale, scale)
        cr.save()
        rotate_to_view(cr, p["rotate"], p["w"], p["h"])
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(0, 0, p["w"], p["h"])
        cr.fill()
        surf = self._rendered(i, scale)
        if surf is not None:
            cr.save()
            cr.scale(1 / scale, 1 / scale)
            cr.set_source_surface(surf, 0, 0)
            cr.paint()
            cr.restore()
        if not thumb:
            self._paint_fields(cr, i)
        for m in p["marks"]:
            draw_mark(cr, m, self.picture)
        if p.get("crop"):  # what will be cut off, dimmed
            x, y, w, h = p["crop"]
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(0, 0, p["w"], p["h"])
            cr.rectangle(x, y, w, h)
            cr.set_source_rgba(0.15, 0.15, 0.18, 0.55)
            cr.fill()
            cr.set_fill_rule(cairo.FILL_RULE_WINDING)
            if not thumb:
                cr.set_source_rgb(.15, .45, .95)
                cr.set_line_width(1.2 / scale)
                cr.set_dash([5 / scale, 3 / scale])
                cr.rectangle(x, y, w, h)
                cr.stroke()
                cr.set_dash([])
        if not thumb:
            self._paint_selection(cr, i, scale)
        cr.restore()
        vw, vh = self.edits.size(i)
        draw_extras(cr, self.edits, i, vw, vh)
        cr.restore()

    def _paint_fields(self, cr, i: int) -> None:
        draw_field_values(cr, self._spots(i), self.edits.fields, boxes=True)

    def _paint_selection(self, cr, i: int, scale: float) -> None:
        for k, (page, (x, y, w, h)) in enumerate(self.hits):
            if page == i:
                cr.set_source_rgba(1, .55, 0, .45 if k == self._hit_at else .2)
                cr.rectangle(x, y, w, h)
                cr.fill()
        if self.text_sel and self.text_sel[0] == i:
            cr.set_source_rgba(.2, .45, .95, .30)
            for x, y, w, h in self.text_sel[1]:
                cr.rectangle(x, y, w, h)
            cr.fill()
        found = self.edits.find_mark(self.selected) if self.selected else None
        if found and found[0] == i:
            x, y, w, h = bbox(found[1])
            cr.set_source_rgb(.15, .45, .95)
            cr.set_line_width(1.2 / scale)
            cr.set_dash([4 / scale, 3 / scale])
            cr.rectangle(x - 2, y - 2, w + 4, h + 4)
            cr.stroke()
            cr.set_dash([])
            if found[1]["kind"] in BOX_KINDS or found[1]["kind"] in ("line", "arrow"):
                hx, hy = self._handle_at(found[1])
                s = HANDLE / scale
                cr.rectangle(hx - s / 2, hy - s / 2, s, s)
                cr.fill()
        d = self._drag
        if d and d.get("page") == i and d.get("preview"):
            cr.set_source_rgba(.15, .45, .95, .8)
            cr.set_line_width(1 / scale)
            draw_mark(cr, d["preview"], self.picture)

    def _draw(self, area, cr, width: int, _height: int) -> None:
        self._paint(cr, area.index, width / self.edits.size(area.index)[0])

    def _redraw(self, i: int | None = None) -> None:
        for k, area in enumerate(self.areas):
            if i is None or k == i:
                area.queue_draw()
        row = self.thumbs.get_row_at_index(i) if i is not None else None
        if row is not None:
            row.get_child().get_first_child().queue_draw()
        elif i is None:
            k = 0
            while (row := self.thumbs.get_row_at_index(k)) is not None:
                row.get_child().get_first_child().queue_draw()
                k += 1

    # ------------------------------------------------------------ pointer
    def _point(self, area, x: float, y: float) -> tuple[float, float]:
        p = self.edits.pages[area.index]
        return to_stored(p["rotate"], p["w"], p["h"], x / self.zoom, y / self.zoom)

    def _handle_at(self, m: dict) -> tuple[float, float]:
        if m["kind"] in ("line", "arrow"):
            return m["x"] + m["w"], m["y"] + m["h"]
        x, y, w, h = bbox(m)
        return x + w, y + h

    def _hit(self, i: int, x: float, y: float) -> dict | None:
        slack = 4 / self.zoom
        for m in reversed(self.edits.pages[i]["marks"]):
            bx, by, bw, bh = bbox(m)
            if bx - slack <= x <= bx + bw + slack and by - slack <= y <= by + bh + slack:
                return m
        return None

    def _field_at(self, i: int, x: float, y: float):
        for f, k, (fx, fy, fw, fh) in self._spots(i):
            if fx <= x <= fx + fw and fy <= y <= fy + fh:
                return f, k, (fx, fy, fw, fh)
        return None

    def _drag_begin(self, gesture, x: float, y: float, area) -> None:
        area.grab_focus()
        i = area.index
        sx, sy = self._point(area, x, y)
        self._drag = {"page": i, "x0": sx, "y0": sy, "x": sx, "y": sy, "moved": False, "points": [[sx, sy]]}
        if self.tool == "select":
            current = self.edits.find_mark(self.selected) if self.selected else None
            if current and current[0] == i and current[1]["kind"] not in ("note", "check") + TEXT_TOOLS:
                hx, hy = self._handle_at(current[1])
                if abs(sx - hx) <= HANDLE / self.zoom and abs(sy - hy) <= HANDLE / self.zoom:
                    self._push()
                    self._drag.update(mode="resize", mark=current[1])
                    return
            hit = self._hit(i, sx, sy)
            if hit is not None and hit["kind"] in TEXT_TOOLS:  # stays on its words: chosen (to delete), not moved
                self.selected, self.text_sel = hit["id"], None
                self._drag["mode"] = "text"
                self._redraw(i)
                return
            if hit is not None:
                self._push()
                self.selected, self.text_sel = hit["id"], None
                self._drag.update(mode="move", mark=hit)
                self._redraw(i)
                return
            self.selected = None
            self._drag["mode"] = "text"
            self._redraw(i)
        elif self.tool in TEXT_TOOLS:
            self._drag["mode"] = "text"
        elif self.tool in DRAG_TOOLS or self.tool == "ink":
            self._drag["mode"] = "shape"

    def _drag_update(self, gesture, dx: float, dy: float, area) -> None:
        d = self._drag
        if d is None:
            return
        ok, x0, y0 = gesture.get_start_point()
        sx, sy = self._point(area, x0 + dx, y0 + dy)
        if abs(dx) + abs(dy) > 3:
            d["moved"] = True
        mode = d.get("mode")
        if mode == "move":
            shift(d["mark"], sx - d["x"], sy - d["y"])
        elif mode == "resize":
            m = d["mark"]
            if m["kind"] in ("line", "arrow"):
                m["w"], m["h"] = sx - m["x"], sy - m["y"]
            else:
                bx, by, _bw, _bh = bbox(m)
                w, h = max(6, sx - bx), max(6, sy - by)
                if m["kind"] == "image" and m.get("w"):  # pictures keep their shape
                    h = w * m["h"] / m["w"]
                m["x"], m["y"], m["w"], m["h"] = bx, by, w, h
                if m["kind"] == "text":
                    m["h"] = _measure_text(m)
        elif mode == "text":
            self._select_text(d["page"], d["x0"], d["y0"], sx, sy)
        elif mode == "shape":
            if self.tool == "ink":
                d["points"].append([sx, sy])
                d["preview"] = {"kind": "ink", "points": d["points"], "color": self.color, "width": 2}
            else:
                kind = self.tool
                prev = {"kind": kind, "x": d["x0"], "y": d["y0"], "w": sx - d["x0"], "h": sy - d["y0"],
                        "color": self.color, "width": 2}
                if kind in ("whiteout", "redact", "rect", "ellipse", "crop") or kind.startswith("field-"):
                    prev.update(x=min(d["x0"], sx), y=min(d["y0"], sy), w=abs(sx - d["x0"]), h=abs(sy - d["y0"]))
                if kind.startswith("field-"):
                    prev.update(kind="field", ftype=kind[6:], text="")
                elif kind == "crop":
                    prev.update(kind="rect", color="#1565c0", width=1)
                d["preview"] = prev
        d["x"], d["y"] = sx, sy
        self._redraw(d["page"])

    def _drag_end(self, gesture, dx: float, dy: float, area) -> None:
        d, self._drag = self._drag, None
        if d is None:
            return
        i, mode = d["page"], d.get("mode")
        if mode in ("move", "resize"):
            if d["moved"]:
                self._changed()
            else:
                self._undo.pop()  # a plain click: nothing changed
            self._redraw(i)
            return
        if mode == "text":
            if not d["moved"]:
                self.text_sel = None
                self._clicked(area, d["x0"], d["y0"])
            elif self.tool in TEXT_TOOLS and self.text_sel:
                self.mark_text(self.tool)
            self._redraw(i)
            return
        if mode == "shape" and d["moved"] and d.get("preview"):
            prev = d["preview"]
            if self.tool == "crop":
                self.set_crop([i], [prev["x"], prev["y"], prev["w"], prev["h"]])
                return
            if self.tool.startswith("field-"):
                self.add_field(i, self.tool[6:], prev["x"], prev["y"], prev["w"], prev["h"])
                return
            if prev["kind"] == "ink" or abs(prev.get("w", 0)) + abs(prev.get("h", 0)) > 4:
                self.add(i, prev)
            return
        if not d["moved"]:
            self._clicked(area, d["x0"], d["y0"])

    def _clicked(self, area, x: float, y: float) -> None:
        """A click (no drag) with the current tool."""
        i = area.index
        if self.tool == "select":
            field = self._field_at(i, x, y)
            if field is not None:
                self.edit_field(area, i, *field)
            return
        if self.tool == "note":
            self.ask(area, x, y, _("Comment"), "", lambda t: t and self.add(i, {"kind": "note", "x": x, "y": y, "text": t}))
        elif self.tool == "text":
            self.ask(area, x, y, _("Text"), "", lambda t: t and self.add_text(i, x, y, t), multiline=True)
        elif self.tool == "check":
            self.add(i, {"kind": "check", "x": x - 7, "y": y - 7, "size": 14, "color": "#000000"})
        elif self.tool == "date":
            self.add_text(i, x, y - 6, time.strftime("%d.%m.%Y"))
        elif self.tool == "stamp":
            self.add(i, {"kind": "stamp", "x": x - 70, "y": y - 20, "w": 140, "h": 40, "text": self._stamp_text,
                         "color": "#c62828"})
        elif self.tool.startswith("field-"):
            w, h = FIELD_SIZES[self.tool[6:]]
            self.add_field(i, self.tool[6:], x, y - h / 2, w, h)

    def _double(self, area, x: float, y: float) -> None:
        sx, sy = self._point(area, x, y)
        m = self._hit(area.index, sx, sy)
        if m is not None and m["kind"] == "field":
            def rename(name: str) -> None:
                clean = "".join(c for c in name if c.isalnum() or c in " _-.").strip()[:80]
                if not clean or clean == m["text"]:
                    return
                if clean in self.edits.field_names() or any(f["name"] == clean for f in self.all_fields()):
                    self.toast(_("There is already a field named {clean}").format(clean=clean))
                    return
                self._push()
                self.edits.fields[clean] = self.edits.fields.pop(m["text"], "")
                m["text"] = clean
                self._changed()

            self.ask(area, sx, sy, _("Field name"), m["text"], rename)
            return
        if m is not None and m["kind"] in ("text", "note", "stamp"):
            def done(text: str) -> None:
                if not text:
                    return
                self._push()
                m["text"] = text
                if m["kind"] == "text":
                    m["h"] = _measure_text(m)
                self._changed()

            self.ask(area, sx, sy, _("Text"), m.get("text", ""), done, multiline=m["kind"] != "stamp")

    def _on_key(self, _c, keyval: int, _code: int, state) -> bool:
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace) and self.selected and not isinstance(self.get_root().get_focus(), Gtk.Text):
            self.delete_selected()
            return True
        if keyval == Gdk.KEY_Escape:
            self.selected = self.text_sel = None
            self.tool_buttons["select"].set_active(True)
            self._redraw()
            return True
        if ctrl and keyval in (Gdk.KEY_c, Gdk.KEY_C) and self.text_sel:
            self.copy_text()
            return True
        if ctrl and state & Gdk.ModifierType.SHIFT_MASK and keyval in (Gdk.KEY_s, Gdk.KEY_S):
            self.save_dialog()
            return True
        return False

    # ------------------------------------------------------------ text on the PDF
    def _select_text(self, i: int, x0: float, y0: float, x1: float, y1: float) -> None:
        p = self.edits.pages[i]
        doc = self._source(p["src"])
        if doc is None:
            return
        page = doc.get_page(p["n"])
        r = Poppler.Rectangle()
        r.x1, r.y1, r.x2, r.y2 = x0, y0, x1, y1
        scale = 4.0
        region = page.get_selected_region(scale, Poppler.SelectionStyle.GLYPH, r)
        rects = []
        for k in range(region.num_rectangles()):
            q = region.get_rectangle(k)
            rects.append([q.x / scale, q.y / scale, q.width / scale, q.height / scale])
        text = page.get_selected_text(Poppler.SelectionStyle.GLYPH, r) or ""
        self.text_sel = (i, rects, text) if rects else None

    def copy_text(self) -> None:
        if self.text_sel and self.text_sel[2]:
            Gdk.Display.get_default().get_clipboard().set(self.text_sel[2])
            self.toast(_("Copied"))

    def mark_text(self, kind: str) -> None:
        if not self.text_sel:
            return
        i, rects, _t = self.text_sel
        self.text_sel = None
        color = {"highlight": "#ffe14d", "underline": "#1565c0", "strike": "#d32f2f"}[kind]
        self.add(i, {"kind": kind, "rects": rects, "color": color if self.color == COLORS[0] or kind == "highlight" else self.color})

    # ------------------------------------------------------------ finding
    def open_find(self) -> None:
        self.findbar.set_search_mode(True)
        self.find_entry.grab_focus()

    def find(self, text: str) -> None:
        """Every place the text appears, page by page (case does not matter)."""
        self.hits, self._hit_at = [], -1
        text = text.strip()
        if text:
            for i, p in enumerate(self.edits.pages):
                doc = self._source(p["src"])
                if doc is None:
                    continue
                for r in doc.get_page(p["n"]).find_text(text) or []:  # poppler: y counted from the bottom
                    self.hits.append((i, [r.x1, p["h"] - r.y2, r.x2 - r.x1, r.y2 - r.y1]))
        self.find_count.set_label(f"{len(self.hits)} found" if text else "")
        self._redraw()
        if self.hits:
            self.find_next()

    def find_next(self) -> None:
        if not self.hits:
            return
        self._hit_at = (self._hit_at + 1) % len(self.hits)
        i, rect = self.hits[self._hit_at]
        self.find_count.set_label(f"{self._hit_at + 1} of {len(self.hits)}")
        top = self._tops()[i] + rect[1] * self.zoom  # (pages turned sideways: near enough)
        adj = self.scroller.get_vadjustment()
        if not adj.get_value() < top < adj.get_value() + adj.get_page_size() - 40:
            adj.set_value(max(0, top - adj.get_page_size() / 3))
        self._redraw()

    # ------------------------------------------------------------ tools
    _stamp_text = _("Approved")

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        if tool != "select":
            self.selected = None
        hints = {
            "select": _("Drag over text to select it; click a mark to move it, drag its corner to resize, double-click to edit"),
            "highlight": _("Drag over the words to highlight"), "underline": _("Drag over the words to underline"),
            "strike": _("Drag over the words to strike out"), "note": _("Click where the comment goes"),
            "text": _("Click where the text goes"), "ink": _("Draw with the mouse"), "check": _("Click to put a tick"),
            "date": _("Click to put today's date"), "stamp": _("Click to stamp"),
            "redact": _("Drag over what must be removed; it goes for good when you save"),
            "whiteout": _("Drag over what to cover with white"),
            "field-text": _("Drag where people will type (or click for a standard size); double-click a field to rename it"),
            "field-multiline": _("Drag a box for several lines of text"),
            "field-check": _("Click where the tick box goes"),
            "crop": _("Drag a box round what to keep; the dimmed part is cut off when you save"),
        }
        self.hint.set_label(hints.get(tool, "Drag to draw"))
        cursor = "text" if tool in TEXT_TOOLS or tool == "select" else "crosshair"
        for area in self.areas:
            area.set_cursor_from_name(cursor)
        self._redraw()

    def use_tool(self, tool: str, stamp: str | None = None) -> None:
        """A button that names a tool: with text already selected, highlight etc. act on it right away."""
        if stamp:
            self._stamp_text = stamp
        if tool in TEXT_TOOLS and self.text_sel:
            self.mark_text(tool)
            return
        self.tool_buttons[tool].set_active(True)
        self.set_tool(tool)

    def set_color(self, color: str) -> None:
        self.color = color
        found = self.edits.find_mark(self.selected) if self.selected else None
        if found and found[1]["kind"] not in ("image", "whiteout", "redact"):
            self._push()
            found[1]["color"] = color
            self._changed()

    def ask(self, area, x: float, y: float, title: str, text: str, done: Callable[[str], None], multiline: bool = False) -> Gtk.Popover:
        """A small box at the click to type text into."""
        pop = Gtk.Popover()
        pop.set_parent(area)
        p = self.edits.pages[area.index]
        vx, vy = to_stored((360 - p["rotate"]) % 360, *self.edits.size(area.index), x, y)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = round(vx * self.zoom), round(vy * self.zoom), 1, 1
        pop.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10, margin_start=10, margin_end=10)
        box.append(Gtk.Label(label=title + (_(" (Ctrl+Enter to finish)") if multiline else ""), xalign=0))
        if multiline:
            view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
            view.get_buffer().set_text(text)
            view.set_size_request(260, 80)
            view.add_css_class("textarea")
            get = lambda: view.get_buffer().get_property("text")  # noqa: E731
            field = view
            keys = Gtk.EventControllerKey()  # Enter makes a new line; Ctrl+Enter is OK
            keys.connect("key-pressed", lambda _c, k, _code, st: k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
                         and bool(st & Gdk.ModifierType.CONTROL_MASK) and bool(ok.emit("clicked") or True))
            view.add_controller(keys)
        else:
            field = Gtk.Entry(text=text, width_chars=28)
            get = field.get_text
            field.connect("activate", lambda *_: ok.emit("clicked"))
        box.append(field)
        ok = Gtk.Button(label="OK", halign=Gtk.Align.END)
        ok.add_css_class("filled")
        ok.connect("clicked", lambda *_: (done(get().strip()), pop.popdown()))
        box.append(ok)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()
        field.grab_focus()
        return pop

    # ------------------------------------------------------------ changing the edits
    def _push(self) -> None:
        self._undo.append(self.edits.to_json())
        del self._undo[:-UNDO_KEPT]
        self._redo.clear()

    def add(self, i: int, mark: dict) -> dict:
        self._push()
        m = self.edits.add_mark(i, mark)
        self.selected = m["id"] if m["kind"] not in TEXT_TOOLS else None
        self._changed()
        return m

    def add_text(self, i: int, x: float, y: float, text: str) -> dict:
        m = {"kind": "text", "x": x, "y": y, "w": 220, "text": text, "size": 11, "color": self.color if self.color != COLORS[0] else "#000000"}
        m["h"] = _measure_text(m)
        return self.add(i, m)

    def add_field(self, i: int, ftype: str, x: float, y: float, w: float, h: float) -> dict:
        """A new fill-in field (Prepare form); it keeps a size it can be used at."""
        if ftype == "check":
            w = h = max(10.0, min(w, h)) if w > 4 and h > 4 else FIELD_SIZES["check"][0]
        else:
            w, h = max(w, 40.0), max(h, 14.0)
        taken = {f["name"] for f in self.all_fields()}
        m = self.add(i, {"kind": "field", "ftype": ftype, "x": x, "y": y, "w": w, "h": h,
                         "text": self.edits.new_field_name(ftype, taken)})
        self.selected = m["id"]
        self._redraw(i)
        return m

    def set_crop(self, indexes: list[int], rect: list[float] | None) -> None:
        if not indexes:
            return
        self._push()
        self.edits.set_crop(indexes, rect)
        if rect and not self.edits.pages[indexes[0]].get("crop"):
            self._undo.pop()
            self.toast(_("Too small to keep: drag a bigger box"))
            return
        self._changed()
        self._redraw()

    def crop_all(self) -> None:
        crop = self.edits.pages[self.page_in_view()].get("crop")
        if not crop:
            self.toast(_("Crop one page first (Crop tool), then use it on all"))
            return
        self.set_crop(list(range(len(self.edits.pages))), crop)

    def place_picture(self, data: bytes, mime: str) -> None:
        """A signature or picture goes in the middle of the page in view; then it can be moved and resized."""
        aid = self.app.library.add_asset("picture", mime, data)
        mark = {"kind": "image", "asset": aid, "mime": mime}
        pix = self.picture(mark)
        if pix is None:
            self.toast(_("Can't read that picture"))
            return
        i = self.page_in_view()
        p = self.edits.pages[i]
        w = min(160.0, p["w"] * .4)
        h = w * pix.get_height() / max(1, pix.get_width())
        mark.update(x=(p["w"] - w) / 2, y=(p["h"] - h) / 2, w=w, h=h)
        self.tool_buttons["select"].set_active(True)
        self.add(i, mark)
        self.toast(_("Drag it into place; drag its corner to resize"))

    def delete_selected(self) -> None:
        if self.selected:
            self._push()
            self.edits.remove_mark(self.selected)
            self.selected = None
            self._changed()

    def edit_field(self, area, i: int, f: dict, k: int, rect) -> None:
        name = f["name"]
        if f["kind"] in ("check", "radio"):
            on = f["on"][k] if k < len(f["on"]) else "/Yes"
            self.set_field(name, "/Off" if self.edits.fields.get(name, f["value"]) == on and f["kind"] == "check" else on)
            return
        if f["kind"] == "choice" and f["choices"]:
            pop = Gtk.Popover()
            pop.set_parent(area)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            for c in f["choices"]:
                b = Gtk.Button(label=c)
                b.add_css_class("menu-row")
                b.connect("clicked", lambda *_, c=c: (pop.popdown(), self.set_field(name, c)))
                box.append(b)
            pop.set_child(box)
            pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
            self._point_popover(pop, area, rect)
            pop.popup()
            return
        x, y, _w, h = rect
        self.ask(area, x, y + h, f.get("title") or f.get("label") or name, self.edits.fields.get(name, f["value"]), lambda t: self.set_field(name, t))

    def _point_popover(self, pop: Gtk.Popover, area, rect) -> None:
        x, y, w, h = rect
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = round(x * self.zoom), round(y * self.zoom), round(w * self.zoom), round(h * self.zoom)
        pop.set_pointing_to(r)

    def set_field(self, name: str, value: str) -> None:
        self._push()
        self.edits.fields[name] = value
        self._changed()
        self._fill_fields_panel()

    def _changed(self, structure: bool = False) -> None:
        side = self.side_stack.get_visible_child_name() if self.side.get_visible() else None
        if side in ("comments", "bookmarks"):
            self._fill_side()
        elif side == "fields" and self._listed_fields != [f["name"] for f in self.all_fields()]:
            self._fill_fields_panel()  # (only when fields come or go: typing a value keeps its entry)
        if structure:
            self._raster.clear()
            self.rebuild()
        else:
            self._redraw()
        self._update_buttons()
        self.on_status(_("Saving…"))
        if self._save_timer:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(SAVE_MS, self._save)

    def _save(self) -> bool:
        self._save_timer = 0
        import sqlite3

        try:
            self.app.library.save_scan_edits(self.scan.id, self.edits.to_json())
            self.scan.edits = self.edits.to_json()
            self.on_status(_("All changes saved"))
        except sqlite3.Error as e:
            self.toast(_("Can't save changes: {e}").format(e=e))
            self.on_status(_("Not saved"))
        return False

    def _update_buttons(self) -> None:
        self.undo_btn.set_sensitive(bool(self._undo))
        self.redo_btn.set_sensitive(bool(self._redo))

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self.edits.to_json())
            self._restore(self._undo.pop())

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self.edits.to_json())
            self._restore(self._redo.pop())

    def _restore(self, text: str) -> None:
        before = [(p["src"], p["n"], p["rotate"]) for p in self.edits.pages]
        self.edits = PdfEdits.from_json(text)
        self.selected = None
        after = [(p["src"], p["n"], p["rotate"]) for p in self.edits.pages]
        self._changed(structure=before != after)
        self._fill_fields_panel()

    def _set_title(self, text: str) -> None:
        self.scan.title = text or _("Untitled")
        self.app.library.save_scan(self.scan)
        page = self.get_root().tabs.get_page(self) if self.get_root() else None
        if page is not None:
            page.set_title(self.scan.title)

    # ------------------------------------------------------------ pages
    def chosen_pages(self) -> list[int]:
        """Pages picked in the thumbnails, or the one in view."""
        rows = [r.index for r in self.thumbs.get_selected_rows()]
        return sorted(rows) or ([self.page_in_view()] if self.edits.pages else [])

    def choose_pages(self, indexes: list[int]) -> None:
        self.thumbs.unselect_all()
        for i in indexes:
            row = self.thumbs.get_row_at_index(i)
            if row is not None:
                self.thumbs.select_row(row)

    def rotate(self, degrees: int) -> None:
        chosen = self.chosen_pages()
        self._push()
        self.edits.rotate(chosen, degrees)
        self._changed(structure=True)
        self.choose_pages(chosen)

    def move_pages(self, step: int) -> None:
        chosen = self.chosen_pages()
        if not chosen or (step < 0 and chosen[0] == 0) or (step > 0 and chosen[-1] == len(self.edits.pages) - 1):
            return
        self._push()
        new = self.edits.move(chosen, chosen[0] - 1 if step < 0 else chosen[-1] + 2)
        self._changed(structure=True)
        self.choose_pages(new)

    def delete_pages(self) -> None:
        chosen = self.chosen_pages()
        if len(chosen) >= len(self.edits.pages):
            self.toast(_("A PDF needs at least one page"))
            return
        self._push()
        self.edits.delete(chosen)
        self._changed(structure=True)
        self.toast(ngettext("Deleted {n} page. Ctrl+Z brings it back", "Deleted {n} pages. Ctrl+Z brings them back",
                            len(chosen)).format(n=len(chosen)))

    def insert_blank(self) -> None:
        at = self.page_in_view()
        self._push()
        self.edits.insert_blank(at + 1, like=at)
        self._changed(structure=True)
        GLib.timeout_add(100, lambda: (self.scroll_to(at + 1), False)[1])

    def insert_file(self) -> None:
        dialog = Gtk.FileDialog(title=_("Add the pages of a PDF"))
        filt = Gtk.FileFilter(name=_("PDF files"))
        filt.add_mime_type("application/pdf")
        dialog.set_default_filter(filt)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            path = dialogs.local_path(f, self.get_root()) if f else None
            if not path:
                return
            try:
                data, sizes = normalize(Path(path).read_bytes())
            except (OSError, ValueError) as e:
                self.toast(_("Can't add that file: {e}").format(e=e))
                return
            except Exception as e:  # noqa: BLE001 - pypdf's own errors for broken files
                self.toast(_("Can't read that PDF: {e}").format(e=e))
                return
            aid = self.app.library.add_asset(Path(path).name, "application/pdf", data)
            at = self.page_in_view() + 1
            self._push()
            self.edits.insert_source(at, aid, sizes)
            self._changed(structure=True)
            self.toast(ngettext("Added {n} page from {name}", "Added {n} pages from {name}", len(sizes)).format(n=len(sizes), name=Path(path).name))

        dialog.open(self.get_root(), None, done)

    def compare_file(self) -> None:
        """Pick another PDF and list, page by page, the text that differs from this one (as edited)."""
        dialog = Gtk.FileDialog(title=_("Compare with another PDF"))
        filt = Gtk.FileFilter(name=_("PDF files"))
        filt.add_mime_type("application/pdf")
        dialog.set_default_filter(filt)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            path = dialogs.local_path(f, self.get_root()) if f else None
            if not path:
                return
            try:
                other = open_pdf(Path(path).read_bytes())
                theirs = [other.get_page(n).get_text() or "" for n in range(other.get_n_pages())]
            except (OSError, GLib.Error) as e:
                self.toast(_("Can't read that PDF: {e}").format(e=e))
                return
            ours = [self._page_text(i) for i in range(len(self.edits.pages))]
            self.show_comparison(compare_pages(ours, theirs), Path(path).name)

        dialog.open(self.get_root(), None, done)

    def show_comparison(self, pages: list[dict], other: str) -> Adw.Dialog:
        changed = [p for p in pages if not p["same"]]
        dlg = Adw.Dialog(title=_("Compare"), content_width=720, content_height=640)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=18,
                      margin_start=18, margin_end=18)
        head = selectable(Gtk.Label(xalign=0, wrap=True, label=(
            _("{title} compared with {other}: ").format(title=self.scan.title, other=other)
            + (_("the text is the same on every page.") if not changed else
               ngettext("{changed} of {n} page differ.", "{changed} of {n} pages differ.", len(pages)).format(changed=len(changed), n=len(pages)))
            + _(" Red is only in this PDF, green only in the other."))))
        box.append(head)
        for p in changed:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.add_css_class("cmp-page")
            title = selectable(Gtk.Label(label=_("Page {value}").format(value=p['page']), xalign=0))
            title.add_css_class("pdf-tool-name")
            card.append(title)
            for op, text in p["lines"]:
                line = selectable(Gtk.Label(label=f"{op} {text}" if op != " " else f"  {text}", xalign=0, wrap=True))
                line.add_css_class({"-": "cmp-old", "+": "cmp-new", " ": "cmp-same"}[op])
                card.append(line)
            box.append(card)
        view.set_content(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
        dlg.set_child(view)
        dlg.present(self.get_root())
        return dlg

    # ------------------------------------------------------------ form fields panel
    def show_fields(self, show: bool) -> None:
        if self.fields_btn.get_active() != show:
            self.fields_btn.set_active(show)
            return
        if show:
            self._fill_fields_panel()
            self.side.set_visible(True)
            self.side_stack.set_visible_child_name("fields")
        elif self.side_stack.get_visible_child_name() == "fields":
            self.side_stack.set_visible_child_name("tools")

    def show_side(self, page: str | None) -> None:
        """Open the right pane on `page` ("tools", "comments", "fields"), or close it (None)."""
        self.side.set_visible(page is not None)
        if page:
            self.side_stack.set_visible_child_name(page)
        if self.side_btn.get_active() != (page is not None):
            self.side_btn.set_active(page is not None)

    def _fill_side(self) -> None:
        name = self.side_stack.get_visible_child_name()
        if name == "comments":
            self._fill_comments()
        elif name == "fields":
            self._fill_fields_panel()
        elif name == "bookmarks":
            self._fill_bookmarks()

    def _fill_bookmarks(self) -> None:
        """The PDF's outline: click to go there; they move with their page and are saved into the file."""
        box = self.bookmarks_box
        while (c := box.get_first_child()) is not None:
            box.remove(c)
        add = Gtk.Button(focus_on_click=False)
        inner = Gtk.Box(spacing=8)
        inner.append(icon("bookmark_add"))
        inner.append(Gtk.Label(label=_("Bookmark this page"), xalign=0))
        add.set_child(inner)
        add.add_css_class("tonal")
        add.connect("clicked", lambda *_: self.add_bookmark())
        box.append(add)
        found = self.edits.bookmarks()
        if not found:
            none = selectable(Gtk.Label(label=_("No bookmarks yet. They let readers jump to a part of the PDF."),
                                        xalign=0, wrap=True, margin_top=6))
            none.add_css_class("dim")
            box.append(none)
            return
        for i, k, title in found:
            row = Gtk.Box(spacing=0)
            go = Gtk.Button(focus_on_click=False, hexpand=True, tooltip_text=_("Go to page {value}").format(value=i + 1), margin_end=4)
            col = Gtk.Box(spacing=6)
            name = Gtk.Label(label=title, xalign=0, hexpand=True, ellipsize=3)
            col.append(name)
            num = Gtk.Label(label=str(i + 1))
            num.add_css_class("dim")
            num.add_css_class("tiny")
            col.append(num)
            go.set_child(col)
            go.add_css_class("pdf-comment")
            go.connect("clicked", lambda *_, i=i: self.scroll_to(i))
            row.append(go)
            for ic, tip, fn in (("edit", _("Rename"), lambda i=i, k=k, t=title: dialogs.ask_text(
                                    self.get_root(), _("Bookmark"), t, _("Rename"), lambda new: self._bookmark(
                                        lambda: self.edits.rename_bookmark(i, k, new)))),
                                ("close", _("Remove"), lambda i=i, k=k: self._bookmark(lambda: self.edits.remove_bookmark(i, k)))):
                b = Gtk.Button(child=icon(ic), tooltip_text=tip, valign=Gtk.Align.CENTER, focus_on_click=False)
                b.add_css_class("flat")
                b.add_css_class("circle")
                b.add_css_class("small")
                b.update_property([Gtk.AccessibleProperty.LABEL], [f"{tip} {title}"])
                b.connect("clicked", lambda *_, f=fn: f())
                row.append(b)
            box.append(row)

    def _bookmark(self, change: Callable[[], None]) -> None:
        self._push()
        change()
        self._changed()
        self._fill_bookmarks()

    def add_bookmark(self) -> None:
        i = self.page_in_view()
        words = (self._page_text(i) or "").strip().split("\n")[0][:60].strip()
        dialogs.ask_text(self.get_root(), _("Bookmark page {value}").format(value=i + 1), words or _("Page {value}").format(value=i + 1), _("Add"),
                         lambda t: t.strip() and self._bookmark(lambda: self.edits.add_bookmark(i, t)))

    def _page_text(self, i: int) -> str:
        p = self.edits.pages[i]
        doc = self._source(p["src"])
        try:
            return doc.get_page(p["n"]).get_text() if doc is not None else ""
        except GLib.Error:
            return ""

    def _tools_pane(self) -> Gtk.Widget:
        """Acrobat's All tools: each task opens its tab of the ribbon (or just does it)."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=10, margin_bottom=12, margin_start=8, margin_end=8)
        for label, ic, tip, fn in (
                (_("Comment"), "rate_review", _("Highlight, notes, drawing"), lambda: self.ribbon.show_tab("comment")),
                (_("Fill & Sign"), "signature", _("Type into forms, tick, date, sign"), lambda: self.ribbon.show_tab("fill")),
                (_("Organize pages"), "note_stack", _("Rotate, reorder, delete, insert, extract"), lambda: self.ribbon.show_tab("pages")),
                (_("Combine files"), "merge", _("Add the pages of another PDF"), self.insert_file),
                (_("Split / extract"), "call_split", _("Save the chosen pages as their own PDF"), lambda: self.save_dialog(only_chosen=True)),
                (_("Add page numbers"), "tag", _("Number every page"), lambda: self.ribbon.show_tab("pages")),
                (_("Watermark"), "branding_watermark", _("A faint word across every page"), lambda: self.ribbon.show_tab("pages")),
                (_("Redact"), "visibility_off", _("Remove sensitive content for good"), lambda: (self.ribbon.show_tab("protect"),
                                                                                           self.use_tool("redact"))),
                (_("Protect"), "lock", _("Save a copy that needs a password"), lambda: self.save_dialog(password=True)),
                (_("Compress"), "compress", _("Save a smaller copy"), lambda: self.save_dialog(compress=True)),
                (_("Crop pages"), "crop", _("Cut away the margins or keep part of a page"), lambda: (self.ribbon.show_tab("pages"),
                                                                                            self.use_tool("crop"))),
                (_("Prepare form"), "input", _("Add fields people can type in or tick"), lambda: (self.ribbon.show_tab("fill"),
                                                                                         self.use_tool("field-text"))),
                (_("Bookmarks"), "bookmark", _("Mark the parts of the PDF to jump to"), lambda: self.show_side("bookmarks")),
                (_("Compare files"), "compare", _("See what changed between this PDF and another"), self.compare_file),
                (_("Find text"), "search", _("Search this PDF (Ctrl+F)"), self.open_find),
                (_("Print"), "print", _("Print the PDF with your changes (Ctrl+P)"), self.print_pdf)):
            b = Gtk.Button(tooltip_text=tip, focus_on_click=False)
            row = Gtk.Box(spacing=10)
            row.append(icon(ic, "pdf-tool-icon"))
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            name = Gtk.Label(label=label, xalign=0)
            name.add_css_class("pdf-tool-name")
            sub = Gtk.Label(label=tip, xalign=0, wrap=True, max_width_chars=26)
            sub.add_css_class("tiny")
            sub.add_css_class("dim")
            col.append(name)
            col.append(sub)
            row.append(col)
            b.set_child(row)
            b.add_css_class("pdf-tool")
            b.update_property([Gtk.AccessibleProperty.LABEL], [label])
            b.connect("clicked", lambda *_, f=fn: f())
            box.append(b)
        return Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)

    def comments(self) -> list[tuple[int, dict]]:
        return [(i, m) for i, p in enumerate(self.edits.pages) for m in p["marks"]
                if m["kind"] not in ("whiteout", "redact", "field")]

    def _fill_comments(self) -> None:
        """Acrobat's comments list: every mark, by page; click to go to it."""
        while (c := self.comments_box.get_first_child()) is not None:
            self.comments_box.remove(c)
        found = self.comments()
        if not found:
            none = Gtk.Label(label=_("No comments yet.\nHighlight text or add a note from the Comment tab."), xalign=0, wrap=True)
            none.add_css_class("dim")
            self.comments_box.append(none)
            return
        for i, m in found:
            b = Gtk.Button(focus_on_click=False)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head = Gtk.Box(spacing=6)
            head.append(icon(MARK_ICONS.get(m["kind"], "edit_note"), "pdf-tool-icon"))
            name = Gtk.Label(label=MARK_NAMES.get(m["kind"], m["kind"].title()), xalign=0, hexpand=True)
            name.add_css_class("pdf-tool-name")
            head.append(name)
            page = Gtk.Label(label=_("Page {value}").format(value=i + 1))
            page.add_css_class("tiny")
            page.add_css_class("dim")
            head.append(page)
            col.append(head)
            text = m.get("text") or self._marked_text(i, m)
            if text:
                body = Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=30, lines=3, ellipsize=3)
                body.add_css_class("small")
                col.append(body)
            b.set_child(col)
            b.add_css_class("pdf-comment")
            if m["id"] == self.selected:
                b.add_css_class("chosen")
            b.connect("clicked", lambda *_, i=i, m=m: self.go_to_mark(i, m))
            self.comments_box.append(b)

    def _marked_text(self, i: int, m: dict) -> str:
        """The words under a highlight / underline / strike-out."""
        if m["kind"] not in TEXT_TOOLS:
            return ""
        p = self.edits.pages[i]
        doc = self._source(p["src"])
        if doc is None:
            return ""
        words = []
        for x, y, w, h in m.get("rects", []):
            r = Poppler.Rectangle()
            r.x1, r.y1, r.x2, r.y2 = x + 1, y + h / 2, x + w - 1, y + h / 2
            words.append(doc.get_page(p["n"]).get_selected_text(Poppler.SelectionStyle.GLYPH, r) or "")
        return " ".join(t.strip() for t in words if t.strip())

    def go_to_mark(self, i: int, m: dict) -> None:
        self.scroll_to(i)
        self.selected = m["id"]
        self._redraw()
        self._fill_comments()

    def _fill_fields_panel(self) -> None:
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        if focus is not None and focus.is_ancestor(self.fields_box):
            root.set_focus(None)  # else GTK hands focus to the next entry, all selected, and typing replaces it
        while (c := self.fields_box.get_first_child()) is not None:
            self.fields_box.remove(c)
        fields = self.all_fields()
        self._listed_fields = [f["name"] for f in fields]
        head = Gtk.Label(label=_("Form fields"), xalign=0)
        head.add_css_class("heading")
        self.fields_box.append(head)
        if not fields:
            none = selectable(Gtk.Label(label=_("This PDF has no form fields. Use Text, Tick and Date to fill it in anywhere, "
                                              "or add fields with Prepare form."),
                                        wrap=True, xalign=0))
            none.add_css_class("dim")
            self.fields_box.append(none)
            return
        for f in fields:
            value = self.edits.fields.get(f["name"], f["value"])
            title = f.get("title") or f.get("label") or f["name"]
            label = Gtk.Label(label=title, xalign=0, ellipsize=3, tooltip_text=f["name"])
            label.add_css_class("tiny")
            if f["kind"] in ("check", "radio") and f["on"]:
                if f["kind"] == "check":
                    w = Gtk.CheckButton(label=title, active=value == f["on"][0])
                    w.connect("toggled", lambda b, f=f: self.set_field(f["name"], f["on"][0] if b.get_active() else "/Off"))
                    self.fields_box.append(w)
                    continue
                w = Gtk.DropDown.new_from_strings([o.lstrip("/") for o in f["on"]])
                if value in f["on"]:
                    w.set_selected(f["on"].index(value))
                w.connect("notify::selected", lambda d, _p, f=f: self.set_field(f["name"], f["on"][d.get_selected()]))
            elif f["kind"] == "choice" and f["choices"]:
                w = Gtk.DropDown.new_from_strings(f["choices"])
                if value in f["choices"]:
                    w.set_selected(f["choices"].index(value))
                w.connect("notify::selected", lambda d, _p, f=f: self.set_field(f["name"], f["choices"][d.get_selected()]))
            else:
                w = Gtk.Entry(text=value)
                w.connect("activate", lambda e, f=f: self.set_field(f["name"], e.get_text()))
                focus = Gtk.EventControllerFocus()
                focus.connect("leave", lambda _c, e=w, f=f: e.get_text() != self.edits.fields.get(f["name"], f["value"])
                              and self.set_field(f["name"], e.get_text()))
                w.add_controller(focus)
            w.update_property([Gtk.AccessibleProperty.LABEL], [title])
            self.fields_box.append(label)
            self.fields_box.append(w)

    # ------------------------------------------------------------ saving a PDF, printing
    def _build(self, options: SaveOptions, done: Callable[[bytes | None, str | None], None]) -> None:
        edits = self.edits.copy()
        for src in edits.sources():
            self._source(src)  # loaded here, on the main thread
        raw = dict(self._raw)

        def picture(m: dict):
            return self.picture(m, scale=4.0)

        # pictures are read on the main thread too (GdkPixbuf loaders aren't shared across threads)
        for p in edits.pages:
            for m in p["marks"]:
                if m["kind"] == "image":
                    picture(m)

        def work() -> None:
            try:
                pdf, err = build_pdf(edits, raw.__getitem__, picture, options), None
            except Exception as e:  # noqa: BLE001 - shown to the user
                pdf, err = None, str(e)
            GLib.idle_add(lambda: (done(pdf, err), False)[1])

        threading.Thread(target=work, daemon=True).start()

    def save_dialog(self, only_chosen: bool = False, password: bool = False, compress: bool = False) -> Adw.AlertDialog:
        dialog = Adw.AlertDialog(heading=_("Save as a new PDF"),
                                 body=_("The original stays as it was; this saves a copy with your changes."))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        chosen = self.chosen_pages()
        only = Gtk.CheckButton(label=_("Only the chosen pages ({value})").format(value=', '.join(str(i + 1) for i in chosen)), active=only_chosen)
        box.append(only)
        flatten = Gtk.CheckButton(label=_("Form fields become plain text (can't be changed later)"), active=self.edits.flatten)
        if self.all_fields():
            box.append(flatten)
        small = Gtk.CheckButton(label=_("Smaller file"), active=compress)
        box.append(small)
        pw = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text=_("Password to open it (optional)"))
        box.append(pw)
        if self.edits.has_redactions():
            warn = selectable(Gtk.Label(label=_("Pages with redactions are saved as pictures, so what was under the black "
                                              "boxes is gone for good. Their text can no longer be selected."),
                                        wrap=True, xalign=0, max_width_chars=50))
            warn.add_css_class("dim")
            box.append(warn)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("save", _("Save…"))
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")

        def answered(_d, response: str) -> None:
            if response != "save":
                return
            self.edits.flatten = flatten.get_active()
            opts = SaveOptions(password=pw.get_text(), compress=small.get_active(),
                               pages=chosen if only.get_active() else None, title=self.scan.title)
            self.choose_target(opts)

        dialog.connect("response", answered)
        dialog.present(self.get_root())
        if password:
            pw.grab_focus()
        return dialog

    def choose_target(self, opts: SaveOptions) -> None:
        name = (self.scan.title or "document").replace("/", "-")
        fd = Gtk.FileDialog(title=_("Save PDF"), initial_name=f"{name} (edited).pdf")

        def done(d, res):
            try:
                f = d.save_finish(res)
            except GLib.Error:
                return
            path = f.get_path() if f else None
            if path:
                self.save_to(Path(path), opts)

        fd.save(self.get_root(), None, done)

    def save_to(self, path: Path, opts: SaveOptions | None = None) -> None:
        def done(pdf: bytes | None, err: str | None) -> None:
            if err or pdf is None:
                self.toast(_("Can't save the PDF: {err}").format(err=err))
                return
            try:
                path.write_bytes(pdf)
            except OSError as e:
                self.toast(_("Can't write {name}: {strerror}").format(name=path.name, strerror=e.strerror))
                return
            root = self.get_root()
            if root is not None and hasattr(root, "toast"):
                root.toast(_("Saved"), path)

        self._build(opts or SaveOptions(title=self.scan.title), done)

    def print_pdf(self) -> None:
        def done(pdf: bytes | None, err: str | None) -> None:
            if err or pdf is None:
                self.toast(_("Can't print: {err}").format(err=err))
                return
            w, h = self.edits.size(0) if self.edits.pages else (595, 842)
            printing.print_pdf(self.get_root(), pdf, self.scan.title or "PDF", "A4",
                               "landscape" if w > h else "portrait",
                               on_done=lambda r: r == "error" and self.toast(_("Printing failed")))

        self._build(SaveOptions(title=self.scan.title), done)

    def close(self) -> None:
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save()
        self._closed = True
        self._raster.clear()


def open_as_pdf(data: bytes, mime: str) -> bytes:
    """A picture becomes a one-page PDF (at 150 dpi) so it can be marked up like any PDF."""
    if mime == "application/pdf":
        return data
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    pix = loader.get_pixbuf()
    w, h = pix.get_width() * 72 / 150, pix.get_height() * 72 / 150
    import io

    buf = io.BytesIO()
    surface = cairo.PDFSurface(buf, w, h)
    cr = cairo.Context(surface)
    cr.scale(72 / 150, 72 / 150)
    Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
    cr.paint()
    surface.finish()
    return buf.getvalue()

