"""The page canvas: the document drawn as sheets of paper you edit directly.

Click text to type in it. Hover between blocks for a "+". Click the empty part of a page to start a
paragraph. Right-click for the insert panel. The ribbon (EditorView) acts on the selected block.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Graphene  # noqa: E402

from ...core.pages import STACK_GAP, contents, fitted, held, let_go, obstacles, rectangle
from ...core.model import block_from_dict, new_id
from ...core.pages import clean_frame
from ...core.elements import clean_picture
from ...core.model import Block, page_sheets
from ...core.session import EditSession
from ...core.richtext import is_list_line, list_line
from ..editor.blocks import build_editor
from ..editor.widgets import EditorContext
from ..icons import icon
from . import exact_view as _exact_view  # noqa: F401  (registers the exact-copy page view)
from ...core.elements import MAX_PICTURES, new_picture, on_sheet, placed, sheet_numbers
from ...core.pages import (box_of, default_number, find_frame, frames_for, is_plain, margins_for, new_frame,
                           number_elements, set_page)
from ...render.css import effective_margins
from ...render.frames import lay_frames
from .frames import FrameItem
from ...core.wrap import MIN_LINE, gaps, insets
from ...render.html import flows, sheet_blocked, sheet_staircases
from ...render.css import first_numbered, page_dims_mm
from .. import pagepaint
from ..discard import discard_later, widgets_of
from ..editor.widgets import calm
from ..signature import choose_picture
from .insert import QUICK_BLOCKS, make_table
from .sheet import pointer_delta, PictureItem, margin_grips, popover_menu
from .. import clipboard, menu
from .shapes import NumberItem, ShapeDrawer
from .sheetdrag import SheetDrag
from .formatting import PANGO_FAMILY
from .insert import TableGridPicker, build_insert_panel
from .metrics import PageMetrics, clamp_zoom, fit_zoom, step_zoom
from .views import PageHost, page_views
from ...i18n import _

FIT_MAX = 1.25  # "fit width" never blows the page up past this on a wide window


_canvas_ids = itertools.count(1)


class Paper(Gtk.Box):
    """The white sheet. `paint(cr)` draws the page background (colour, watermark, border: core/decor.py) over
    its white and under the text."""

    paint = None

    def do_snapshot(self, snapshot) -> None:
        if self.paint is not None:
            w, h = self.get_width(), self.get_height()
            cr = snapshot.append_cairo(Graphene.Rect().init(0, 0, w, h))
            self.paint(cr)
        Gtk.Box.do_snapshot(self, snapshot)


class SheetFrame(Gtk.Widget):
    """Exactly the paper's width, whatever lies on it: something too wide is cut at the paper's edge (as
    the printer would) instead of making the sheet wider. Its height still follows the content: an
    over-long table runs on below and is split over the sheets."""

    def __init__(self, child: Gtk.Widget, width: int) -> None:
        super().__init__(halign=Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN)
        self.add_css_class("pg-sheet")
        self.width = width
        child.set_parent(self)

    def do_measure(self, orientation, for_size):
        child = self.get_first_child()
        if orientation == Gtk.Orientation.HORIZONTAL or child is None:
            return self.width, self.width, -1, -1
        inner = max(self.width, child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        low, nat, _a, _b = child.measure(Gtk.Orientation.VERTICAL, inner)
        return low, nat, -1, -1

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        child = self.get_first_child()
        if child is not None:
            child.allocate(max(width, child.measure(Gtk.Orientation.HORIZONTAL, -1)[0]), height, baseline, None)

    def do_dispose(self) -> None:
        while (child := self.get_first_child()) is not None:
            child.unparent()
        Gtk.Widget.do_dispose(self)


@dataclass(eq=False)
class Sheet:
    """One sheet of paper on screen."""

    n: int                      # 1 = the first printed sheet
    overlay: Gtk.Overlay
    body: Gtk.Box
    frame: Gtk.Widget
    page: int                   # which document page it belongs to
    full: Block | None = None   # an exact copy that is the sheet itself
    area: Gtk.DrawingArea | None = None
    number: tuple[int, int] | None = None
    dragged: tuple | None = None  # margins while a margin line is being dragged


class BlockSlot(Gtk.Box):
    """One block on the page: its view, plus selection and right-click handling."""

    def __init__(self, block: Block, view: Gtk.Widget) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.block = block
        self.view = view
        self.add_css_class("pg-block")
        self.over = Gtk.Overlay(child=view)
        self.append(self.over)

    def replace_view(self, view: Gtk.Widget) -> None:
        self.view = view
        self.over.set_child(view)

    def focus_primary(self, at_end: bool = False) -> None:
        target = getattr(self.view, "primary", None) or self.view
        target.grab_focus()
        if isinstance(target, Gtk.Editable):
            if at_end:  # (otherwise grab_focus selected it all: typing replaces a new heading's "Heading")
                target.set_position(-1)
        elif isinstance(target, Gtk.TextView):
            buf = target.get_buffer()
            first = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).split("\n", 1)[0]
            skip = len(first) - len(list_line(first, 0)[2]) if is_list_line(first, 0) else 0  # after a bullet
            buf.place_cursor(buf.get_end_iter() if at_end else buf.get_iter_at_offset(skip))


class PageCanvas(Gtk.ScrolledWindow, PageHost):
    holds_menus = True  # see ui/menu.py

    def __init__(self, app, session: EditSession, ctx: EditorContext, on_select: Callable[[Block | None], None],
                 toast: Callable[[str], None]) -> None:
        super().__init__(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vexpand=True, hexpand=True)
        self.app, self.session, self.ctx, self.on_select, self.toast = app, session, ctx, on_select, toast
        self.zoom, self.fit = 1.0, True
        self.tables: dict = {}
        self.slots: dict[str, BlockSlot] = {}
        self.selected_id: str | None = None
        self.spelling = None            # set by the editor: underlines and right-click corrections
        self.after_rebuild: Callable[[], None] = lambda: None
        self._pending_focus: tuple[str, bool] | None = None
        self._last_width = 0
        self.metrics = PageMetrics.for_document(session.doc.layout, None)

        self.add_css_class("pg-desk")
        self.breaks: set[str] = set()
        self._paginate_timer = 0
        self.sheets: list[Sheet] = []
        self.pictures: dict[str, PictureItem] = {}
        self.numbers: dict[int, list[NumberItem]] = {}
        self.frames: dict[tuple[int, str], FrameItem] = {}
        self.widths: dict[str, int] = {}  # block id -> content width, on sheets with margins of their own
        self.shape_for_all = False
        self.pen = {"smoothing": 40, "line": 0.4, "pad_in": 1.5, "pad_out": 3.0}
        self.corner_frame: str | None = None  # the shape whose corners are being moved
        self.corner = 0
        self.drawer: ShapeDrawer | None = None
        self.lh = None
        self.guides = app.settings.guides != "0"
        self._scope = f"pg-c{next(_canvas_ids)}"
        self.add_css_class(self._scope)
        self.column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, halign=Gtk.Align.CENTER, margin_top=12, margin_bottom=32,
                              margin_start=12, margin_end=12)
        # NATURAL, not the default MINIMUM: wrapped text only reports its real height as "natural",
        # so with MINIMUM a long page squeezes every paragraph down to a sliver.
        viewport = Gtk.Viewport(vscroll_policy=Gtk.ScrollablePolicy.NATURAL, scroll_to_focus=True)
        viewport.set_child(self.column)
        self.set_child(viewport)
        away = Gtk.GestureClick(button=1)
        away.connect("pressed", lambda _g, _n, x, y: self._clicked_away(x, y))
        self.add_controller(away)
        self._css = Gtk.CssProvider()
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(display, self._css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)

        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        wheel.connect("scroll", self._on_wheel)
        self.add_controller(wheel)
        self.get_hadjustment().connect("changed", lambda *_: self._refit())  # fires when the width changes
        # A window crossing a size breakpoint hides and shows the page again, and GTK meanwhile gives the
        # focus to whatever comes next (a "+" button, the title): put the cursor back where it was.
        self._hidden_at = None
        self.connect("unmap", lambda *_: setattr(self, "_hidden_at", self._cursor()))
        self.connect("map", lambda *_: self._hidden_at and GLib.idle_add(self._back_to_cursor))
        self.rebuild()

    def release(self) -> None:
        """Drop this canvas's style rules (call when its tab closes)."""
        if self._paginate_timer:
            GLib.source_remove(self._paginate_timer)
            self._paginate_timer = 0
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.remove_provider_for_display(display, self._css)

    # ------------------------------------------------------------ PageHost
    def px(self, mm: float) -> int:
        return self.metrics.px(mm)

    on_format_moved = staticmethod(lambda: None)

    def format_moved(self) -> None:
        self.on_format_moved()

    def text_height(self, text: str, size: str = "normal", block: Block | None = None) -> int:
        """Pixels a paragraph needs on this sheet at the current zoom (the sheet's width is fixed, so this is exact enough)."""
        from gi.repository import Pango

        layout = self.create_pango_layout(text or " ")
        layout.set_font_description(self.font_for(block, size))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_width(max(50, self.width_for(block)) * Pango.SCALE)
        spacing = getattr(block, "line_spacing", 1.0)
        if spacing != 1.0:  # as the text view's line-height tag does it
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_line_height_new(spacing))
            layout.set_attributes(attrs)
        return layout.get_pixel_size()[1] + 2  # + the text view's own padding

    def width_for(self, block: Block | None) -> int:
        return self.widths.get(block.id, self.metrics.content_w) if block is not None else self.metrics.content_w

    def font_for(self, block: Block | None, size: str = "normal"):
        """The font a paragraph is shown in."""
        from gi.repository import Pango

        m = self.metrics
        pt = m.font_pt * {"small": 0.82, "normal": 1.0, "large": 1.2}.get(size, 1.0)
        fd = Pango.FontDescription()
        family = getattr(block, "font", "")
        fd.set_family(PANGO_FAMILY.get(family, family) or m.font_family.split(",")[0].strip().strip('"') or "sans-serif")
        fd.set_absolute_size(m.font_px(getattr(block, "size_pt", 0) or pt) * Pango.SCALE)
        # bold and italic words are wider, so measure as if all of it were when any of it is
        if getattr(block, "bold", False):
            fd.set_weight(Pango.Weight.BOLD)
        if getattr(block, "italic", False):
            fd.set_style(Pango.Style.ITALIC)
        return fd

    def reflow(self) -> None:
        """Lay the sheets out again (text beside a picture changed, or a picture moved)."""
        where = self._cursor()
        self.rebuild()
        if where:
            # at once too: until then the keys typed go wherever GTK put the focus (a table cell, say)
            self._restore_cursor(where)
            GLib.idle_add(lambda: (self._restore_cursor(where), False)[1])

    def reflow_soon(self) -> None:
        GLib.idle_add(lambda: (self.reflow(), False)[1])

    def insert_after(self, block: Block, new: Block, focus: bool = True) -> None:
        if focus:
            self._pending_focus = (new.id, False)
        self.session.insert_after(block, new)

    def remove_and_focus_previous(self, block: Block) -> None:
        blocks = list(self.session.doc.blocks())
        if len(blocks) <= 1:
            return
        i = next(i for i, b in enumerate(blocks) if b.id == block.id)
        prev = blocks[i - 1] if i > 0 else blocks[1]
        self._pending_focus = (prev.id, True)
        self.session.remove_block(block)

    def refresh_block(self, block: Block) -> None:
        """Rebuild one block's view after a property changed (alignment, level, kind...)."""
        slot = self.slots.get(block.id)
        if slot is None:
            return
        self.tables.pop(block.id, None)
        slot.replace_view(self._view_for(block))
        if self.selected_id == block.id:
            self.on_select(block)

    # ------------------------------------------------------------ building
    def _letterhead(self):
        lid = self.session.doc.letterhead_id
        if not lid:
            return None
        try:
            return self.app.library.load_letterhead(lid)
        except KeyError:
            return None

    def _view_for(self, block: Block) -> Gtk.Widget:
        spec = page_views.get(block.type)
        if spec is not None:
            return spec.view(block, self)
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)  # no page view: the form editor, in a box
        frame.add_css_class("pg-fallback")
        frame.append(build_editor(block, self.ctx))
        return frame

    def _apply_metrics(self) -> None:
        self.lh = self._letterhead()
        self.metrics = PageMetrics.for_document(self.session.doc.layout, self.lh, self.zoom)
        css = self.metrics.css(self._scope)
        layout = self.session.doc.layout
        for key in layout.pages:
            if key != "all" and margins_for(layout.pages, int(key)):
                t, r, b, l = (self.metrics.px(m) for m in effective_margins(layout, self.lh, int(key)))
                css += f"\n.{self._scope} .pg-body.{self._scope}-m{key} {{ padding: {t}px {r}px {b}px {l}px; }}"
        self._css.load_from_string(css)

    def rebuild(self, keep_scroll: bool = True) -> None:
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        if focus is not None and focus.is_ancestor(self):
            root.set_focus(None)  # else GTK hands it to the next text box left standing, a table cell say
        adj = self.get_vadjustment()
        pos = adj.get_value()
        old: list = []
        child = self.column.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            old += widgets_of(child)
            self.column.remove(child)
            child = nxt
        discard_later(old)
        self.slots.clear()
        self.tables.clear()
        self.breaks = set()
        self._apply_metrics()
        self.sheets = []
        self.pictures = {}
        self.numbers = {}
        self.frames = {}
        self.drawer = None
        self.held = held(self.session.doc.layout)  # blocks that sit in shapes, not in the text
        there = {b.id for b in self.session.doc.blocks()}
        for ident in [i for i in self.held if i not in there]:  # its block was deleted
            _n, frame = self.held.pop(ident)
            let_go(frame, ident)
            if not frame["block"]:  # nothing left in it: the box goes too
                self._take_frame(frame["id"])
        self.floating: dict = {}  # block id -> (its slot, its height in px on its first sheet)
        self.parts: dict = {}     # shape id -> [(sheet, top mm, height mm)] of what it holds
        self.carried: dict = {}   # block id -> the widgets showing a split table's following sheets
        for pi in range(len(self.session.doc.pages)):
            self._build_page(pi)
        while self.floating and len(self.sheets) < max(sheet for parts in self.parts.values() for sheet, _t, _h in parts):
            self.column.append(self._new_paper(len(self.session.doc.pages) - 1).frame)
        self._decorate_sheets()
        if self.selected_id and self.selected_id not in self.slots:
            self.selected_id = None
            self.on_select(None)
        elif self.selected_id:
            self.slots[self.selected_id].add_css_class("selected")
        if keep_scroll:
            GLib.idle_add(lambda: (adj.set_value(pos), False)[1])
        if self._pending_focus:
            GLib.idle_add(self._do_focus)
        GLib.timeout_add(60, self._hide_signed_hints)  # once the sheets are laid out
        self.after_rebuild()

    def _hide_signed_hints(self) -> bool:
        """No "Click to sign" showing through a signature that has been put there."""
        px = self._px_per_mm()
        for sheet in self.sheets:
            here = [p for p in self.session.doc.pictures if p["sheet"] == sheet.n]
            todo = [sheet.overlay]
            while todo:
                widget = todo.pop()
                if widget.has_css_class("pg-sign-hint"):
                    ok, b = widget.compute_bounds(sheet.overlay)
                    covered = ok and any(p["x"] * px < b.get_x() + b.get_width() and b.get_x() < (p["x"] + p["w"]) * px
                                         and p["y"] * px < b.get_y() + b.get_height() and b.get_y() < (p["y"] + p["h"]) * px
                                         for p in here)
                    widget.set_opacity(0.0 if covered else 1.0)
                child = widget.get_first_child()
                while child is not None:
                    todo.append(child)
                    child = child.get_next_sibling()
        return False

    def focus_block(self, block_id: str, at_end: bool = False, tries: int = 50) -> None:
        """Put the cursor in a block once it is on screen (a tab that was just opened is not yet). The first layout
        passes clear the focus, so for a moment it is put back whenever nothing else has it."""
        slot = self.slots.get(block_id)
        if slot is None or not slot.get_mapped():
            if tries:
                GLib.timeout_add(20, lambda: self.focus_block(block_id, at_end, tries - 1) and False)
            return
        self._pending_focus = (block_id, at_end)
        self._do_focus()
        left = [10]

        def keep() -> bool:
            root, slot = self.get_root(), self.slots.get(block_id)
            if root is not None and slot is not None and root.get_focus() is None:
                slot.focus_primary(at_end)
            left[0] -= 1
            return left[0] > 0

        GLib.timeout_add(100, keep)

    def _do_focus(self) -> bool:
        if not self._pending_focus:
            return False
        bid, at_end = self._pending_focus
        self._pending_focus = None
        slot = self.slots.get(bid)
        if slot is not None:
            slot.focus_primary(at_end)
            self.select(slot.block)
            self._scroll_to(slot)
        return False

    def _scroll_to(self, slot: Gtk.Widget) -> None:
        ok, b = slot.compute_bounds(self.column)
        adj = self.get_vadjustment()
        if ok:
            top, bottom = b.get_y() + self.column.get_margin_top(), b.get_y() + b.get_height() + self.column.get_margin_top()
            if top < adj.get_value() or bottom > adj.get_value() + adj.get_page_size():
                adj.set_value(max(0, top - 80))

    # ------------------------------------------------------------ sheets
    # Each sheet on screen is one sheet of paper. Blocks are packed by their measured height, and a block
    # that doesn't fit starts the next sheet, as it does when printed. Tables and long paragraphs carry on.

    def _build_page(self, pi: int) -> None:
        """The sheets of one document page, appended to the column."""
        page = self.session.doc.pages[pi]
        index = 0
        for full, blocks in page_sheets(page):
            if blocks and self.sheets and all(b.id in self.held for b in blocks):
                index += len(blocks)
                continue  # all of it sits in shapes: no sheet of its own
            if full:
                self._full_sheet(pi, blocks[0])
            else:
                self._flow_sheets(pi, index, blocks)
            index += len(blocks)

    def _new_paper(self, pi: int, full: Block | None = None) -> Sheet:
        paper = Paper(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        paper.add_css_class("pg-paper")
        if full is None and self.session.doc.layout.decor:
            paper.paint = self._paint_decor
        # (the sheet's minimum size comes from CSS min-width/min-height: a size request would also cap its
        # natural height, and an over-long table has to be able to grow past one sheet)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        body.add_css_class("pg-body")
        paper.append(body)
        overlay = Gtk.Overlay(child=paper)
        aside = Gtk.GestureClick(button=3)
        aside.connect("pressed", lambda g, _n, x, y: self._margin_menu(self.sheets[number - 1], x, y) and g.set_state(Gtk.EventSequenceState.CLAIMED))
        overlay.add_controller(aside)
        number = len(self.sheets) + 1
        if full is None and margins_for(self.session.doc.layout.pages, number):
            body.add_css_class(f"{self._scope}-m{number}")  # its padding is set in _apply_metrics
        # exactly the paper's width: long text mustn't stretch the sheet into the spare space
        m = self.metrics
        frame = SheetFrame(overlay, m.page_w)
        sheet = Sheet(len(self.sheets) + 1, overlay, body, frame, pi, full)
        if self.guides or (self.lh is not None and full is None):
            sheet.area = Gtk.DrawingArea(can_target=False)
            sheet.area.set_draw_func(lambda _a, cr, w, h, sheet=sheet: self._draw_sheet(sheet, cr))
            overlay.add_overlay(sheet.area)
        if self.lh is not None and full is None:
            # on the paper, not the body: a padded widget counts from inside its padding, i.e. from the margins
            click = Gtk.GestureClick(button=1)
            click.connect("released", lambda _g, _n, x, y: self._clicked_template(x, y, paper, body))
            paper.add_controller(click)
        self.sheets.append(sheet)
        return sheet

    def _full_sheet(self, pi: int, block: Block) -> None:
        sheet = self._new_paper(pi, block)
        if self.held and not self.floating:
            self.column.append(sheet.frame)  # measured inside a sheet, where the page's styles apply
            self._measure_held(sheet.body)
            self.column.remove(sheet.frame)
        sheet.body.add_css_class("pg-bleed")
        slot = self._slot(pi, block)
        slot.add_css_class("pg-full")
        sheet.body.append(slot)
        self.column.append(sheet.frame)

    # ------------------------------------------------------------ what lies on the sheets
    def _decorate_sheets(self) -> None:
        """Once the number of sheets is known: page numbers, margin lines, pictures and captions."""
        doc, lh = self.session.doc, self.lh
        count = len(self.sheets)
        numbers = sheet_numbers(count, first_numbered(doc.layout, lh), doc.layout.unnumbered, doc.layout.number_start)
        has_numbers = self.has_numbers()
        width, height = page_dims_mm(doc.layout)
        px = self._px_per_mm()
        for sheet, number in zip(self.sheets, numbers):
            sheet.number = number
            if self.guides and (sheet.full is None or hasattr(sheet.full, "box")):
                margin_grips(sheet.overlay, self.margins_of(sheet), width, height, px,
                             lambda m, sheet=sheet: self._preview_margins(sheet, m),
                             lambda m, sheet=sheet: self.set_margins(sheet, m),
                             1000.0 if sheet.full is not None else 100.0)
            shapes = frames_for(doc.layout.pages, sheet.n)
            for laid in lay_frames(shapes, lh.font_family if lh else "sans-serif"):
                item = FrameItem(self, sheet.n, laid, px, sheet.overlay)
                self.frames[(sheet.n, laid.frame["id"])] = item
                sheet.overlay.add_overlay(item)
                for ident in contents(laid.frame):
                    if ident not in self.floating:
                        continue
                    slot, _height = self.floating[ident]
                    x, y, _w, _h = box_of(laid.frame["points"])
                    pad = laid.frame["pad_in"]
                    slot.set_valign(Gtk.Align.START)
                    slot.set_margin_start(int((x + pad) * px))
                    slot.set_margin_top(int((y + pad) * px) + self.offsets.get(ident, 0))
                    # filling between two margins gives exactly the box's width, not the table's natural one
                    slot.set_margin_end(max(0, int(self.paper_mm()[0] * px) - int((x + pad) * px)
                                            - self._held_width(laid.frame)))
                    sheet.overlay.add_overlay(slot)
                    parts = self.parts.get(laid.frame["id"], [])
                    for widget, (m, top, _tall) in zip(self.carried.get(ident, []), parts[1:]):
                        widget.set_valign(Gtk.Align.START)
                        widget.set_margin_start(slot.get_margin_start())
                        widget.set_margin_end(slot.get_margin_end())
                        widget.set_margin_top(int((top + pad) * px))
                        self.sheets[m - 1].overlay.add_overlay(widget)
            if has_numbers:
                family = lh.font_family if lh else "sans-serif"
                for element in number_elements(doc.layout, lh.elements if lh else [], sheet.n, width, height):
                    if number is not None and on_sheet(element, sheet.n):
                        item = NumberItem(self, sheet.n, element, "", family, px, sheet.overlay)
                        self.numbers.setdefault(sheet.n, []).append(item)
                        sheet.overlay.add_overlay(item)
            for picture in doc.pictures:
                if min(picture["sheet"], count) == sheet.n:
                    item = PictureItem(picture, px, sheet.overlay, lambda what, p=picture: self._picture_changed(p, what),
                                       lambda p=picture: self.remove_picture(p))
                    item.paste = self.paste_clipboard
                    self.pictures[picture["id"]] = item
                    sheet.overlay.add_overlay(item)
            if not hasattr(self.session, "saved_id") and (sheet.full is None or count > 1 or has_numbers):
                self.column.insert_child_after(self._caption(sheet, count, has_numbers), sheet.frame)

    def _px_per_mm(self) -> float:
        return self.metrics.px(1000) / 1000

    def margins_of(self, sheet: Sheet) -> tuple:
        full = sheet.full
        if full is not None and hasattr(full, "content_margins"):
            return full.content_margins()
        return effective_margins(self.session.doc.layout, self.lh, sheet.n)

    def set_page_margins(self, n: int, own: bool) -> None:
        """Give sheet `n` margins of its own (starting from what it has now), or take them away."""
        layout = self.session.doc.layout
        set_page(layout.pages, str(n), margins=list(effective_margins(layout, self.lh, n)) if own else None)
        self._changed_soon("page-margins")

    def _preview_margins(self, sheet: Sheet, margins: tuple | None) -> None:
        if margins and sheet.full is not None:  # show where the line will stop, not where the pointer is
            trial = copy.copy(sheet.full)
            trial.items, trial.box = [dict(i) for i in trial.items], list(trial.box)
            trial.set_box(margins, self._held_by_box(sheet)[2])
            margins = tuple(trial.box)
        sheet.dragged = margins
        if sheet.area is not None:
            sheet.area.queue_draw()

    def set_margins(self, sheet: Sheet, margins: tuple) -> None:
        """A margin line was dragged. On a flowing page the document gets its own margins; on an exact copy
        what is inside the box stays inside it (see ExactBlock.set_box); nothing is stretched."""
        if sheet.full is not None:
            self._set_box(sheet, margins)
        else:
            layout = self.session.doc.layout
            if margins_for(layout.pages, sheet.n):
                set_page(layout.pages, str(sheet.n), margins=list(margins))
            else:
                layout.margins_mm, layout.own_margins = margins, True
        self.session.changed("margins")
        GLib.idle_add(lambda: (self.rebuild(), self.on_select(self.selected_block), False)[2])

    def _held_by_box(self, sheet: Sheet) -> tuple[list, list, list]:
        """The shapes and pictures inside an exact copy's margin lines, and the space they take."""
        block, doc = sheet.full, self.session.doc
        shapes = [f for f in frames_for(doc.layout.pages, sheet.n) if block.inside(*box_of(f["points"])[:2])]
        photos = [p for p in doc.pictures if p["sheet"] == sheet.n and block.inside(p["x"], p["y"])]
        boxes = [box_of(f["points"]) for f in shapes] + [(p["x"], p["y"], p["w"], p["h"]) for p in photos]
        return shapes, photos, [(x, y, x + w, y + h) for x, y, w, h in boxes]

    def _set_box(self, sheet: Sheet, margins: tuple) -> None:
        """An exact copy's margin lines, taking along what was inside them."""
        shapes, photos, taken = self._held_by_box(sheet)
        dx, dy = sheet.full.set_box(margins, taken)
        for f in shapes:
            f["points"] = [[round(x + dx, 2), round(y + dy, 2)] for x, y in f["points"]]
        for p in photos:
            p["x"], p["y"] = round(p["x"] + dx, 2), round(p["y"] + dy, 2)

    def _paint_decor(self, cr) -> None:
        width, height = page_dims_mm(self.session.doc.layout)
        px = self._px_per_mm()
        cr.scale(px, px)
        pagepaint.decor(cr, self.session.doc.layout.decor, width, height, self.lh.font_family if self.lh else "sans-serif")

    def _draw_sheet(self, sheet: Sheet, cr) -> None:
        """The template's items (as printed) and, with guides on, margins and marks (screen only)."""
        width, height = page_dims_mm(self.session.doc.layout)
        px = self._px_per_mm()
        cr.scale(px, px)
        layout = self.session.doc.layout
        if self.lh is not None and sheet.full is None and not is_plain(layout.pages, sheet.n):
            for e in self.lh.elements:  # page numbers are separate, draggable widgets
                if e["kind"] != "number" and on_sheet(e, sheet.n):
                    pagepaint.element(cr, placed(e, width, height), self.lh.font_family, self.app.library.get_asset)
        if self.guides:
            pagepaint.margin_box(cr, sheet.dragged or self.margins_of(sheet), width, height, px,
                                 0.85 if sheet.dragged else 0.45)
            if self.lh is not None:
                pagepaint.binding_marks(cr, pagepaint.marks_of(self.lh, width, height), px)

    def _clicked_template(self, x: float, y: float, paper: Gtk.Widget, body: Gtk.Widget) -> None:
        """Clicking something the template put on the page opens the template. `x`, `y` are from the
        paper's corner. A click on the document's own content never does."""
        hit = paper.pick(x, y, Gtk.PickFlags.DEFAULT)
        if hit not in (None, paper, body):
            return
        px = self._px_per_mm()
        width, height = page_dims_mm(self.session.doc.layout)
        for item in self.lh.elements if self.lh else []:
            e = placed(item, width, height)
            if e["x"] <= x / px <= e["x"] + e["w"] and e["y"] <= y / px <= e["y"] + e["h"]:
                root = self.get_root()
                if hasattr(root, "edit_letterhead"):
                    root.edit_letterhead(self.lh)
                return

    def _margin_menu(self, sheet: Sheet, x: float, y: float) -> Gtk.Popover | None:
        """Right-click in a margin: a free text box or a picture exactly there."""
        found, body = sheet.body.compute_bounds(sheet.overlay)  # the text area, padding (= margins) included
        top, right, bottom, left = (self.px(v) for v in self.margins_of(sheet))
        if (found and left <= x - body.get_x() <= body.get_width() - right
                and top <= y - body.get_y() <= body.get_height() - bottom):
            return None  # inside the text area: the block or filler menu has it
        px = self._px_per_mm()
        mx, my = x / px, y / px
        width, height = self.paper_mm()

        def text_box() -> None:
            left, top = max(0.0, min(mx, width - 60)), max(0.0, min(my, height - 14))
            box = new_frame([[left, top], [left + 60, top], [left + 60, top + 14], [left, top + 14]],
                            outline=False, valign="top", align="left")
            key = str(sheet.n)
            set_page(self.session.doc.layout.pages, key, frames=[*self.session.doc.layout.pages.get(key, {}).get("frames", []), box])
            self._changed_soon("free-box")

        return popover_menu(sheet.overlay, [(_("Paste"), self.paste_clipboard,
                                             {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()}),
                                            None, (_("Insert text box"), text_box),
                                            (_("Insert shape…"), lambda: self.shape_menu(sheet.n))], x, y)

    def _caption(self, sheet: Sheet, count: int, has_numbers: bool) -> Gtk.Widget:
        """The small line under a sheet; it opens that page's numbering."""
        text = _("Page {n} of {count}").format(n=sheet.n, count=count)
        if has_numbers:
            text += _(" · numbered {value}").format(value=sheet.number[0]) if sheet.number else _(" · no number")
        button = Gtk.MenuButton(halign=Gtk.Align.CENTER, tooltip_text=_("Page numbering and this page"))
        button.set_child(Gtk.Label(label=text))
        button.add_css_class("pg-number")
        pop = Gtk.Popover()
        pop.connect("show", lambda p: p.set_child(self._sheet_menu(sheet, count, p.popdown)))
        button.set_popover(pop)
        return button

    def _sheet_menu(self, sheet: Sheet, count: int, close: Callable[[], None]) -> Gtk.Widget:
        layout = self.session.doc.layout
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6, margin_bottom=6, margin_start=6,
                      margin_end=6)

        def row(label: str, ic: str, action: Callable[[], None]) -> None:
            b = Gtk.Button()
            inner = Gtk.Box(spacing=8, halign=Gtk.Align.START)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=label))
            b.set_child(inner)
            b.add_css_class("menu-row")
            b.connect("clicked", lambda *_: (close(), GLib.idle_add(lambda: (action(), False)[1])))
            box.append(b)

        skipped = sheet.n in layout.unnumbered or sheet.n < first_numbered(layout, self.lh)
        row(_("Show page number") if skipped else _("Hide page number"), "check" if skipped else "close",
            lambda: self.set_numbered(sheet.n, skipped))
        row(_("Start numbering here"), "arrow_downward", lambda: self.start_numbering(sheet.n))
        line = Gtk.Box(spacing=8, margin_start=8)
        line.append(Gtk.Label(label=_("Start at"), hexpand=True, xalign=0))
        spin = Gtk.SpinButton.new_with_range(0, 100000, 1)
        calm(spin).set_value(layout.number_start)
        spin.update_property([Gtk.AccessibleProperty.LABEL], [_("First number")])
        spin.connect("value-changed", lambda w: self._set_number_start(w.get_value_as_int()))
        line.append(spin)
        box.append(line)
        if self.lh is not None:
            plain = is_plain(layout.pages, sheet.n)
            row(_("Show header and footer") if plain else _("Hide header and footer"), "visibility",
                lambda: self.set_plain(sheet.n, not plain))
        if not self.has_numbers():
            row(_("Add page numbers"), "tag", self.add_numbers)
        elif layout.number:
            row(_("Remove page numbers"), "close", self.reset_number)
        own = bool(margins_for(layout.pages, sheet.n))
        if sheet.full is None:
            row(_("Use document margins") if own else _("Different margins for this page"), "tune",
                lambda: self.set_page_margins(sheet.n, not own))
        row(_("Insert shape…"), "crop_square", lambda: self.shape_menu(sheet.n))
        pages = self.session.doc.pages
        if len(pages) > 1:
            mine = [s.n for s in self.sheets if s.page == sheet.page]
            label = _("Delete this page and its content") if len(mine) == 1 else \
                _("Delete pages {value}–{value2} (one run of content)").format(value=mine[0], value2=mine[-1])
            row(label, "delete", lambda: self.session.remove_page(sheet.page, (mine[0], len(mine))))
        return box

    def set_numbered(self, n: int, numbered: bool) -> None:
        layout = self.session.doc.layout
        rest = [v for v in layout.unnumbered if v != n]
        layout.unnumbered = rest if numbered else sorted([*rest, n])
        if numbered and n < first_numbered(layout, self.lh):
            layout.number_from = n
        self._numbering_changed()

    def start_numbering(self, n: int) -> None:
        """No numbers before sheet `n`; it and the ones after are numbered."""
        layout = self.session.doc.layout
        layout.number_from = n
        layout.unnumbered = [v for v in layout.unnumbered if v > n]
        self._numbering_changed()

    def _set_number_start(self, value: int) -> None:
        self.session.doc.layout.number_start = value
        self.session.changed("number-start")
        count = len(self.sheets)
        lh, layout = self.lh, self.session.doc.layout
        for sheet, number in zip(self.sheets, sheet_numbers(count, first_numbered(layout, lh), layout.unnumbered, value)):
            sheet.number = number
            if sheet.area is not None:
                sheet.area.queue_draw()
            for item in self.numbers.get(sheet.n, []):
                item.queue_draw()

    def _numbering_changed(self) -> None:
        self.session.changed("numbering")
        self.rebuild()

    # ------------------------------------------------------------ pictures
    def add_picture(self, data: bytes, mime: str, anchor: Gtk.Widget | None = None, photo: bool = False) -> dict | None:
        """Put a picture on a sheet: over `anchor` (a signature line), else by the selected block, else
        on the sheet in view.

        A signature goes in front of the text and only prints on filled copies; a `photo` is part of the
        document, and text wraps around its visible shape."""
        ratio = pagepaint.ratio_of(data)
        doc = self.session.doc
        if ratio is None:
            self.toast(_("That picture can't be read."))
            return None
        if len(doc.pictures) >= MAX_PICTURES:
            self.toast(_("This document already holds as many pictures as it can."))
            return None
        width_mm, height_mm = page_dims_mm(doc.layout)
        w, tallest = (min(70.0, width_mm * 0.4), 90.0) if photo else (min(45.0, width_mm / 2), 30.0)
        if w * ratio > tallest:  # tall pictures: limit the height instead
            w = tallest / ratio
        if anchor is not None:  # a signature goes exactly on its line
            sheet, x, y = self._spot_for(anchor, w, w * ratio, over=True)
            x = max(0.0, min(x, width_mm - w))
            y = max(0.0, min(y, height_mm - w * ratio))
        else:
            sheet, x, y = self._free_spot(w, w * ratio, photo)
        picture = new_picture(data, mime, sheet, x, y, w, ratio, filled_only=not photo,
                              wrap="shape" if photo else "front", shape=pagepaint.outline(data))
        doc.pictures.append(picture)
        self.session.changed(None)
        self.rebuild()
        GLib.idle_add(lambda: (picture["id"] in self.pictures and self.pictures[picture["id"]].grab_focus(), False)[1])
        return picture

    def _free_spot(self, w: float, h: float, photo: bool) -> tuple[int, float, float]:
        """(sheet, x, y) for something new: below the selected block, else at the top of what is on screen,
        moved on until it covers no picture or shape."""
        doc = self.session.doc
        px = self._px_per_mm()
        paper_w, paper_h = self.paper_mm()
        selected = self.slots.get(self.selected_id or "")
        if selected is not None and not getattr(selected.block, "full_page", False):
            n, _x, near = self._spot_for(selected, w, h, over=False)
        else:
            n = self.sheet_in_view()
            ok, b = self.sheets[n - 1].overlay.compute_bounds(self.column)
            seen = self.get_vadjustment().get_value() - self.column.get_margin_top() - (b.get_y() if ok else 0)
            near = seen / px + 8
        for sheet in range(n, len(self.sheets) + 1):
            top, right, bottom, left = effective_margins(doc.layout, self.lh, sheet)
            sides = [paper_w - right - w, left, (paper_w - w) / 2]
            if not photo:
                sides = sides[::-1]  # a signature starts in the middle
            lowest = max(top, paper_h - bottom - h)
            start = min(max(near if sheet == n else top, top), lowest)
            taken = [(p["x"], p["y"], p["w"], p["h"]) for p in doc.pictures if p["sheet"] == sheet]
            taken += [box_of(f["points"]) for f in frames_for(doc.layout.pages, sheet)]
            steps = int((lowest - top) // 5) + 1
            down = [start + 5 * i for i in range(steps) if start + 5 * i <= lowest]
            for y in [*down, *(top + 5 * i for i in range(steps) if top + 5 * i < start)]:
                for x in sides:
                    if not any(x < a + c + 3 and a < x + w + 3 and y < b_ + d + 3 and b_ < y + h + 3
                               for a, b_, c, d in taken):
                        return sheet, round(x, 2), round(y, 2)
        top, right, bottom, _left = effective_margins(doc.layout, self.lh, n)  # full everywhere: overlap, in sight
        return n, round(paper_w - right - w, 2), round(min(max(near, top), max(top, paper_h - bottom - h)), 2)

    def _spot_for(self, widget: Gtk.Widget | None, w: float, h: float, over: bool) -> tuple[int, float, float]:
        px = self._px_per_mm()
        if isinstance(widget, BlockSlot) and getattr(widget.block, "full_page", False):
            widget = None  # an exact copy is the whole sheet: "below it" means nothing
        if widget is not None:
            for sheet in self.sheets:
                if widget.is_ancestor(sheet.overlay):
                    ok, b = widget.compute_bounds(sheet.overlay)
                    if ok and b.get_width():
                        x = (b.get_x() + b.get_width() / 2) / px - w / 2
                        y = (b.get_y() + b.get_height()) / px - h if over else (b.get_y() + b.get_height()) / px + 2
                        return sheet.n, x, y
        adj = self.get_vadjustment()
        middle = adj.get_value() + adj.get_page_size() / 2
        best = self.sheets[0]
        for sheet in self.sheets:
            ok, b = sheet.overlay.compute_bounds(self.column)
            if ok and b.get_y() <= middle:
                best = sheet
        width_mm, height_mm = page_dims_mm(self.session.doc.layout)
        return best.n, (width_mm - w) / 2, height_mm * 0.6

    def _picture_changed(self, picture: dict, what: str) -> None:
        height = page_dims_mm(self.session.doc.layout)[1]
        sheet = min(picture["sheet"], len(self.sheets))
        middle = picture["y"] + picture["h"] / 2
        moved = 1 if middle > height and sheet < len(self.sheets) else -1 if middle < 0 and sheet > 1 else 0
        if moved:  # dragged onto the next or previous sheet
            picture["sheet"], picture["y"] = sheet + moved, round(max(0.0, picture["y"] - moved * height), 2)
        else:
            picture["y"] = round(max(0.0, min(picture["y"], height - 3)), 2)
            if picture["id"] in self.pictures:
                self.pictures[picture["id"]].place()
        self.session.changed(f"picture:{picture['id']}:{what}")
        self._hide_signed_hints()
        if moved or what == "wrap" or picture["wrap"] != "front":
            focus = picture["id"]

            def again() -> bool:
                self.rebuild()
                if focus in self.pictures:
                    self.pictures[focus].grab_focus()
                return False

            GLib.idle_add(again)

    def paste_object(self, kind: str, data: dict) -> None:
        """A picture, shape or block copied here or in another document."""
        doc = self.session.doc
        if kind == "block":
            block = block_from_dict(data)
            block.id = new_id()
            self.insert_after_selection(block)
            return
        inside = data.get("held") if kind == "shape" else None
        thing = clean_picture(data) if kind == "picture" else clean_frame(data) if kind == "shape" else None
        if thing is None:
            return
        n = self._spot_for(self.slots.get(self.selected_id or ""), 10, 10, over=False)[0]
        thing["id"] = new_id()
        if kind == "picture":
            if len(doc.pictures) >= MAX_PICTURES:
                self.toast(_("This document already holds as many pictures as it can."))
                return
            thing["sheet"] = n
            while any(p["sheet"] == n and abs(p["x"] - thing["x"]) < 1 and abs(p["y"] - thing["y"]) < 1 for p in doc.pictures):
                thing["x"], thing["y"] = thing["x"] + 6, thing["y"] + 6
            doc.pictures.append(thing)
        else:
            there = frames_for(doc.layout.pages, n)
            while any(box_of(f["points"])[:2] == box_of(thing["points"])[:2] for f in there):
                thing["points"] = [[x + 6, y + 6] for x, y in thing["points"]]
            thing["block"], thing["more"] = "", []
            dicts = inside.get("blocks", []) if isinstance(inside, dict) and inside.get("type") == "group" else [inside]
            for found in dicts:  # saved or copied with its contents
                if not (isinstance(found, dict) and isinstance(found.get("type"), str)) or found["type"] in ("shape", "exact", "group"):
                    continue
                block = block_from_dict(found)
                block.id = new_id()
                doc.pages[-1].blocks.append(block)
                if thing["block"]:
                    thing["more"].append(block.id)
                else:
                    thing["block"] = block.id
            _w, paper_h = self.paper_mm()
            for _again in range(len(there)):  # clear of the other shapes
                x, y, w, h = box_of(thing["points"])
                under = [fy + fh + 3 for fx, fy, fw, fh in (box_of(f["points"]) for f in there)
                         if x < fx + fw and fx < x + w and y < fy + fh and fy < y + h]
                if not under or max(under) + h > paper_h:
                    break
                thing["points"] = [[px, py + max(under) - y] for px, py in thing["points"]]
            set_page(doc.layout.pages, str(n), frames=[*there, thing])
        self._changed_soon("paste")

    def remove_picture(self, picture: dict) -> None:
        doc = self.session.doc
        doc.pictures = [p for p in doc.pictures if p["id"] != picture["id"]]
        self.session.changed(None)
        GLib.idle_add(lambda: (self.rebuild(), False)[1])

    def set_guides(self, shown: bool) -> None:
        if shown != self.guides:
            self.guides = shown
            self.rebuild()

    def _slot(self, pi: int, block: Block) -> BlockSlot:
        slot = BlockSlot(block, self._view_for(block))
        self._wire_slot(slot, pi)
        self.slots[block.id] = slot
        return slot

    def _flow_sheets(self, pi: int, first: int, blocks: list[Block]) -> None:
        gap_h = self._gap_height()
        sheet = self._new_paper(pi)
        self.column.append(sheet.frame)  # parented first: sizes are only right once the page's styles apply
        body = sheet.body
        top_gap = self._gap(pi, first, gap_h)
        top_gap.add_css_class("pg-first-gap")  # pulled up into the margin: the first block starts where it prints
        body.append(top_gap)
        if self.held and not self.floating:
            self._measure_held(body)
        rows = []
        for i, block in enumerate(blocks):
            if block.id in self.held:
                continue
            slot, gap = self._slot(pi, block), self._gap(pi, first + i + 1, gap_h)
            body.append(slot)
            body.append(gap)
            rows.append((slot, gap))

        current, used, on_sheet = body, 0, 0
        stairs = self._stairs(sheet.n)
        flowing = flows(self.session.doc.layout, self._obstacles()) or bool(self.held)
        for slot, gap in rows:
            self._size_for(slot, sheet.n)
            self._wrap(slot, sheet.n, stairs, used)
            need = self._height(slot, sheet.n) + gap_h
            splits = hasattr(slot.view, "break_rows")
            cuts = slot.view.break_rows(self._usable_height(sheet.n) - used, self._usable_height(sheet.n)) if splits else []
            if on_sheet and used + need > self._usable_height(sheet.n) and not cuts:
                sheet = self._new_paper(pi)
                self.column.append(sheet.frame)
                current, used, on_sheet = sheet.body, 0, 0
                self.breaks.add(slot.block.id)
                stairs = self._stairs(sheet.n)
                self._size_for(slot, sheet.n)
                self._wrap(slot, sheet.n, stairs, used)
                need = self._height(slot, sheet.n) + gap_h
                cuts = slot.view.break_rows(self._usable_height(sheet.n), self._usable_height(sheet.n)) if splits else []
            if current is not body:
                body.remove(slot)
                body.remove(gap)
                current.append(slot)
                current.append(gap)
            if cuts:  # a long table carries on, header repeated, as it prints
                self.breaks.update(f"{slot.block.id}:{row}" for row in cuts)
                current.remove(gap)
                for part in slot.view.split(cuts):
                    sheet = self._new_paper(pi)
                    self.column.append(sheet.frame)
                    sheet.body.append(part)
                current, used, on_sheet = sheet.body, self._height(part, sheet.n) + gap_h, 1
                current.append(gap)
                stairs = self._stairs(sheet.n)
                continue
            # a paragraph longer than the room on its sheet carries on over the next ones
            if not on_sheet and flowing and need > self._usable_height(sheet.n) and hasattr(slot.view, "continuation"):
                cut = self._wrap(slot, sheet.n, stairs, used, self._usable_height(sheet.n))
                if cut:
                    current.remove(gap)
                    sheet, used = self._carry_on(pi, slot, cut, gap_h)
                    current, on_sheet = sheet.body, 1
                    current.append(gap)
                    stairs = self._stairs(sheet.n)
                    continue
            used += need
            on_sheet += 1

        end = first + len(blocks)
        filler = Gtk.Box(vexpand=True)  # the empty rest of the page: right-click to add things
        filler.add_css_class("pg-filler")
        filler.set_tooltip_text(_("Right-click to add text, a table, a picture…"))
        current.append(filler)
        right = Gtk.GestureClick(button=3)
        right.connect("pressed", lambda g, n, x, y: popover_menu(filler, [
            ("Paste", self.paste_clipboard, {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()}),
            None, ("Insert", self.insert_entries(pi, end))], x, y))
        filler.add_controller(right)

    # ------------------------------------------------------------ numbers
    def has_numbers(self) -> bool:
        return bool(self.session.doc.layout.number) or self.lh is not None and any(
            e["kind"] == "number" for e in self.lh.elements)

    def number_of(self, n: int):
        return self.sheets[n - 1].number if 0 < n <= len(self.sheets) else None

    def _own_number(self) -> dict:
        """The document's own copy of the page number, made from the template's the first time it moves."""
        layout = self.session.doc.layout
        if layout.number is None:
            width, height = page_dims_mm(layout)
            given = number_elements(layout, self.lh.elements if self.lh else [], 0, width, height)
            layout.number = given[0] if given else default_number(width, height)
        return layout.number

    def move_number(self, n: int, x: float, y: float) -> None:
        width, height = page_dims_mm(self.session.doc.layout)
        item = self._own_number()
        x = round(max(0.0, min(x, width - item["w"])), 1)
        y = round(max(0.0, min(y, height - 4)), 1)
        layout = self.session.doc.layout
        if "number" in layout.pages.get(str(n), {}):
            set_page(layout.pages, str(n), number=[x, y])
        else:
            item["x"], item["y"] = x, y
        self._changed_soon("number-move")

    def separate_number(self, n: int, separate: bool) -> None:
        layout = self.session.doc.layout
        item = self._own_number()
        set_page(layout.pages, str(n), number=[item["x"], item["y"]] if separate else None)
        self._changed_soon("number-separate")

    def style_number(self, **style) -> None:
        self._own_number().update(style)
        self._changed_soon("number-style")

    def add_numbers(self) -> None:
        self._own_number()
        self._changed_soon("number-add")

    def reset_number(self) -> None:
        """Back to the template's page number (or none), on every page."""
        layout = self.session.doc.layout
        layout.number = None
        for key in list(layout.pages):
            set_page(layout.pages, key, number=None)
        self._changed_soon("number-reset")

    def set_plain(self, n: int, plain: bool) -> None:
        set_page(self.session.doc.layout.pages, str(n), plain=plain)
        self._changed_soon("plain")

    def _changed_soon(self, key: str) -> None:
        self.session.changed(key)

        def again() -> bool:
            self.rebuild()
            self.on_select(self.selected_block)
            return False

        GLib.idle_add(again)

    # ------------------------------------------------------------ text shapes
    def sheet_in_view(self) -> int:
        adj = self.get_vadjustment()
        middle = adj.get_value() + adj.get_page_size() / 2
        found = 1
        for sheet in self.sheets:
            ok, b = sheet.overlay.compute_bounds(self.column)
            if ok and b.get_y() <= middle:
                found = sheet.n
        return found

    def shape_menu(self, n: int) -> None:
        from .shapes import shape_panel

        pop = Gtk.Popover()
        pop.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = self.get_width() // 2, 24, 1, 1
        pop.set_pointing_to(rect)
        pop.set_child(shape_panel(self, n, pop.popdown))
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def start_shape(self, n: int, tool: str) -> ShapeDrawer | None:
        """Cover sheet `n` with a drawing surface."""
        self.cancel_shape()
        if not 0 < n <= len(self.sheets):
            return None

        def done(points: list | None) -> None:
            self.cancel_shape()
            if points:
                self.set_shape(n, points)

        self.drawer = ShapeDrawer(tool, self._px_per_mm(), done, self.pen["smoothing"])
        self.sheets[n - 1].overlay.add_overlay(self.drawer)
        GLib.idle_add(lambda: (self.drawer is not None and self.focus_in_place(self.drawer), False)[1])
        return self.drawer

    def cancel_shape(self) -> None:
        if self.drawer is not None and self.drawer.get_parent() is not None:
            self.drawer.get_parent().remove_overlay(self.drawer)
        self.drawer = None

    def _obstacles(self) -> list:
        return obstacles(self.session.doc.layout.pages, self.session.doc.pictures, getattr(self, "parts", None))

    def _held_width(self, frame: dict) -> int:
        return max(40, int((box_of(frame["points"])[2] - 2 * frame["pad_in"]) * self._px_per_mm()))

    def _split_text(self, view: Gtk.Widget, frame: dict, height: int) -> tuple[list, list]:
        """A paragraph too long for the rest of its sheet: (widgets for the following sheets, px heights)."""
        n = self.held[frame["block"]][0]
        _x, y, _w, _h = box_of(frame["points"])
        room = self.metrics.page_h - self.metrics.px(effective_margins(self.session.doc.layout, self.lh, n)[2])
        room -= round((y + frame["pad_in"]) * self._px_per_mm())
        if height <= room:
            return [], [height]
        wide = self._held_width(frame)
        none, free = (lambda a, b: (0.0, 0.0)), (lambda a, b: [(0.0, float(wide))])
        cut = view.wrap(none, free, 0, max(1, room))
        if not cut:
            return [], [height]
        widgets, heights = [], [view.measure(Gtk.Orientation.VERTICAL, wide)[1]]
        offset, sheet = cut, n + 1
        while offset and len(widgets) < 100:
            part, again = view.continuation(free, offset, self._usable_height(sheet))
            widgets.append(part)
            heights.append(part.measure(Gtk.Orientation.VERTICAL, wide)[1])
            offset = again if again and again > offset else None
            sheet += 1
        return widgets, heights

    def _split_held(self, view: Gtk.Widget, frame: dict, height: int) -> tuple[list, list]:
        """(rows each following sheet starts with, height in px on each sheet) of what a shape holds."""
        if hasattr(view, "continuation"):
            return self._split_text(view, frame, height)
        if not hasattr(view, "break_rows"):
            return [], [height]
        n = self.held[frame["block"]][0]
        _x, y, _w, _h = box_of(frame["points"])
        px = self._px_per_mm()
        room = self.metrics.page_h - self.metrics.px(effective_margins(self.session.doc.layout, self.lh, n)[2])
        room -= round((y + frame["pad_in"]) * px)
        cuts = view.break_rows(room, self._usable_height(n + 1))
        if cuts is None:  # not even one row fits: put one there anyway
            one = view.part_heights([1])[0] if len(view.block.rows) > 1 else height
            cuts = view.break_rows(one, self._usable_height(n + 1)) or []
        return (cuts, view.part_heights(cuts)) if cuts else ([], [height])

    def _record_parts(self, ident: str, view: Gtk.Widget, cuts: list, heights: list) -> None:
        n, frame = self.held[ident]
        px, pad = self._px_per_mm(), frame["pad_in"]
        _x, y, _w, _h = box_of(frame["points"])
        parts = [(n, y, heights[0] / px + 2 * pad)]
        for k, tall in enumerate(heights[1:], 1):
            parts.append((n + k, effective_margins(self.session.doc.layout, self.lh, n + k)[0] - pad, tall / px + 2 * pad))
        self.parts[frame["id"]] = parts
        if cuts:  # a table is cut at rows; a paragraph already made its widgets
            self.carried[ident] = view.split(cuts) if hasattr(view, "break_rows") else cuts

    def unplace(self, block: Block) -> None:
        found = self.held.get(block.id)
        if not found:
            return
        if len(contents(found[1])) > 1:  # the others stay in the shape
            let_go(found[1], block.id)
            self._changed_soon("shape-out")
        else:
            self.remove_frame(found[1])

    def put_inside(self, frame: dict, block: Block) -> None:
        """A new block inside this shape."""
        self.session.doc.pages[-1].blocks.append(block)
        if frame["block"]:  # below what is there
            frame["more"] = [*frame["more"], block.id]
        else:
            frame.update(block=block.id, wrap=True, continues=False, outline=False, pad_in=0.0, pad_out=1.5)
        self._changed_soon("shape-block")

    def _held_size(self, slot: Gtk.Widget, frame: dict) -> tuple[int, int]:
        """(width, height) in px a held table takes: the box's width, or more if it can't get that narrow."""
        if hasattr(slot.view, "set_room"):
            slot.view.set_room(self._held_width(frame))
        width = max(self._held_width(frame), slot.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        return width, slot.measure(Gtk.Orientation.VERTICAL, width)[1]

    def _measure_held(self, body: Gtk.Box) -> None:
        """Build the held tables before the text is laid out around them, and grow any box too small for its
        table, so nothing overlaps. Measured inside a sheet, where the page's styles apply."""
        done: set = set()
        self.offsets = {}
        where = {b.id: (pi, b) for pi, page in enumerate(self.session.doc.pages) for b in page.blocks}
        for ident, (_n, frame) in self.held.items():  # blocks sharing a shape are stacked, not split
            ids = [i for i in contents(frame) if i in where]
            if frame["id"] in done or len(ids) < 2:
                continue
            done.add(frame["id"])
            x, y, w, h = box_of(frame["points"])
            px, down = self._px_per_mm(), 0
            for i in ids:
                pi, block = where[i]
                if block.type == "text":
                    self.widths[block.id] = self._held_width(frame)
                slot = self._slot(pi, block)
                body.append(slot)
                _width, height = self._held_size(slot, frame)
                body.remove(slot)
                self.floating[i] = (slot, height)
                self.offsets[i] = down
                down += height + round(STACK_GAP * px)
            tall = (down - round(STACK_GAP * px)) / px + 2 * frame["pad_in"]
            if abs(tall - h) > 0.01:
                frame["points"] = fitted(frame["points"], x, y, w, round(tall, 2))
            self.parts[frame["id"]] = [(self.held[ids[0]][0], y, round(tall, 2))]
        for pi, page in enumerate(self.session.doc.pages):
            for block in page.blocks:
                if block.id not in self.held or self.held[block.id][1]["id"] in done:
                    continue
                frame = self.held[block.id][1]
                if getattr(block, "width_pct", 100) < 100:  # a narrower table: its box narrows to it
                    x, y, w, h = box_of(frame["points"])
                    inner = (w - 2 * frame["pad_in"]) * block.width_pct / 100 + 2 * frame["pad_in"]
                    frame["points"] = fitted(frame["points"], x, y, round(inner, 2), h)
                    edges = block.column_edges()
                    block.set_widths([(b - a) * 100 / edges[-1] for a, b in zip(edges, edges[1:])])
                if block.type == "text":
                    self.widths[block.id] = self._held_width(frame)  # it wraps to the box, not the page
                slot = self._slot(pi, block)
                body.append(slot)
                width, height = self._held_size(slot, frame)
                cuts, heights = self._split_held(slot.view, frame, height)
                body.remove(slot)
                height = heights[0]
                self.floating[block.id] = (slot, height)
                x, y, w, h = box_of(frame["points"])
                px, pad = self._px_per_mm(), 2 * frame["pad_in"]
                need_w = max(w, round(width / px + pad, 2)) if width > self._held_width(frame) else w
                need_h = round(height / px + pad, 2)  # exactly the table: no spare room
                if (need_w, need_h) != (w, h):
                    frame["points"] = fitted(frame["points"], max(0.0, min(x, self.paper_mm()[0] - need_w)), y,
                                             need_w, need_h)
                self._record_parts(block.id, slot.view, cuts, heights)

    def place_freely(self, block: Block, to: tuple[int, float, float] | None = None) -> None:
        """Take a block out of the text into a box of its own, where it is now or at `to` (sheet, x mm, y mm)."""
        slot = self.slots.get(block.id)
        if slot is None:
            return
        px = self._px_per_mm()
        for sheet in self.sheets:
            ok, bounds = slot.compute_bounds(sheet.overlay)
            if ok and slot.is_ancestor(sheet.overlay):
                break
        else:
            return
        paper_w, paper_h = self.paper_mm()
        n, x, y = to or (sheet.n, bounds.get_x() / px, bounds.get_y() / px)
        w, h = min(paper_w, bounds.get_width() / px), 10.0  # grows to fit the table exactly
        x, y = max(0.0, min(x, paper_w - w)), max(0.0, min(y, paper_h - 10))  # dropped past an edge: moved in, not squeezed
        self._hold(block.id, n, new_frame(rectangle(x, y, x + w, y + h), wrap=True, outline=False, pad_in=0.0,
                                                pad_out=1.5, block=block.id))

    def move_to_sheet(self, frame: dict, n: int, x: float, y: float) -> None:
        """A box dragged onto another sheet, its corner now at (x, y) mm there."""
        paper_w, paper_h = self.paper_mm()
        left, top, w, h = box_of(frame["points"])
        dx, dy = max(0.0, min(x, paper_w - w)) - left, max(0.0, min(y, paper_h - h)) - top
        self._take_frame(frame["id"])
        frame["points"] = [[round(a + dx, 2), round(b + dy, 2)] for a, b in frame["points"]]
        pages = self.session.doc.layout.pages
        set_page(pages, str(n), frames=[*pages.get(str(n), {}).get("frames", []), frame])
        self._changed_soon("shape-sheet")

    def resize_held(self, frame: dict, taller_mm: float) -> None:
        """The box of a table was dragged taller or shorter: share that out over its rows."""
        te = self.tables.get(frame["block"])
        if te is None or abs(taller_mm) < 1:
            return
        px = self._px_per_mm()
        heights: dict[int, float] = {}
        for cell in te._cells_placed():
            r, _c, rows, _cols = cell.at
            if r is not None and rows == 1:
                heights[r] = cell.get_height() / px
        for r, mm in heights.items():
            te.resize_row(r, max(0.1, mm + taller_mm / len(heights)))

    def _hold(self, ident: str, n: int, frame: dict) -> None:
        pages = self.session.doc.layout.pages
        set_page(pages, str(n), frames=[*pages.get(str(n), {}).get("frames", []), frame])
        self._changed_soon("table-place")

    def paper_mm(self) -> tuple[float, float]:
        return page_dims_mm(self.session.doc.layout)

    def set_shape(self, n: int, points: list) -> dict:
        """A new text shape on sheet `n` (or on every page)."""
        pages = self.session.doc.layout.pages
        key = "all" if self.shape_for_all else str(n)
        width, height = self.paper_mm()
        frame = new_frame([[max(0.0, min(width, x)), max(0.0, min(height, y))] for x, y in points], wrap=True,
                          outline=self.pen["line"] > 0, line=self.pen["line"] or 0.3, pad_in=self.pen["pad_in"],
                          pad_out=self.pen["pad_out"])
        if frame is None or min(box_of(frame["points"])[2:]) < 5:
            return None
        set_page(pages, key, frames=[*pages.get(key, {}).get("frames", []), frame])
        self._changed_soon("shape")
        GLib.timeout_add(150, lambda: ((n, frame["id"]) in self.frames and self.frames[(n, frame["id"])].grab_focus(), False)[1])
        return frame

    def frame_changed(self, frame: dict, what: str, relayout: bool) -> None:
        """A shape was edited. Moving it rebuilds the view; typing only redraws the shapes (so the writing
        box stays open)."""
        self.session.changed(f"frame:{frame['id']}:{what}")
        if relayout:
            focused = next((key for key, item in self.frames.items() if item.has_focus()), None)

            def again() -> bool:
                self.rebuild()
                if focused:
                    self._refocus_frame(*focused)
                return False

            GLib.idle_add(again)
            return
        doc, lh = self.session.doc, self.lh
        for sheet in self.sheets:
            for laid in lay_frames(frames_for(doc.layout.pages, sheet.n), lh.font_family if lh else "sans-serif"):
                item = self.frames.get((sheet.n, laid.frame["id"]))
                if item is not None:
                    item.laid, item.frame = laid, laid.frame
                    item.place()  # (a thicker outline needs more room around the box)

    def frame_on_every_page(self, frame: dict) -> bool:
        found = find_frame(self.session.doc.layout.pages, frame["id"])
        return bool(found) and found[0] == "all"

    def _take_frame(self, ident: str) -> dict | None:
        pages = self.session.doc.layout.pages
        found = find_frame(pages, ident)
        if not found:
            return None
        key, frame = found
        set_page(pages, key, frames=[f for f in pages[key]["frames"] if f["id"] != ident] or None)
        return frame

    def _refocus_frame(self, n: int, ident: str) -> None:
        GLib.timeout_add(60, lambda: ((n, ident) in self.frames and self.frames[(n, ident)].grab_focus(), False)[1])

    def set_frame_every(self, frame: dict, n: int, every: bool) -> None:
        taken = self._take_frame(frame["id"])
        if taken is None:
            return
        pages, key = self.session.doc.layout.pages, "all" if every else str(n)
        set_page(pages, key, frames=[*pages.get(key, {}).get("frames", []), taken], free=False)
        self._changed_soon("shape-scope")

    def duplicate_frame(self, frame: dict, n: int) -> None:
        x, y, w, h = box_of(frame["points"])
        width, height = self.paper_mm()
        dx = 8 if x + w + 8 <= width else -8
        dy = 8 if y + h + 8 <= height else -8
        copy = new_frame([[px + dx, py + dy] for px, py in frame["points"]],
                         **{k: v for k, v in frame.items() if k not in ("points", "id", "block", "more")})
        by_id = {b.id: b for b in self.session.doc.blocks()}
        twins = []
        for inside in [by_id[i] for i in contents(frame) if i in by_id]:  # duplicating takes them along
            twin = block_from_dict(inside.to_dict())
            twin.id = new_id()
            self.session.doc.pages[-1].blocks.append(twin)
            twins.append(twin.id)
        if twins:
            copy["block"], copy["more"] = twins[0], twins[1:]
        pages = self.session.doc.layout.pages
        found = find_frame(pages, frame["id"])
        key = found[0] if found else str(n)
        set_page(pages, key, frames=[*pages.get(key, {}).get("frames", []), copy])
        self._changed_soon("shape-copy")

    def remove_frame(self, frame: dict) -> None:
        if self._take_frame(frame["id"]) is not None:
            self._changed_soon("shape-remove")

    def clear_frames(self, n: int) -> None:
        """No shapes on this page; those meant for every page stay on the others."""
        pages = self.session.doc.layout.pages
        set_page(pages, str(n), frames=None, free=bool(pages.get("all", {}).get("frames")))
        self._changed_soon("shape-clear")

    # ------------------------------------------------------------ text around pictures and inside shapes
    def _clicked_away(self, x: float, y: float) -> None:
        """A click on empty paper or around it leaves the field being typed in, so it shows as it prints."""
        hit = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        parent = hit.get_parent() if hit is not None else None
        empty = (hit is None or hit is self.column or isinstance(hit, Gtk.Viewport) or hit.has_css_class("pg-paper")
                 or hit.has_css_class("pg-body") or hit.has_css_class("pg-filler") or (parent is not None and parent.has_css_class("pg-gap")))
        if empty and self.get_root() is not None:
            self.get_root().set_focus(None)

    def focus_in_place(self, widget: Gtk.Widget) -> None:
        """Focus something already under the pointer: scrolling "to" it would move it away."""
        viewport = self.get_child()
        viewport.set_scroll_to_focus(False)
        widget.grab_focus()
        viewport.set_scroll_to_focus(True)

    def see_through(self, on: bool) -> None:
        """Fade pictures and shapes and let clicks pass, while the text running around them is typed."""
        held = [entry[0] for entry in getattr(self, "floating", {}).values()]  # tables placed in shapes
        for item in [*self.pictures.values(), *self.frames.values(), *held]:
            item.set_opacity(0.2 if on else 1.0)
            item.set_can_target(not on)

    def _stairs(self, n: int) -> tuple[list, list] | None:
        """What text keeps out of on sheet `n`, or None when it has the whole text area."""
        doc = self.session.doc
        if not flows(doc.layout, self._obstacles()):
            return None
        stairs = sheet_staircases(doc.layout, self.lh, self._obstacles(), n)
        return stairs if any(stairs) else None

    def _free(self, n: int):
        """The gaps of sheet `n` that a line of text can use, in sheet pixels."""
        px = self._px_per_mm()
        taken = sheet_blocked(self.session.doc.layout, self.lh, self._obstacles(), n)
        _t, right, _b, left = effective_margins(self.session.doc.layout, self.lh, n)
        width = self.paper_mm()[0] - left - right
        return lambda a, b: [(x1 * px, x2 * px) for x1, x2 in gaps(taken, width, a / px, b / px)]

    def _wrap(self, slot: BlockSlot, n: int, stairs, top: int, limit: int | None = None) -> int | None:
        """Keep one block clear of what is on the sheet; `top` is where it starts below the text area's
        top. A paragraph given a `limit` returns where the next sheet has to take over."""
        px = self._px_per_mm()
        wrap = getattr(slot.view, "wrap", None)
        for side in (slot.set_margin_start, slot.set_margin_end, slot.set_margin_top):
            side(0)
        if stairs is None and limit is None:
            return None
        stairs = stairs or ([], [])

        def inside(a: float, b: float) -> tuple[float, float]:
            left, right = insets(*stairs, a / px, b / px)
            return left * px, right * px

        if wrap is not None:  # a paragraph: line by line
            return wrap(inside, self._free(n), top, limit)
        height, down = self._height(slot), 0
        # anything else goes below, as print does with what it lays out as a table (tables, fields, signatures);
        # a space just stays (in print it runs under the shape)
        aside = getattr(slot.view, "beside_shapes", False)
        while True:
            left, right = inside(top + down, top + down + height)
            room = self._content_width() - left - right >= self.px(MIN_LINE) * 2 if aside else not (left or right)
            if room or down > self._usable_height():
                break
            down += max(4, self.px(2))
        slot.set_margin_top(down)
        slot.set_margin_start(int(left))
        slot.set_margin_end(int(right))
        if (left or right) and hasattr(slot.view, "set_room"):  # a table narrows beside it, as in print
            slot.view.set_room(max(50, self._content_width(n) - int(left) - int(right)))
        return None

    def _carry_on(self, pi: int, slot: BlockSlot, offset: int, gap_h: int) -> tuple[Sheet, int]:
        """The rest of a long paragraph on following sheets; returns the last of them and its used height."""
        while True:
            sheet = self._new_paper(pi)
            self.column.append(sheet.frame)
            part, again = slot.view.continuation(self._free(sheet.n), offset, self._usable_height())
            sheet.body.append(part)
            if again is None or again <= offset or len(self.sheets) > 300:
                return sheet, self._height(part) + gap_h
            offset = again

    def _gap_height(self) -> int:
        """The space the printed page leaves under a block (3 mm), so sheets break where the printer breaks."""
        return max(4, self.metrics.px(3.0) - 3)

    def _size_for(self, slot: BlockSlot, n: int) -> None:
        """On a sheet with its own margins a paragraph wraps to a different width."""
        own = margins_for(self.session.doc.layout.pages, n)
        width = self._content_width(n) if own else None
        if hasattr(slot.view, "set_room"):
            slot.view.set_room(width or self.metrics.content_w)
        if self.widths.get(slot.block.id) != width:
            if width is None:
                self.widths.pop(slot.block.id, None)
            else:
                self.widths[slot.block.id] = width
            refresh = getattr(slot.view, "refresh_format", None)
            if refresh is not None:
                refresh()

    def _content_width(self, n: int = 0) -> int:
        _t, right, _b, left = effective_margins(self.session.doc.layout, self.lh, n)
        return max(50, self.metrics.page_w - self.metrics.px(right) - self.metrics.px(left))

    def _usable_height(self, n: int = 0) -> int:
        top, _r, bottom, _l = effective_margins(self.session.doc.layout, self.lh, n)
        return self.metrics.page_h - self.metrics.px(top) - self.metrics.px(bottom)

    def _height(self, widget: Gtk.Widget, n: int = 0) -> int:
        return widget.measure(Gtk.Orientation.VERTICAL, self._content_width(n))[1]

    def plan_breaks(self) -> set[str]:
        """Which blocks should start a new sheet, from the heights they have now."""
        gap_h = self._gap_height()
        out: set[str] = set()
        layout = self.session.doc.layout
        for ident, (slot, height) in self.floating.items():
            width, now = self._held_size(slot, self.held[ident][1])
            if ident in self.carried:
                continue  # split: any change to its rows rebuilds by itself
            if abs(now - height) > 2 or width > self._held_width(self.held[ident][1]) + 2:
                return self.breaks | {"~held"}  # a held table grew or shrank: lay the text out again
        if flows(layout, self._obstacles()) or self.held or any(margins_for(layout.pages, int(k)) for k in layout.pages if k != "all"):
            return self.breaks  # heights depend on where a block sits beside a picture: rebuild decides
        for page in self.session.doc.pages:
            for full, blocks in page_sheets(page):
                if full:
                    continue
                used, on_sheet = 0, 0
                for block in blocks:
                    slot = self.slots.get(block.id)
                    if slot is None:
                        return self.breaks  # mid-change: the rebuild that follows decides
                    need = self._height(slot) + gap_h
                    splits = hasattr(slot.view, "break_rows")
                    cuts = slot.view.break_rows(self._usable_height() - used, self._usable_height()) if splits else []
                    if on_sheet and used + need > self._usable_height() and not cuts:
                        out.add(block.id)
                        used, on_sheet = 0, 0
                        cuts = slot.view.break_rows(self._usable_height(), self._usable_height()) if splits else []
                    if cuts:
                        out.update(f"{block.id}:{row}" for row in cuts)
                        rows = [*range(cuts[-1], len(block.rows)), None]
                        used = slot.view._head_height() + sum(slot.view._row_height(r) for r in rows) + gap_h
                        on_sheet = 1
                        continue
                    used += need
                    on_sheet += 1
        return out

    def repaginate_soon(self) -> None:
        """After typing: if something now belongs on another sheet, lay the sheets out again."""
        if self._paginate_timer:
            GLib.source_remove(self._paginate_timer)
        self._paginate_timer = GLib.timeout_add(450, self._repaginate)

    def _repaginate(self) -> bool:
        self._paginate_timer = 0
        if self.plan_breaks() != self.breaks:
            self.reflow()
        return False

    def _text_widgets(self, root: Gtk.Widget) -> list[Gtk.Widget]:
        out, child = [], root.get_first_child()
        while child:
            if isinstance(child, (Gtk.Entry, Gtk.TextView)):
                out.append(child)
            else:
                out += self._text_widgets(child)
            child = child.get_next_sibling()
        return out

    def _boxes(self, slot) -> list[Gtk.Widget]:
        """A block's text boxes, including those on the sheets it carries on to."""
        parts = getattr(slot.view, "parts", [])
        return [w for root in (slot, *parts) for w in self._text_widgets(root)]

    def _cursor(self) -> tuple[str, int, int] | None:
        """(block, which text box in it, caret) of the box being typed in."""
        focus = self.get_root().get_focus() if self.get_root() else None
        for bid, slot in self.slots.items():
            for k, w in enumerate(self._boxes(slot)):
                if focus is not None and (focus is w or focus.is_ancestor(w)):
                    caret = w.get_position() if isinstance(w, Gtk.Entry) else w.get_buffer().props.cursor_position
                    return bid, k, caret
        return None

    def _back_to_cursor(self) -> bool:
        where, self._hidden_at = self._hidden_at, None
        if where and self.get_mapped():
            self._restore_cursor(where)
        return False

    def _restore_cursor(self, where: tuple[str, int, int]) -> None:
        bid, k, caret = where
        slot = self.slots.get(bid)
        boxes = self._boxes(slot) if slot is not None else []
        if k >= len(boxes):
            return
        w = boxes[k]
        drawn = w.get_ancestor(Gtk.Stack)
        if drawn is not None and hasattr(drawn, "edit") and drawn.get_visible_child_name() == "flow":
            drawn.edit(caret)  # a paragraph drawn wrapped: its text box is hidden until it is edited again
        w.grab_focus()
        if isinstance(w, Gtk.Entry):
            w.set_position(caret)
        else:
            w.get_buffer().place_cursor(w.get_buffer().get_iter_at_offset(caret))
        self._scroll_to(slot)

    def _gap(self, pi: int, index: int, height: int) -> Gtk.Widget:
        """A thin strip between blocks. Hover shows a "+" that opens the insert panel for that spot."""
        gap = Gtk.Overlay()
        gap.add_css_class("pg-gap")
        spacer = Gtk.Box()
        spacer.set_size_request(-1, height)
        gap.set_child(spacer)
        btn = Gtk.MenuButton(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, tooltip_text=_("Insert here"))
        btn.set_child(icon("add"))
        btn.add_css_class("pg-plus")
        btn.update_property([Gtk.AccessibleProperty.LABEL], [_("Insert here")])
        pop = Gtk.Popover()
        pop.connect("show", lambda p: p.set_child(build_insert_panel(self, pi, index, p.popdown)))
        btn.set_popover(pop)
        gap.add_overlay(btn)
        gap.set_clip_overlay(btn, False)
        return gap

    def _wire_slot(self, slot: BlockSlot, pi: int) -> None:
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self.select(slot.block))
        slot.add_controller(focus)
        click = Gtk.GestureClick(button=1)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda g, *_: (self.select(slot.block), g.set_state(Gtk.EventSequenceState.NONE)))
        slot.add_controller(click)
        right = Gtk.GestureClick(button=3)
        right.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def on_right(g, n, x, y) -> None:
            under = slot.pick(x, y, Gtk.PickFlags.DEFAULT)
            field = None
            while under is not None and under is not slot:
                if getattr(under, "own_menu", False):
                    return  # a table cell or an imported box has its own menu: don't stack ours on it
                if field is None and isinstance(under, (Gtk.TextView, Gtk.Entry)):
                    field = under
                under = under.get_parent()
            g.set_state(Gtk.EventSequenceState.CLAIMED)
            self.select(slot.block)
            if field is not None:
                menu.cursor_to(field, slot, x, y)
            self.block_menu(slot, x, y, field)

        right.connect("pressed", on_right)
        slot.add_controller(right)
        if (slot.block.id not in self.held and not getattr(slot.block, "full_page", False)
                and self.session.doc.layout.copies_per_page == 1):  # with copies, blocks stay in the text
            self._add_move_grip(slot)

    def _add_move_grip(self, slot: BlockSlot) -> None:
        """Drag a block out of the text to wherever you want it; there it can be moved and resized."""
        grip = Gtk.Box(halign=Gtk.Align.START, valign=Gtk.Align.START)
        grip.append(icon("open_with"))
        grip.add_css_class("pg-move")
        grip.set_cursor_from_name("move")
        grip.set_tooltip_text(_("Drag to move anywhere on the page"))
        slot.over.add_overlay(grip)
        slot.over.set_clip_overlay(grip, False)
        drag = Gtk.GestureDrag()
        state: dict = {}

        def begin(gesture, x, y) -> None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            state.clear()
            for sheet in self.sheets:
                ok, at = slot.compute_bounds(sheet.overlay)
                found, press = grip.compute_point(sheet.overlay, Graphene.Point().init(x, y))
                if ok and found and slot.is_ancestor(sheet.overlay):
                    state.update(grab=(press.x - at.get_x(), press.y - at.get_y()),
                                 size=(at.get_width(), at.get_height()))

        def update(gesture, dx: float, dy: float) -> None:
            if not state or "drag" not in state and max(abs(dx), abs(dy)) < 4:
                return
            if "drag" not in state:
                state["drag"] = SheetDrag(self, state["grab"], state["size"])
            state["drag"].move(gesture, grip)

        def end(*_a) -> None:
            moving = state.pop("drag", None)
            if moving is not None:
                moving.finish()
                if moving.sheet is not None:
                    px = self._px_per_mm()
                    self.place_freely(slot.block, (moving.sheet.n, moving.x / px, moving.y / px))
            state.clear()

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        grip.add_controller(drag)

    # ------------------------------------------------------------ selection
    @property
    def selected_block(self) -> Block | None:
        slot = self.slots.get(self.selected_id) if self.selected_id else None
        return slot.block if slot else None

    def select(self, block: Block | None) -> None:
        new = block.id if block else None
        if new == self.selected_id:
            return
        if self.selected_id and self.selected_id in self.slots:
            self.slots[self.selected_id].remove_css_class("selected")
        self.selected_id = new
        if new and new in self.slots:
            self.slots[new].add_css_class("selected")
        self.on_select(block)

    def tools_for(self, block: Block | None) -> list[Gtk.Widget]:
        spec = page_views.get(block.type) if block else None
        return spec.tools(block, self) if spec and spec.tools else []

    # ------------------------------------------------------------ inserting
    def insert_at(self, page: int, index: int, block: Block) -> Block:
        pages = self.session.doc.pages
        if not getattr(block, "full_page", False) and any(getattr(b, "full_page", False) for b in pages[page].blocks):
            # nothing can share a sheet with an exact copy: put it on the page after (adding one if needed)
            free = next((i for i in range(page + 1, len(pages))
                         if not any(getattr(b, "full_page", False) for b in pages[i].blocks)), None)
            if free is None:
                self.session.add_page()
                free = len(self.session.doc.pages) - 1
            page, index = free, len(self.session.doc.pages[free].blocks)
        self._pending_focus = (block.id, False)
        self.session.add_block(block, page=page, index=index)
        return block

    def insert_all(self, page: int, index: int, blocks: list[Block]) -> None:
        """Several blocks at once (a saved group), in order."""
        for block in blocks:
            if block.type == "shape":  # goes on the sheet, not into the text
                self.paste_object("shape", {**block.frame, "held": block.held})
                continue
            placed_block = self.insert_at(page, index, block)
            page, index = self.session.locate(placed_block)
            index += 1

    def page_break(self) -> None:
        """Insert > Page break, Ctrl+Enter: the rest starts on a new page, cut at the cursor in a paragraph."""
        sel = self.selected_block
        if sel is None or getattr(sel, "full_page", False):
            self.session.add_page(None if sel is None else self.session.locate(sel)[0])
            return
        where = self._cursor()
        at = where[2] if where and where[0] == sel.id and where[1] == 0 else None
        like = sel.to_dict() if sel.type == "text" else {"type": "text"}  # the new paragraph keeps the format
        filler = block_from_dict({**like, "id": new_id(), "text": "", "runs": []})
        first = self.session.page_break(sel, at, filler=filler)
        if first is not None:  # (the view was rebuilt while the page was split)
            self._pending_focus = (first.id, False)
            GLib.idle_add(self._do_focus)

    def insert_after_selection(self, block: Block) -> Block:
        """Ribbon "Insert": below the selected block, or at the end of the last page."""
        sel = self.selected_block
        if sel is not None and getattr(sel, "full_page", False):
            page = next(i for i, p in enumerate(self.session.doc.pages) if any(b.id == sel.id for b in p.blocks))
            return self.insert_at(page, len(self.session.doc.pages[page].blocks), block)
        if sel is not None:
            self._pending_focus = (block.id, False)
            self.session.insert_after(sel, block)
            return block
        last = len(self.session.doc.pages) - 1
        return self.insert_at(last, len(self.session.doc.pages[last].blocks), block)

    def block_menu(self, slot: BlockSlot, x: float, y: float, field: Gtk.Widget | None = None) -> Gtk.Popover:
        """The right-click panel of a block: editing commands, then insert here, then the block itself."""
        block = slot.block
        pi, index = self.session.locate(block)
        below = index + (1 if y > slot.get_height() / 2 else 0)
        entries: list = []
        if field is not None and self.spelling is not None:
            from ..spellui import spelling_entries

            entries += spelling_entries(slot, self.spelling, x, y, lambda: self.after_rebuild())
        if field is not None:
            entries += [e for e in menu.edit_entries(field, lambda: self.paste_clipboard(field)) if e]
        else:
            entries += [(_("Cut"), lambda: (self.copy_block(block), self.session.remove_block(block)), {"accel": menu.CUT}),
                        (_("Copy"), lambda: self.copy_block(block), {"accel": menu.COPY}),
                        (_("Paste"), self.paste_clipboard, {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()})]
        pop = menu.popover(slot, x, y)
        pop.actions, pop.labels = {}, []
        top = menu.rows(entries, pop.popdown, pop.actions, pop.labels)
        pop.set_child(build_insert_panel(self, pi, below, pop.popdown, for_block=block, top=top))
        pop.popup()
        return pop

    def insert_entries(self, page: int, index: int) -> list:
        """What can be put at (page, index), for a menu."""
        out: list = [(label, lambda f=factory: self.insert_at(page, index, f())) for label, _ic, factory in QUICK_BLOCKS]
        out.append((_("Table"), lambda close: TableGridPicker(
            lambda c, r: (close(), self.insert_at(page, index, make_table(r, c)))), {"panel": True}))
        if not hasattr(self.session, "saved_id"):  # a saved block can't carry pictures
            out.append((_("Picture…"), lambda: choose_picture(
                self, lambda data, mime: self.add_picture(data, mime, photo=True), self.toast)))
        saved = self.app.library.list_blocks()
        if saved:
            out += [None, (_("From Blocks"), [(sb.name, "bookmark", lambda sb=sb: self.insert_all(page, index, sb.instantiate_all(False)))
                                           for sb in saved[:12]])]
        return out

    def copy_block(self, block: Block) -> None:
        clipboard.copy("block", self.selected_part(block).to_dict(), self.selected_part(block).search_text())

    def paste_clipboard(self, field: Gtk.Widget | None = None) -> None:
        """Paste whatever was copied, here: a picture, shape or block of ours, a picture from another app,
        cells from a spreadsheet, or text (into the box being typed in, else as a new block)."""
        from .paste import paste_anything

        paste_anything(self, field)

    def selected_part(self, block: Block) -> Block:
        """The selected words or cells of a block as a block of their own, formatting kept; else the block."""
        slot = self.slots.get(block.id)
        if block.type == "text" and slot is not None:
            bounds = slot.view.primary.get_buffer().get_selection_bounds()
            if bounds:
                return block.part(bounds[0].get_offset(), bounds[1].get_offset())
        table = self.tables.get(block.id)
        if table is not None and table.selection_rect():
            return block.part(*table.selection_rect())
        return block

    def save_block_as(self, block: Block) -> None:
        block = self.selected_part(block)
        root = self.get_root()
        if hasattr(root, "save_block_as"):
            root.save_block_as(block)

    # ------------------------------------------------------------ zoom
    def set_zoom(self, zoom: float, fit: bool = False) -> None:
        zoom = clamp_zoom(zoom)
        self.fit = fit
        if abs(zoom - self.zoom) > 0.005:
            self.zoom = zoom
            self.reflow()  # keeps the cursor where it was
        self.on_select(self.selected_block)  # lets the ribbon refresh its zoom label

    def zoom_by(self, direction: int) -> None:
        self.set_zoom(step_zoom(self.zoom, direction))

    def zoom_to_fit(self) -> None:
        self.fit = True
        self._last_width = 0  # force a recompute
        self._refit()

    def _refit(self) -> None:
        width = self.get_width()
        if self.fit and width and width != self._last_width:
            self._last_width = width
            z = min(FIT_MAX, fit_zoom(width, self.metrics.width_mm))
            if abs(z - self.zoom) > 0.01:
                self.zoom = z
                GLib.idle_add(lambda: (self.reflow(), self.on_select(self.selected_block), False)[2])

    def _on_wheel(self, ctrl, dx: float, dy: float) -> bool:
        if ctrl.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:  # Ctrl+wheel zooms, like Word
            self.zoom_by(-1 if dy > 0 else 1)
            return True
        return False
