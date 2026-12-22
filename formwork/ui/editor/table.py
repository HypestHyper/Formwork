"""Spreadsheet-style table editor.

Each cell is an Entry. Focused: shows what you typed (formulas in your locale, e.g. =SUMA(A1;A2)).
Unfocused: shows the computed value. The model always stores the canonical form.
"""

from __future__ import annotations

from typing import Callable

import re
from datetime import date, datetime

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import GLib, Gdk, Graphene, Gtk, Pango  # noqa: E402

from ...core.blocks import Column, TableBlock, span_grid
from ...core.formulas import FormulaError, canonicalize, index_to_col, inputs, localize, rename_column_refs
from ...core.localization import format_number, parse_number
from ...core.modes import FILLED, ResolveContext
from .. import menu
from . import formula
from ..discard import discard_later, widgets_of
from ..icons import icon
from .widgets import WrapEntry, EditorContext, dropdown, entry, icon_button, segmented, spin
from ..selectable import selectable
from ...i18n import _

KINDS = [("text", _("Text"), ""), ("number", _("Number"), ""), ("date", _("Date"), "")]
TOTAL_PRESETS = [("", _("None")), ("SUM", _("Sum")), ("AVERAGE", _("Average")), ("MIN", _("Minimum")), ("MAX", _("Maximum")), ("COUNT", _("Count"))]
DECIMALS = [("", _("Auto")), ("0", "0"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4")]
FIRST_DATA_COL = 1  # grid column 0 holds row numbers


class CellEntry(WrapEntry):
    def __init__(self, row: int | None, col: int) -> None:
        super().__init__(hexpand=True, width_chars=8)
        self.set_property("enable-undo", False)
        self.row, self.col = row, col  # row None = totals row
        self.add_css_class("cell")
        self.address = ""  # shown in a corner while a formula is being written, so its cells can be named

    def do_snapshot(self, snapshot) -> None:
        super().do_snapshot(snapshot)
        if not self.address:
            return
        layout = self.create_pango_layout(self.address)
        small = Pango.AttrList()
        small.insert(Pango.attr_scale_new(0.7))
        layout.set_attributes(small)
        w, h = layout.get_pixel_size()
        x = 4 if self.get_alignment() > 0.5 else max(0, self.get_width() - w - 4)  # away from the text
        back = Gdk.RGBA()
        back.parse("rgba(255,255,255,0.85)")
        snapshot.append_color(back, Graphene.Rect().init(x - 2, 1, w + 4, h))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(x, 1))
        snapshot.append_layout(layout, REF_COLOR)
        snapshot.restore()


REF_COLOR = Gdk.RGBA()
REF_COLOR.parse("#2f6fde")  # cells a formula uses, as spreadsheets mark them (style.py: pg-ref)


class TableEditor(Gtk.Box):
    extra_menu: list = []  # (label, icon, action) the host adds to the right-click menu

    def __init__(self, block: TableBlock, ctx: EditorContext, page: bool = False) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.block, self.ctx = block, ctx
        # this table's own copies: the page view sets the class values before building each table, and a
        # later table (a wider one in a shape, say) must not resize this one's cells
        self.room, self.px_per_mm = type(self).room, type(self).px_per_mm
        self.loc = ctx.locale
        self.cells: dict[tuple[int | None, int], CellEntry] = {}
        self.headers: list[Gtk.Entry] = []
        self._editing: CellEntry | None = None
        self._current: CellEntry | None = None
        self._syncing = False
        self.parts: list[Gtk.Widget] = []  # the rest of a long table, on following sheets
        self.on_unsplit = lambda: None
        self._rctx = ResolveContext(FILLED, ctx.locale, ctx.engine)

        self.page = page
        self._show_totals = bool(block.totals)
        self._anchor: tuple[int, int] | None = None   # where a cell selection starts (row -1 = header)
        self._sel: tuple[int, int, int, int] | None = None  # (row1, col1, row2, col2), inclusive
        self._shift_selecting = False
        self._anchors: dict = {}
        self._covered: set = set()
        self.merge_button: Gtk.Widget | None = None
        self.split_button: Gtk.Widget | None = None
        self.bar: Gtk.Entry | None = None  # the form layout's formula bar; the page has the popup instead
        self._helper: formula.Helper | None = None
        self._span: tuple[int, int] | None = None  # where the address last clicked in sits in the formula
        self._picked: tuple[int, int] | None = None  # and its first cell, for Shift+click
        self._before: str | None = None  # the edited cell as it was, for Esc
        if page:
            self._build_page_layout()
        else:
            self._build_form_layout()

    def _build_form_layout(self) -> None:
        block, ctx = self.block, self.ctx
        top = Gtk.Box(spacing=12)
        top.append(entry(block.title, lambda v: (setattr(block, "title", v), ctx.changed(block, "title")), _("Table title (optional)")))
        rows_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        lbl = selectable(Gtk.Label(label=_("Blank rows")))
        lbl.add_css_class("small")
        lbl.add_css_class("dim")
        rows_box.append(lbl)
        rows_box.append(spin(block.blank_rows, 0, 40, 1, lambda v: (setattr(block, "blank_rows", int(v)), ctx.changed(block, "blank_rows"))))
        rows_box.set_tooltip_text(_("How many empty rows to print in Blank mode"))
        top.append(rows_box)
        self.append(top)

        bar = Gtk.Box(spacing=8)
        self.address = selectable(Gtk.Label(label="fx", width_chars=7, xalign=0.5))
        self.address.add_css_class("formula-address")
        bar.append(self.address)
        self.bar = entry("", self._on_bar_changed, _("Select a cell to edit its value or formula, e.g. =[Index nou]-[Index vechi]"), "formula-bar")
        self.bar.set_sensitive(False)
        bar.append(self.bar)
        self.append(bar)

        self.grid = Gtk.Grid(column_spacing=3, row_spacing=3)
        self.grid.add_css_class("sheet")
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        scroll.set_child(self.grid)
        self.append(scroll)

        actions = Gtk.Box(spacing=8)
        for text, ic, fn in ((_("Add row"), "add", self.add_row), (_("Add column"), "add", self.add_column)):
            b = Gtk.Button()
            inner = Gtk.Box(spacing=8)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=text))
            b.set_child(inner)
            b.add_css_class("tonal")
            b.add_css_class("small")
            b.connect("clicked", lambda *_, fn=fn: fn())
            actions.append(b)
        self.append(actions)
        self.rebuild()

    # ------------------------------------------------------------ text conversion
    def _localized(self, formula: str) -> str:
        """A formula as shown in the user's locale; half-typed formulas that don't parse are shown as typed."""
        try:
            return localize(formula, self.loc)
        except FormulaError:
            return formula

    def _edit_text(self, r: int | None, c: int) -> str:
        """Raw model value -> what the user edits (localized)."""
        raw = self._raw(r, c) or ""
        col = self.block.columns[c]
        if raw.startswith("="):
            return self._localized(raw)
        if col.kind == "number":
            n = parse_number(raw)
            return format_number(n, self.loc) if n is not None else raw
        if col.kind == "date":
            try:
                return date.fromisoformat(raw).strftime(self.loc.date_format)
            except ValueError:
                return raw
        return raw

    def _canonical(self, c: int, text: str) -> str | None:
        """What the user typed -> value to store."""
        if text.strip() == "":
            return None
        if text.startswith("="):
            try:
                return canonicalize(text, self.loc)
            except FormulaError:
                return text  # incomplete: keep as typed, shows #ERR! until fixed
        kind = self.block.columns[c].kind
        if kind == "number":
            n = parse_number(text, self.loc)
            return format(n, "f") if n is not None else text
        if kind == "date":
            for parse in (lambda t: datetime.strptime(t, self.loc.date_format).date(), date.fromisoformat):
                try:
                    return parse(text.strip()).isoformat()
                except ValueError:
                    pass
        return text

    def _raw(self, r: int | None, c: int) -> str | None:
        if r is None:
            return self.block.totals.get(str(c))
        row = self.block.rows[r]
        return row[c] if c < len(row) else None

    def _set_raw(self, r: int | None, c: int, value: str | None) -> None:
        if r is None:
            self.block.set_total(c, value)
        else:
            row = self.block.rows[r]
            row += [None] * (len(self.block.columns) - len(row))
            row[c] = value

    # ------------------------------------------------------------ selecting and merging cells
    def _extent(self, r: int, c: int) -> tuple[int, int, int, int]:
        """(row1, col1, row2, col2) of the cell at (r, c), counting a merged cell as its whole area."""
        s = self._anchors.get((r, c))
        return (r, c, r + (s["rows"] - 1 if s else 0), c + (s["cols"] - 1 if s else 0))

    def _on_cell_focus(self, r: int, c: int) -> None:
        """A cell got focus: it becomes the start of a possible selection, unless Shift is extending one."""
        if not self._shift_selecting:
            self._anchor = (r, c)
            self._sel = None
            self._paint_selection()
        self._update_merge_state()

    def _add_shift_click(self, widget: Gtk.Widget, r: int, c: int) -> None:
        """Shift+click selects the rectangle from the cell you were in to this one."""
        click = Gtk.GestureClick(button=1)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def pressed(g, n, x, y) -> None:
            if not (g.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK) or self._anchor is None or self._pointing():
                return
            if (self._anchor[0] == -1) != (r == -1):
                return  # the header and the body are separate regions
            self.select_range(self._anchor, (r, c))
            self._shift_selecting = True
            GLib.idle_add(lambda: (setattr(self, "_shift_selecting", False), False)[1])
            g.set_state(Gtk.EventSequenceState.CLAIMED)  # don't also extend the text selection inside the entry

        click.connect("pressed", pressed)
        widget.add_controller(click)

    def select_range(self, a: tuple[int, int], b: tuple[int, int]) -> None:
        ea, eb = self._extent(*a), self._extent(*b)
        self._sel = (min(ea[0], eb[0]), min(ea[1], eb[1]), max(ea[2], eb[2]), max(ea[3], eb[3]))
        self._paint_selection()
        self._update_merge_state()

    def clear_selection(self) -> None:
        self._sel = None
        self._paint_selection()
        self._update_merge_state()

    def _paint_selection(self) -> None:
        if not self.page:
            return
        sel = self._sel
        widgets: list[tuple[Gtk.Widget, tuple[int, int, int, int]]] = [
            (self.cells[(r, c)], self._extent(r, c)) for (r, c) in self.cells if r is not None]
        widgets += [(h, self._extent(-1, i)) for i, h in enumerate(self.headers) if (-1, i) not in self._covered]
        for w, (r1, c1, r2, c2) in widgets:
            hit = bool(sel) and r1 <= sel[2] and sel[0] <= r2 and c1 <= sel[3] and sel[1] <= c2
            (w.add_css_class if hit else w.remove_css_class)("pg-sel")

    def selection_rect(self) -> tuple[int, int, int, int] | None:
        return self._sel

    def can_merge(self) -> bool:
        s = self._sel
        return bool(s) and (s[0], s[1]) != (s[2], s[3]) and (s[0] == -1) == (s[2] == -1)

    def can_split(self) -> bool:
        return self._anchor is not None and self.block.covering(*self._anchor) is not None

    def _update_merge_state(self) -> None:
        if self.merge_button is not None:
            self.merge_button.set_sensitive(self.can_merge())
        if self.split_button is not None:
            self.split_button.set_sensitive(self.can_split())

    def merge_selection(self) -> bool:
        if not self.can_merge():
            return False
        r1, c1, r2, c2 = self._sel  # type: ignore[misc]
        if not self.block.merge(r1, c1, r2, c2):
            return False
        self.ctx.changed(self.block, "merge")
        self._sel = None
        self.rebuild()
        self._focus_cell(r1, c1)
        return True

    def split_cell(self) -> bool:
        if self._anchor is None:
            return False
        s = self.block.covering(*self._anchor)
        if s is None:
            return False
        r, c = s["r"], s["c"]
        self.block.unmerge(r, c)
        self.ctx.changed(self.block, "split")
        self._sel = None
        self.rebuild()
        self._focus_cell(r, c)
        return True

    def _focus_cell(self, r: int, c: int) -> None:
        w = self.headers[c] if r == -1 else self._visible(r, c)
        if w is not None:
            w.grab_focus()

    def _visible(self, r: int | None, c: int) -> "CellEntry | None":
        """The cell widget that shows (r, c): its own, or the merged cell covering it."""
        if r is None or r < 0:
            return self.cells.get((r, c))
        s = self.block.covering(r, c)
        key = (s["r"], s["c"]) if s else (r, c)
        return self.cells.get(key)

    # ------------------------------------------------------------ page mode (as it prints)
    def _build_page_layout(self) -> None:
        """Table as it prints: bordered cells, no row numbers or buttons. Structure edits live in the
        right-click menu; formulas get a popup (editor/formula.py)."""
        block, ctx = self.block, self.ctx
        self.add_css_class("pg-table")
        self.set_spacing(0)  # nothing between title, grid and the next block that print doesn't have
        self.title_entry = entry(block.title, lambda v: (setattr(block, "title", v), ctx.changed(block, "title")),
                                 _("Table title"), "pg-entry", "pg-table-title")
        # an empty title prints nothing, so it only shows once asked for from the menu
        self.title_entry.set_visible(bool(block.title))
        hide = Gtk.EventControllerFocus()
        hide.connect("leave", lambda *_: self.title_entry.set_visible(bool(block.title)))
        self.title_entry.add_controller(hide)
        self.append(self.title_entry)
        self.grid = Gtk.Grid(halign=Gtk.Align.START)  # every column is given its width in pixels
        self.grid.add_css_class("pg-grid")
        self.append(self.grid)
        self._add_resizing()
        self.rebuild()

    def _rebuild_page(self) -> None:
        ncols, g = len(self.block.columns), self.grid
        anchors, covered = span_grid(self.block.valid_spans(len(self.block.rows)))
        self._anchors, self._covered = anchors, covered
        for c, col in enumerate(self.block.columns):
            h = entry(col.name, None, _("Column"), "pg-entry", "pg-cell", "pg-th")
            h.set_property("width-chars", 4)
            if col.kind == "number":
                h.set_alignment(1.0)
            h.connect("activate", lambda w, c=c, col=col: self._rename_column(col, c, w.get_text()))
            h.commits = True
            leave = Gtk.EventControllerFocus()
            leave.connect("leave", lambda *_, c=c, h=h, col=col: self._rename_column(col, c, h.get_text()))
            leave.connect("enter", lambda *_, c=c: self._on_cell_focus(-1, c))
            h.add_controller(leave)
            self._add_context_menu(h, None, c, header=True)
            self._add_shift_click(h, -1, c)
            self._add_pointing(h, -1, c)
            self.headers.append(h)
            if (-1, c) in covered:
                continue  # hidden under a merged header cell
            span = anchors.get((-1, c))
            if span:
                h.set_alignment(0.5)
            self._place(g, h, -1, c, 0, span["cols"] if span else 1, 1)
        for r in range(len(self.block.rows)):
            for c in range(ncols):
                if (r, c) in covered:
                    continue
                span = anchors.get((r, c))
                cell = self._make_cell(r, c)
                self._place(g, cell, r, c, 1 + r, span["cols"] if span else 1, span["rows"] if span else 1)
        if self._show_totals or self.block.totals:
            for c in range(ncols):
                self._place(g, self._make_cell(None, c), None, c, 1 + len(self.block.rows), 1, 1)
        self._display_all()
        self._paint_selection()

    # ------------------------------------------------------------ sizes
    room = 600       # px the table has across; the page view sets it (and px_per_mm, with the zoom)
    px_per_mm = 3.78

    def _width(self, c: int, cols: int) -> int:
        edges = self.block.column_edges()
        at = lambda i: round(edges[min(i, len(edges) - 1)] / 100 * self.room)  # noqa: E731
        # the first column also draws the table's left rule: keep it inside the room, or the paper grows 1px
        return max(8, at(c + cols) - at(c) - (1 if c == 0 else 0))

    def _size(self, cell: Gtk.Widget) -> None:
        r, c, rows, cols = cell.at
        tall = self.block.row_height(r) if r is not None and rows == 1 else 0
        cell.set_size_request(self._width(c, cols), round(tall * self.px_per_mm) or -1)
        edges = self.block.column_edges()  # what print gives the text: the column less 1.8 mm a side and its rule
        cell.room = max(4.0, (edges[min(c + cols, len(edges) - 1)] - edges[c]) / 100 * self.room - 3.75 * self.px_per_mm)

    def set_room(self, room: int) -> None:
        if room != self.room:
            self.room = room
            for grid in [self.grid, *(part.get_first_child() for part in self.parts)]:
                child = grid.get_first_child()
                while child:
                    if hasattr(child, "at"):
                        self._size(child)
                    child = child.get_next_sibling()

    def _place(self, grid: Gtk.Grid, cell: Gtk.Widget, r: int | None, c: int, line: int, cols: int, rows: int) -> None:
        cell.at = (r, c, rows, cols)  # r: -1 the header, None the totals
        if line == 0:
            cell.add_css_class("pg-top")
        if c == 0:
            cell.add_css_class("pg-left")
        cell.set_hexpand(False)
        cell.set_width_chars(1)
        cell.set_max_width_chars(1)  # the sizes below decide, never the text
        cell.air = max(0, round(2.61 * self.px_per_mm) - 3)  # a printed row: the text, 1.2 mm above and below
        self._size(cell)
        grid.attach(cell, c, line, cols, rows)

    def _cells_placed(self) -> list[Gtk.Widget]:
        out, child = [], self.grid.get_first_child()
        while child:
            if hasattr(child, "at"):
                out.append(child)
            child = child.get_next_sibling()
        return out

    def _edge_at(self, x: float, y: float) -> tuple | None:
        """("col", column whose right edge, cell) or ("row", row whose lower edge, cell) under the pointer."""
        for cell in self._cells_placed():
            ok, b = cell.compute_bounds(self.grid)
            if not ok:
                continue
            r, c, rows, cols = cell.at
            # the table's own right edge can lie under the margin line's handle: take hold of it from further in
            inside = 12 if c + cols == len(self.block.columns) else 5
            if -inside <= x - (b.get_x() + b.get_width()) <= 5 and b.get_y() <= y <= b.get_y() + b.get_height():
                return "col", c + cols - 1, cell
            if r is not None and abs(y - (b.get_y() + b.get_height())) <= 4 and b.get_x() <= x <= b.get_x() + b.get_width():
                return "row", r + rows - 1, cell
        return None

    def resize_column(self, c: int, delta: float, start: list[float] | None = None) -> None:
        """Move the right edge of column `c` by `delta` hundredths of the room; its neighbour gives or takes,
        and the last column's edge makes the whole table wider or narrower."""
        edges = self.block.column_edges()
        shares = list(start) if start else [b - a for a, b in zip(edges, edges[1:])]
        least = 6
        if c + 1 < len(shares):
            delta = max(least - shares[c], min(delta, shares[c + 1] - least))
            shares[c + 1] -= delta
        else:
            delta = max(least - shares[c], min(delta, 100 - sum(shares)))
        shares[c] += delta
        self.block.set_widths(shares)
        for cell in self._cells_placed():
            self._size(cell)

    def resize_row(self, r: int, mm: float) -> None:
        self.block.set_row_height(r, mm)
        for cell in self._cells_placed():
            if cell.at[0] == r:
                self._size(cell)

    def _add_resizing(self) -> None:
        """Drag a line between cells to size that column or row."""
        drag = Gtk.GestureDrag(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        held: dict = {}

        def begin(gesture, x, y) -> None:
            found = self._edge_at(x, y)
            held.clear()
            if found is None or self.parts:
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            kind, index, cell = found
            edges = self.block.column_edges()
            held.update(kind=kind, index=index, shares=[b - a for a, b in zip(edges, edges[1:])],
                        height=cell.get_height(), moved=False)

        def update(_g, dx: float, dy: float) -> None:
            if not held or not (held["moved"] or abs(dx) > 2 or abs(dy) > 2):
                return
            held["moved"] = True
            if held["kind"] == "col":
                self.resize_column(held["index"], dx / max(1, self.room) * 100, held["shares"])
            else:
                self.resize_row(held["index"], (held["height"] + dy) / self.px_per_mm)

        def end(*_a) -> None:
            if held.get("moved"):
                self.ctx.changed(self.block, "size")
                self.on_unsplit()  # lay the sheets out again

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        self.grid.add_controller(drag)
        motion = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        shaped: list = []

        def moved(_c, x: float, y: float) -> None:
            found = self._edge_at(x, y)
            for widget in shaped:
                widget.set_cursor_from_name("text")
            shaped.clear()
            if found:
                for widget in (found[2], found[2].get_delegate()):
                    if widget is not None:
                        widget.set_cursor_from_name("col-resize" if found[0] == "col" else "row-resize")
                        shaped.append(widget)

        motion.connect("motion", moved)
        self.grid.add_controller(motion)

    def _add_context_menu(self, widget: Gtk.Widget, row: int | None, col: int, header: bool = False) -> None:
        widget.own_menu = True  # the page leaves right-clicks here to us
        # capture and claim: the text field inside the cell would otherwise show its own Cut/Copy menu instead
        click = Gtk.GestureClick(button=3, propagation_phase=Gtk.PropagationPhase.CAPTURE)

        def pressed(g, n, x, y) -> None:
            r = -1 if header else row
            if r is not None and not (self._sel and self._sel[0] <= r <= self._sel[2] and self._sel[1] <= col <= self._sel[3]):
                self._anchor = (r, col)  # right-clicking away from the selection starts over at this cell
                self._sel = None
                self._paint_selection()
                self._update_merge_state()
            g.set_state(Gtk.EventSequenceState.CLAIMED)
            self._cell_menu(widget, row, col, header, x, y)

        click.connect("pressed", pressed)
        widget.add_controller(click)

    def copy_selection(self) -> None:
        """The selected cells as tab-separated text, as spreadsheets exchange them."""
        rect = self.selection_rect()
        if rect:
            r1, c1, r2, c2 = rect
            text = "\n".join("\t".join((self.headers[c] if r < 0 else self.cells[(r, c)]).get_text()
                                       if r < 0 or (r, c) in self.cells else "" for c in range(c1, c2 + 1))
                             for r in range(r1, r2 + 1))
            Gdk.Display.get_default().get_clipboard().set(text)

    def clear_cells(self) -> None:
        rect = self.selection_rect()
        if rect:
            r1, c1, r2, c2 = rect
            for (r, c), cell in list(self.cells.items()):
                if r is not None and r1 <= r <= r2 and c1 <= c <= c2:
                    cell.grab_focus()
                    cell.set_text("")

    def paste_into(self, cell: Gtk.Widget) -> None:
        """Paste at this cell: copied cells fill from here, anything else goes into the cell."""
        from ..page.paste import read_clipboard
        from ...core.paste import read_grid

        def done(html, text) -> None:
            grid = read_grid(html, text)
            if grid is not None and getattr(cell, "row", None) is not None:
                self.paste_grid(cell.row, cell.col, grid)
            else:
                cell.grab_focus()
                cell.get_delegate().activate_action("clipboard.paste", None)

        read_clipboard(done)

    def _cell_menu(self, widget: Gtk.Widget, row: int | None, col: int, header: bool, x: float, y: float) -> Gtk.Popover:
        """Right-click on a cell: the usual editing commands, then what changes the table."""
        on_data_row = row is not None and not header
        rows = len(self.block.rows)
        chosen, anchor = self._sel, self._anchor

        def act(fn) -> Callable[[], None]:
            def run() -> None:
                # closing the menu hands focus back to a cell, which would drop the selection it was opened on
                self._sel, self._anchor = chosen, anchor
                fn()

            return run

        at = row if on_data_row else 0
        if chosen:  # a block of cells
            edit = [(_("Cut"), act(lambda: (self.copy_selection(), self.clear_cells())), {"accel": menu.CUT}),
                    (_("Copy"), act(self.copy_selection), {"accel": menu.COPY}),
                    (_("Paste"), act(lambda: self.paste_into(widget)), {"accel": menu.PASTE, "enabled": menu.clipboard_has_something()}),
                    (_("Clear cells"), act(self.clear_cells))]
        else:
            edit = menu.edit_entries(widget, lambda: self.paste_into(widget))
        entries = [
            *edit,
            None,
            (_("Insert row above"), act(lambda: self.insert_row(at if on_data_row else 0))),
            (_("Insert row below"), act(lambda: self.insert_row(at + 1 if on_data_row else rows))),
            (_("Insert column left"), act(lambda: self.insert_column(col))),
            (_("Insert column right"), act(lambda: self.insert_column(col + 1))),
            (_("Delete row"), act(lambda: self.delete_row(row)), {"enabled": on_data_row}),
            (_("Delete column"), act(lambda: self._delete_col(col)), {"enabled": len(self.block.columns) > 1}),
            None,
            (_("Merge cells"), act(self.merge_selection), {"enabled": self.can_merge()}),
            (_("Split cell"), act(self.split_cell), {"enabled": self.can_split()}),
            (_("Format column…"), act(lambda: self.show_column_settings(col))),
            *([(_("Formula…"), act(lambda: self.start_formula(widget)), {"icon": "function"})]
              if isinstance(widget, CellEntry) else []),
            None,
            (_("Total row"), act(self.toggle_totals), {"checked": bool(self._show_totals or self.block.totals)}),
        ]
        if self.page:
            entries.append((_("Repeat header row"), act(self.toggle_repeat_header), {"checked": self.block.repeat_header}))
            if not self.block.title:
                entries.append((_("Add title"), act(lambda: (self.title_entry.set_visible(True),
                                                           self.title_entry.grab_focus())), {"icon": "title"}))
        if self.extra_menu:
            entries += [None, *((label, fn) for label, _ic, fn in self.extra_menu)]
        return menu.popup(widget, x, y, entries)

    def show_column_settings(self, c: int) -> None:
        """Type, decimals, default formula and total for one column, anchored on its header."""
        if c >= len(self.headers):
            return
        pop = Gtk.Popover()
        pop.set_parent(self.headers[c])
        pop.set_child(self._column_options(c))
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def toggle_totals(self) -> None:
        if self._show_totals or self.block.totals:
            self.block.totals = {}
            self._show_totals = False
        else:
            self._show_totals = True
        self.ctx.changed(self.block, "totals-row")
        self.rebuild()

    def insert_row(self, at: int) -> None:
        self.block.insert_row(at)
        self.ctx.changed(self.block, "rows")
        self.rebuild()
        cell = self.cells.get((max(0, min(at, len(self.block.rows) - 1)), 0))
        if cell:
            cell.grab_focus()

    def insert_column(self, at: int) -> None:
        names = {c.name.casefold() for c in self.block.columns}
        n = len(self.block.columns) + 1
        while f"Column {n}".casefold() in names:
            n += 1
        self.block.insert_column(at, Column(_("Column {n}").format(n=n)))
        self.ctx.changed(self.block, "columns")
        self.rebuild()
        if at < len(self.headers):
            self.headers[at].grab_focus()

    # ------------------------------------------------------------ display
    def _display_all(self) -> None:
        res = self.block.evaluate(self.ctx.engine, self.ctx.locale)
        for (r, c), cell in self.cells.items():
            if cell is self._editing:
                continue
            raw = self._raw(r, c)
            if raw in (None, ""):
                text = ""
            else:
                v = res.totals.get(c) if r is None else res.cells[r][c]
                text = self.block.cell_text(r, c, v, self._rctx)
            if cell.get_text() != text:  # setting the same text again would move the cursor to the start
                self._syncing = True
                cell.set_text(text)
                self._syncing = False
            cell.remove_css_class("cell-error")
            if text.startswith("#"):
                cell.add_css_class("cell-error")
            if raw and raw.startswith("="):
                cell.add_css_class("cell-formula")
            else:
                cell.remove_css_class("cell-formula")

    # ------------------------------------------------------------ building
    # ------------------------------------------------------------ continuing over sheets (page view)
    def _row_height(self, r: int | None) -> int:
        cells = [w for (row, c), w in self.cells.items() if row == r and self._extent_rows(row, c) == 1]
        return max((w.measure(Gtk.Orientation.VERTICAL, -1)[1] for w in cells), default=self._head_height())

    def _extent_rows(self, r: int | None, c: int) -> int:
        s = self._anchors.get((r, c))
        return s["rows"] if s else 1

    def _head_height(self) -> int:
        return max((h.measure(Gtk.Orientation.VERTICAL, -1)[1] for h in self.headers), default=0)

    def break_rows(self, room_first: int, room: int) -> list[int] | None:
        """The rows each following sheet starts with, as the printer splits it (the totals row counts as the
        row after the last). [] = it all fits; None = not even one row fits in `room_first`."""
        total = len(self.block.rows)
        count = total + (1 if (None, 0) in self.cells else 0)
        # a merged cell is never cut
        held = {r for (row, _c), s in self._anchors.items() if row >= 0 for r in range(row + 1, row + s["rows"])}
        head = self._head_height()
        title = self.title_entry.measure(Gtk.Orientation.VERTICAL, -1)[1] if self.block.title else 0  # as print
        used, limit, start, r = title + head, room_first, 0, 0
        cuts: list[int] = []
        while r < count:
            used += self._row_height(r if r < total else None)
            if used > limit:
                at = r
                while at in held:
                    at -= 1
                if at <= start:
                    if not cuts:
                        return None
                    at = r  # taller than a whole sheet: nothing better to do
                if at > start:
                    cuts.append(at)
                    start, r, used, limit = at, at, head if self.block.repeat_header else 0, room
                    continue
            r += 1
        return cuts

    def split(self, cuts: list[int]) -> list[Gtk.Widget]:
        """Move the rows from each cut on into a grid of its own, under a copy of the header."""
        total = len(self.block.rows)
        placed = []
        child = self.grid.get_first_child()
        while child:
            col, row, width, height = self.grid.query_child(child)
            if row > 0 and hasattr(child, "at"):
                placed.append((child, col, row - 1, width, height))
            child = child.get_next_sibling()
        for start, end in zip(cuts, [*cuts[1:], total + 1]):
            grid = Gtk.Grid(halign=Gtk.Align.START)
            grid.add_css_class("pg-grid")
            if self.block.repeat_header:
                self._repeat_header(grid)
            for cell, col, row, width, height in placed:
                if start <= row < end:
                    self.grid.remove(cell)
                    grid.attach(cell, col, 1 + row - start, width, height)
                    if row == start and not self.block.repeat_header:
                        cell.add_css_class("pg-top")  # first on its sheet: it draws its own top line
            part = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            part.add_css_class("pg-table")
            part.append(grid)
            self.parts.append(part)
        return self.parts

    def part_heights(self, cuts: list[int]) -> list[int]:
        """How tall, in px, the table is on each sheet when cut before those rows."""
        total = len(self.block.rows)
        count = total + (1 if (None, 0) in self.cells else 0)
        title = self.title_entry.measure(Gtk.Orientation.VERTICAL, -1)[1] if self.block.title else 0
        out = []
        for k, (a, b) in enumerate(zip([0, *cuts], [*cuts, count])):
            head = self._head_height() if not k or self.block.repeat_header else 0
            out.append((0 if k else title) + head + sum(self._row_height(r if r < total else None) for r in range(a, b)))
        return out

    def toggle_repeat_header(self) -> None:
        self.block.repeat_header = not self.block.repeat_header
        self.ctx.changed(self.block, "repeat_header")
        self.on_unsplit()

    def _repeat_header(self, grid: Gtk.Grid) -> None:
        for c, col in enumerate(self.block.columns):
            if (-1, c) in self._covered:
                continue
            h = entry(col.name, None, "", "pg-entry", "pg-cell", "pg-th", editable=False, can_focus=False, width_chars=4)
            h.update_property([Gtk.AccessibleProperty.LABEL], [_("{name} (repeated header)").format(name=col.name)])
            span = self._anchors.get((-1, c))
            if col.kind == "number" or span:
                h.set_alignment(0.5 if span else 1.0)
            self._place(grid, h, -1, c, 0, span["cols"] if span else 1, 1)

    def _clear(self) -> None:
        if self.parts:  # rows are about to change: the sheets have to be laid out again
            for part in self.parts:
                grid = part.get_first_child()
                while grid.get_first_child():
                    grid.remove(grid.get_first_child())
            self.parts = []
            self.on_unsplit()
        old: list = []
        child = self.grid.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            old += widgets_of(child)
            self.grid.remove(child)
            child = nxt
        discard_later(old)
        self._close_helper()
        self.cells.clear()
        self.headers.clear()
        self._editing = self._current = None

    def rebuild(self) -> None:
        self._clear()
        if self.page:
            self._rebuild_page()
            return
        ncols, g = len(self.block.columns), self.grid
        for c, col in enumerate(self.block.columns):
            letter = selectable(Gtk.Label(label=index_to_col(c)))
            letter.add_css_class("tiny")
            letter.add_css_class("faint")
            g.attach(letter, FIRST_DATA_COL + c, 0, 1, 1)
            head = Gtk.Box(spacing=2)
            # Renaming rewrites formulas that refer to the old name, so apply it once the
            # user is done (Enter or leaving the field), not on every keystroke.
            h = entry(col.name, None, _("Column"), "cell", "header-cell")
            h.set_property("width-chars", 8)
            h.connect("activate", lambda w, c=c, col=col: self._rename_column(col, c, w.get_text()))
            h.commits = True
            leave = Gtk.EventControllerFocus()
            leave.connect("leave", lambda *_, c=c, h=h, col=col: self._rename_column(col, c, h.get_text()))
            h.add_controller(leave)
            self.headers.append(h)
            head.append(h)
            head.append(self._column_menu(c))
            g.attach(head, FIRST_DATA_COL + c, 1, 1, 1)
        for r in range(len(self.block.rows)):
            n = selectable(Gtk.Label(label=str(r + 1), width_chars=3))
            n.add_css_class("tiny")
            n.add_css_class("faint")
            g.attach(n, 0, 2 + r, 1, 1)
            for c in range(ncols):
                g.attach(self._make_cell(r, c), FIRST_DATA_COL + c, 2 + r, 1, 1)
            g.attach(icon_button("close", _("Delete row {value}").format(value=r + 1), lambda r=r: self.delete_row(r)), FIRST_DATA_COL + ncols, 2 + r, 1, 1)
        t = selectable(Gtk.Label(label="Σ", width_chars=3))
        t.add_css_class("faint")
        t.set_tooltip_text(_("Totals row: type a formula such as =SUM([Column])"))
        g.attach(t, 0, 2 + len(self.block.rows), 1, 1)
        for c in range(ncols):
            g.attach(self._make_cell(None, c), FIRST_DATA_COL + c, 2 + len(self.block.rows), 1, 1)
        self._display_all()

    def _make_cell(self, r: int | None, c: int) -> CellEntry:
        cell = CellEntry(r, c)
        if self.page:
            cell.set_width_chars(3)  # the sheet decides the width, not the text
            for cls in ("cell",):
                cell.remove_css_class(cls)
            cell.add_css_class("pg-entry")
            cell.add_css_class("pg-cell")
            cell.add_css_class("pg-total" if r is None else "pg-td")
            self._add_context_menu(cell, r, c)
            if r is not None:
                self._add_shift_click(cell, r, c)
                self._add_pointing(cell, r, c)
        elif r is None:
            cell.add_css_class("total-cell")
        if r is None and not self.page:
            cell.set_placeholder_text("total")
        if self.block.columns[c].kind == "number":
            cell.set_alignment(1.0)
        cell.connect("changed", self._on_cell_changed)
        cell.connect("activate", lambda w: (self._close_helper(), self._move(w, 1)))
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_, w=cell: self._on_focus_in(w))
        focus.connect("leave", lambda *_, w=cell: self._on_focus_out(w))
        cell.add_controller(focus)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, kv, _kc, st, w=cell: self._on_key(w, kv, st))
        cell.add_controller(keys)
        # the entry's own text takes Shift+Left/Right before `keys` sees them: at the edge of the text they grow the cell selection
        sideways = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        sideways.connect("key-pressed", lambda _c, kv, _kc, st, w=cell: bool(
            self.page and w.row is not None and st & Gdk.ModifierType.SHIFT_MASK
            and kv in (Gdk.KEY_Left, Gdk.KEY_Right) and self._extend_selection(w, kv)) or self._step_over(w, kv))
        cell.add_controller(sideways)
        self.cells[(r, c)] = cell
        return cell

    def _step_over(self, cell: CellEntry, keyval: int) -> bool:
        """")" typed just before a ")" moves over it: picking cells closed the bracket already."""
        if keyval != Gdk.KEY_parenright or not cell.get_text().startswith("=") or cell.get_selection_bounds():
            return False
        if not cell.get_text()[cell.get_position():].startswith(")"):
            return False
        cell.set_position(cell.get_position() + 1)
        self._span = None
        return True

    # ------------------------------------------------------------ cell events
    def _address(self, cell: CellEntry) -> str:
        name = index_to_col(cell.col)
        return f"Σ {name}" if cell.row is None else f"{name}{cell.row + 1}"

    def _on_focus_in(self, cell: CellEntry) -> None:
        if cell is not self._current:
            self._close_helper()
        self._editing = self._current = cell
        self._span = self._picked = None
        self._before = self._raw(cell.row, cell.col)
        self._syncing = True
        try:
            cell.set_text(self._edit_text(cell.row, cell.col))
            if self.bar is not None:
                self.bar.set_text(cell.get_text())
        finally:
            self._syncing = False  # never leave edits switched off
        if self.bar is not None:
            self.address.set_label(self._address(cell))
            self.bar.set_sensitive(True)
        cell.set_position(-1)
        if self.page and cell.row is not None:
            self._on_cell_focus(cell.row, cell.col)
        self._show_inputs()

    def _on_focus_out(self, cell: CellEntry) -> None:
        if self._editing is cell:
            self._editing = None
            self._close_helper()
            self._finish_formula(cell)
        self._display_all()
        self._show_inputs()

    def _finish_formula(self, cell: CellEntry) -> None:
        """Leaving a cell: a lone "=" was never a formula (no #ERR! left behind), and brackets still open
        are closed, as spreadsheets do on Enter."""
        raw = self._raw(cell.row, cell.col) or ""
        if not raw.startswith("="):
            return
        done = "" if not raw[1:].strip() else formula.closed(raw, len(raw))
        if done != raw:
            self._set_raw(cell.row, cell.col, self._canonical(cell.col, done))
            self.ctx.changed(self.block, f"cell:{cell.row}:{cell.col}")

    def _on_cell_changed(self, cell: CellEntry) -> None:
        if self._syncing or cell is not self._editing:
            return
        self._store(cell, cell.get_text())
        if self.bar is not None:
            self._syncing = True
            self.bar.set_text(cell.get_text())
            self._syncing = False
        elif cell.get_text().startswith("="):
            self._show_helper(cell)
        else:
            self._close_helper()

    def _on_bar_changed(self, text: str) -> None:
        cell = self._current
        if self._syncing or cell is None:
            return
        self._store(cell, text)
        if cell is self._editing:
            self._syncing = True
            cell.set_text(text)
            self._syncing = False

    # ------------------------------------------------------------ formulas (page view)
    def start_formula(self, cell: CellEntry) -> None:
        cell.grab_focus()
        if not cell.get_text():
            cell.set_text("=")
        cell.set_position(-1)
        self._show_helper(cell)

    def _show_helper(self, cell: CellEntry) -> None:
        if self.get_root() is None:
            return
        if self._helper is None:
            self._helper = formula.Helper(self.grid, self.loc, self._add_function)
            self._helper.on_pick = self._complete
        GLib.idle_add(self._offer)  # once the cursor has moved past what was just typed
        raw, result = self._raw(cell.row, cell.col), ""
        if raw and raw.startswith("=") and len(raw) > 1:
            res = self.block.evaluate(self.ctx.engine, self.ctx.locale)
            value = res.totals.get(cell.col) if cell.row is None else res.cells[cell.row][cell.col]
            result = self.block.cell_text(cell.row, cell.col, value, self._rctx)
            if result.startswith("#") and (raw.count("(") > raw.count(")") or raw[-1].isalpha() or raw[-1] in "=+-*/^(,<>&:["):
                result = ""  # not wrong yet, only unfinished
        self._helper.show(self._address(cell), result)

    def _offer(self) -> bool:
        cell = self._editing
        if cell is not None and self._helper is not None:
            self._helper.offer(*formula.suggest(cell.get_text(), cell.get_position(), self.loc,
                                                [c.name for i, c in enumerate(self.block.columns)  # not itself
                                                 if cell.row is None or i != cell.col]))
        return False

    def _complete(self) -> None:
        cell, helper = self._editing, self._helper
        if cell is None or helper is None or not helper.matches:
            return
        text, insert = cell.get_text(), helper.matches[helper.chosen][1]
        rest = text[cell.get_position():]
        if insert.endswith("]") and rest.startswith("]"):
            rest = rest[1:]
        self._type_into(cell, text[:helper.start] + insert + rest, helper.start + len(insert))

    def _close_helper(self) -> None:
        if self._helper is not None:
            self._helper.close()
            self._helper = None

    def _add_function(self, name: str) -> None:
        cell = self._editing
        if cell is None:
            return
        text, at = cell.get_text(), cell.get_position()
        if not text.startswith("="):
            text, at = "=", 1
        self._type_into(cell, text[:at] + f"{name}(" + text[at:], at + len(name) + 1)

    def _type_into(self, cell: CellEntry, text: str, cursor: int) -> None:
        cell.set_text(text)
        cell.set_position(cursor)

    def _pointing(self) -> bool:
        cell = self._editing
        return self.page and cell is not None and formula.pointing(cell.get_text(), cell.get_position(), self._span)

    def point_at(self, a: tuple[int, int], b: tuple[int, int]) -> None:
        """Put the address of the cells from `a` to `b` (row -1 = a heading: its column) into the formula."""
        cell = self._editing
        if cell is None:
            return
        ref = f"[{self.block.columns[b[1]].name}]" if a[0] < 0 else formula.reference(a, b)
        text, span = formula.put(cell.get_text(), cell.get_position(), self._span, ref)
        self._span, self._picked = span, a
        text = formula.closed(text, span[1])
        self._type_into(cell, text, span[1])
        self._show_helper(cell)

    def _add_pointing(self, widget: Gtk.Widget, r: int, c: int) -> None:
        """While a formula is being written, pressing another cell adds it instead of moving there."""
        drag = Gtk.GestureDrag(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        start: list = []

        def begin(gesture, _x, _y) -> None:
            start.clear()
            if widget is self._editing or not self._pointing():
                return
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            shift = gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK
            start.append(self._picked if shift and self._picked and r >= 0 else (r, c))
            self.point_at(start[0], (r, c))

        def update(gesture, dx: float, dy: float) -> None:
            ok, x, y = gesture.get_start_point()
            if not (start and ok and start[0][0] >= 0):
                return
            for (row, col), other in self.cells.items():
                if row is None or other is self._editing:
                    continue
                found, at = widget.compute_point(other, Graphene.Point().init(x + dx, y + dy))
                if found and other.contains(at.x, at.y):
                    self.point_at(start[0], (row, col))

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        widget.add_controller(drag)

    def _store(self, cell: CellEntry, text: str) -> None:
        self._set_raw(cell.row, cell.col, self._canonical(cell.col, text))
        self.ctx.changed(self.block, f"cell:{cell.row}:{cell.col}")
        self._display_all()
        self._show_inputs()

    def _show_inputs(self) -> None:
        """While a cell with a formula has the cursor: the cells it uses are marked, and while it is being
        written every other cell shows its address (B2), so you can see what to point at or type."""
        if not self.page:
            return
        cell = self._editing
        raw = (self._raw(cell.row, cell.col) or "") if cell is not None else ""
        used = inputs(raw, cell.row, [c.name for c in self.block.columns], len(self.block.rows)) if cell else set()
        writing = cell is not None and cell.get_text().startswith("=")
        for (r, c), w in self.cells.items():
            (w.add_css_class if (r, c) in used else w.remove_css_class)("pg-ref")
            address = f"{index_to_col(c)}{r + 1}" if writing and r is not None and w is not cell else ""
            if w.address != address:
                w.address = address
                w.queue_draw()

    def _move(self, cell: CellEntry, dr: int) -> None:
        r = cell.row
        if r is None:
            return
        nr = r + dr
        if nr >= len(self.block.rows) and dr > 0:
            self.add_row(focus_col=cell.col)
            return
        target = self._visible(nr, cell.col) if nr >= 0 else None
        if target:
            target.grab_focus()

    def _on_key(self, cell: CellEntry, keyval: int, state=0) -> bool:
        if self._helper is not None and self._helper.matches:
            if keyval == Gdk.KEY_Tab:
                self._complete()
                return True
            if keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
                self._helper.step(1 if keyval == Gdk.KEY_Down else -1)
                return True
        if keyval == Gdk.KEY_Escape and self._helper is not None:
            self._set_raw(cell.row, cell.col, self._before)
            self.ctx.changed(self.block, f"cell:{cell.row}:{cell.col}")
            self._syncing = True
            cell.set_text(self._edit_text(cell.row, cell.col))
            self._syncing = False
            self._close_helper()
            return True
        if self.page and cell.row is not None:
            if keyval == Gdk.KEY_Escape and self._sel:
                self.clear_selection()
                return True
            if state & Gdk.ModifierType.SHIFT_MASK and self._extend_selection(cell, keyval):
                return True
        if (keyval == Gdk.KEY_Tab and cell.row is not None and cell.row == len(self.block.rows) - 1
                and cell.col == len(self.block.columns) - 1):
            self.add_row(focus_col=0)  # like a word processor: Tab out of the last cell starts a new row
            return True
        if keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            if cell.row is None:
                return True
            below = cell.row + self._extent(cell.row, cell.col)[2] - cell.row + 1  # skip past a tall merged cell
            nxt = self._visible(below, cell.col) if below < len(self.block.rows) else self.cells.get((None, cell.col))
            if nxt:
                nxt.grab_focus()
            return True
        if keyval in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            nr = len(self.block.rows) - 1 if cell.row is None else cell.row - 1
            target = self._visible(nr, cell.col) if nr >= 0 else None
            if target:
                target.grab_focus()
            return True
        return False

    def _extend_selection(self, cell: CellEntry, keyval: int) -> bool:
        """Shift+arrows grow the cell selection (Left/Right only at the edge of the text, so text selecting still works)."""
        dr = {Gdk.KEY_Up: -1, Gdk.KEY_Down: 1}.get(keyval, 0)
        dc = {Gdk.KEY_Left: -1, Gdk.KEY_Right: 1}.get(keyval, 0)
        if not (dr or dc) or self._anchor is None:
            return False
        if dc and ((dc < 0 and cell.get_position() > 0) or (dc > 0 and cell.get_position() < len(cell.get_text()))):
            return False
        cur = self._sel or self._extent(*self._anchor)
        end_r = cur[2] if dr >= 0 else cur[0]
        end_c = cur[3] if dc >= 0 else cur[1]
        nr = max(0, min(len(self.block.rows) - 1, end_r + dr))
        nc = max(0, min(len(self.block.columns) - 1, end_c + dc))
        self._shift_selecting = True
        self.select_range(self._anchor, (nr, nc))
        GLib.idle_add(lambda: (setattr(self, "_shift_selecting", False), False)[1])
        return True

    # ------------------------------------------------------------ structure
    def add_row(self, focus_col: int = 0) -> None:
        self.block.add_row()
        self.ctx.changed(self.block, "rows")
        self.rebuild()
        cell = self.cells.get((len(self.block.rows) - 1, min(focus_col, len(self.block.columns) - 1)))
        if cell:
            cell.grab_focus()

    def delete_row(self, r: int) -> None:
        self.block.delete_row(r)
        self.ctx.changed(self.block, "rows")
        self.rebuild()

    def _rename_column(self, column, c: int, text: str) -> None:
        """Only if that column is still where the header was made for it: a header losing focus while the
        table is rebuilt (a column deleted, say) must not rename its neighbour."""
        if c < len(self.block.columns) and self.block.columns[c] is column:
            self._rename(c, text)

    def paste_grid(self, row: int, col: int, grid) -> None:
        """Fill cells from (row, col) with copied ones, adding rows and columns as needed."""
        from ...core.paste import canonical_cells

        while len(self.block.columns) < col + grid.width:
            taken, n = {x.name.casefold() for x in self.block.columns}, len(self.block.columns) + 1
            while f"column {n}" in taken:
                n += 1
            self.block.insert_column(len(self.block.columns), Column(_("Column {n}").format(n=n)))
        while len(self.block.rows) < row + len(grid.rows):
            self.block.add_row()
        for r, cells in enumerate(canonical_cells(grid, self.block.columns[col:], self.ctx.locale)):
            line = self.block.rows[row + r]
            line += [None] * (len(self.block.columns) - len(line))
            for c, value in enumerate(cells):
                if not self.block.is_covered(row + r, col + c):
                    line[col + c] = value or None
        self.ctx.changed(self.block, None)
        self.rebuild()

    def add_column(self) -> None:
        names = {c.name.casefold() for c in self.block.columns}
        n = len(self.block.columns) + 1
        while f"Column {n}".casefold() in names:
            n += 1
        self.block.add_column(Column(_("Column {n}").format(n=n)))
        self.ctx.changed(self.block, "columns")
        self.rebuild()
        self.headers[-1].grab_focus()

    def _rename(self, c: int, new: str) -> None:
        if c >= len(self.block.columns):
            return  # table was rebuilt since
        old = self.block.columns[c].name
        new = new.replace("[", "").replace("]", "").strip()  # brackets delimit [column] references
        taken = {col.name.strip().casefold() for i, col in enumerate(self.block.columns) if i != c}
        if not new or new.casefold() in taken:
            self.headers[c].set_text(old)  # a column needs its own name, or formulas couldn't tell them apart
            return
        if new == old:
            return
        self.block.columns[c].name = new
        if old.strip():  # keep formulas that refer to [old] working
            for row in self.block.rows:
                for i, v in enumerate(row):
                    if v:
                        row[i] = rename_column_refs(v, old, new)
            for k, v in list(self.block.totals.items()):
                self.block.totals[k] = rename_column_refs(v, old, new)
            for col in self.block.columns:
                if col.formula:
                    col.formula = rename_column_refs(col.formula, old, new)
        self.ctx.changed(self.block, f"rename:{c}")
        self._display_all()

    # ------------------------------------------------------------ column menu
    def _column_menu(self, c: int) -> Gtk.MenuButton:
        col = self.block.columns[c]
        mb = Gtk.MenuButton(tooltip_text=_("Column options"))
        mb.set_child(icon("more_vert"))
        mb.add_css_class("flat")
        mb.add_css_class("circle")
        mb.add_css_class("small")
        mb.update_property([Gtk.AccessibleProperty.LABEL], [_("Options for column {name}").format(name=col.name)])
        mb.set_popover(Gtk.Popover(child=self._column_options(c)))
        return mb

    def _column_options(self, c: int) -> Gtk.Box:
        col = self.block.columns[c]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        box.set_size_request(300, -1)

        def labelled(text: str, w: Gtk.Widget) -> None:
            lbl = selectable(Gtk.Label(label=text, xalign=0))
            lbl.add_css_class("tiny")
            lbl.add_css_class("dim")
            box.append(lbl)
            box.append(w)

        labelled(_("Type"), segmented(KINDS, col.kind, lambda v: self._set_kind(c, v)))
        labelled(_("Decimals"), dropdown(DECIMALS, "" if col.decimals is None else str(col.decimals), lambda v: self._set_decimals(c, v)))
        f = entry(self._localized(col.formula) if col.formula and col.formula.startswith("=") else (col.formula or ""),
                  lambda v: self._set_default_formula(c, v), _("e.g. =[Index nou]-[Index vechi]"))
        labelled(_("Default formula for new rows"), f)
        fill = Gtk.Button(label=_("Apply to all rows"), halign=Gtk.Align.START)
        fill.add_css_class("text")
        fill.add_css_class("small")
        fill.connect("clicked", lambda *_: self._fill_down(c))
        box.append(fill)
        current = ""
        m = re.fullmatch(r"=([A-Z]+)\(\[" + re.escape(col.name) + r"\]\)", self.block.totals.get(str(c), ""), re.I)
        if m:
            current = m.group(1).upper()
        labelled(_("Total"), dropdown(TOTAL_PRESETS, current, lambda v: self._set_total(c, v)))
        row = Gtk.Box(spacing=6)
        row.append(icon_button("arrow_upward", _("Move left"), lambda: self._move_col(c, -1)))
        row.append(icon_button("arrow_downward", _("Move right"), lambda: self._move_col(c, 1)))
        row.append(Gtk.Box(hexpand=True))
        dele = Gtk.Button(label=_("Delete column"))
        dele.add_css_class("danger")
        dele.add_css_class("small")
        dele.connect("clicked", lambda *_: self._delete_col(c))
        row.append(dele)
        box.append(row)
        return box

    def _set_kind(self, c: int, kind: str) -> None:
        self.block.columns[c].kind = kind
        self.ctx.changed(self.block, f"kind:{c}")
        self._deferred_rebuild()

    def _set_decimals(self, c: int, v: str) -> None:
        self.block.columns[c].decimals = int(v) if v else None
        self.ctx.changed(self.block, f"dec:{c}")
        self._display_all()

    def _set_default_formula(self, c: int, text: str) -> None:
        text = text.strip()
        if text and not text.startswith("="):
            text = "=" + text
        try:
            canon = canonicalize(text, self.loc) if text else None
        except FormulaError:
            canon = text
        self.block.columns[c].formula = canon or None
        self.ctx.changed(self.block, f"defformula:{c}")

    def _fill_down(self, c: int) -> None:
        f = self.block.columns[c].formula
        if not f:
            return
        f = f if f.startswith("=") else "=" + f
        for row in self.block.rows:
            row += [None] * (len(self.block.columns) - len(row))
            row[c] = f
        self.ctx.changed(self.block, f"fill:{c}")
        self._display_all()

    def _set_total(self, c: int, fn: str) -> None:
        name = self.block.columns[c].name
        self.block.set_total(c, f"={fn}([{name}])" if fn else None)
        self.ctx.changed(self.block, f"total:{c}")
        shown = any(row is None for row, _col in self.cells)
        if shown != bool(self._show_totals or self.block.totals):
            self._deferred_rebuild()  # the totals row has to appear (or go)
        else:
            self._display_all()

    def _move_col(self, c: int, d: int) -> None:
        j = c + d
        cols = self.block.columns
        if not 0 <= j < len(cols):
            return
        self.block.clear_spans_in_columns(min(c, j), max(c, j))  # reordering would tear merged cells apart
        cols[c], cols[j] = cols[j], cols[c]
        for row in self.block.rows:
            row += [None] * (len(cols) - len(row))
            row[c], row[j] = row[j], row[c]
        t = self.block.totals
        a, b = t.pop(str(c), None), t.pop(str(j), None)
        if a is not None:
            t[str(j)] = a
        if b is not None:
            t[str(c)] = b
        self.ctx.changed(self.block, "move-col")
        self._deferred_rebuild()

    def _delete_col(self, c: int) -> None:
        self.block.delete_column(c)
        self.ctx.changed(self.block, "del-col")
        self._deferred_rebuild()

    def _deferred_rebuild(self) -> None:
        # Rebuilding destroys the popover that triggered it; let its handler finish first.
        from gi.repository import GLib

        GLib.idle_add(lambda: (self.rebuild(), False)[1])
