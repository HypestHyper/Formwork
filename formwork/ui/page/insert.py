"""Insert panel (one flat popover) and the Word-style table size picker."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ...core.blocks import Column, FieldBlock, HeaderBlock, SpacerBlock, TableBlock, TextBlock
from ...core.model import Block
from ..editor.blocks import block_specs
from ..editor.widgets import calm
from ..icons import icon
from ..selectable import selectable
from .paste import paste, read_clipboard
from ..signature import choose_picture, signature_panel
from ...i18n import _

PICKER_ROWS, PICKER_COLS = 6, 8     # the quick grid; any other size can be typed below it
MAX_TABLE_ROWS, MAX_TABLE_COLS = 200, 20


def make_table(rows: int, cols: int) -> TableBlock:
    """An empty table: `cols` columns and `rows` data rows. Names are placeholders to overwrite."""
    cols = max(1, min(cols, MAX_TABLE_COLS))
    rows = max(1, min(rows, MAX_TABLE_ROWS))
    t = TableBlock(columns=[Column(_("Column {value}").format(value=i + 1)) for i in range(cols)])
    for _i in range(rows):
        t.add_row()
    return t


# What the Insert group and the insert panel offer. (label, icon, factory)
QUICK_BLOCKS: list[tuple[str, str, Callable[[], Block]]] = [
    (_("Heading"), "title", lambda: HeaderBlock(text="")),
    (_("Text"), "text_fields", lambda: TextBlock(text="")),
    (_("Field"), "edit", lambda: FieldBlock(label=_("Label"))),
    (_("Spacer"), "space_bar", lambda: SpacerBlock()),
]


class TableGridPicker(Gtk.Box):
    """Hover to choose columns × rows, click to insert, like the grid in Word's Insert > Table."""

    def __init__(self, on_pick: Callable[[int, int], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.on_pick = on_pick
        self.size = (0, 0)  # (cols, rows) currently highlighted
        self.status = selectable(Gtk.Label(label=_("Pick a size"), xalign=0))
        self.status.add_css_class("small")
        self.status.add_css_class("dim")
        self.append(self.status)
        self.grid = Gtk.Grid(column_spacing=2, row_spacing=2, halign=Gtk.Align.START)
        self.cells: list[list[Gtk.Box]] = []
        for r in range(PICKER_ROWS):
            row = []
            for c in range(PICKER_COLS):
                cell = Gtk.Box()
                cell.add_css_class("grid-pick")
                cell.set_size_request(16, 16)
                motion = Gtk.EventControllerMotion()
                motion.connect("enter", lambda *_a, c=c, r=r: self.highlight(c + 1, r + 1))
                cell.add_controller(motion)
                click = Gtk.GestureClick()
                click.connect("released", lambda *_a, c=c, r=r: self.pick(c + 1, r + 1))
                cell.add_controller(click)
                self.grid.attach(cell, c, r, 1, 1)
                row.append(cell)
            self.cells.append(row)
        self.append(self.grid)
        leave = Gtk.EventControllerMotion()
        leave.connect("leave", lambda *_: self.highlight(0, 0))
        self.grid.add_controller(leave)
        self.append(self._custom_size())

    def _custom_size(self) -> Gtk.Widget:
        """Type any size: columns, rows, then Enter or Insert."""
        box = Gtk.Grid(column_spacing=8, row_spacing=6, margin_top=4)
        self.spins: list[Gtk.SpinButton] = []
        for i, (name, top, value) in enumerate(((_("Columns"), MAX_TABLE_COLS, 3), (_("Rows"), MAX_TABLE_ROWS, 3))):
            label = Gtk.Label(label=name, xalign=0, hexpand=True)
            label.add_css_class("small")
            sb = Gtk.SpinButton.new_with_range(1, top, 1)
            calm(sb).set_value(value)
            sb.set_numeric(True)
            sb.set_activates_default(False)
            sb.update_property([Gtk.AccessibleProperty.LABEL], [_("{name} (1 to {top})").format(name=name, top=top)])
            sb.set_tooltip_text(_("1 to {top}").format(top=top))
            sb.connect("activate", lambda *_: self.pick_custom())
            box.attach(label, 0, i, 1, 1)
            box.attach(sb, 1, i, 1, 1)
            self.spins.append(sb)
        insert = Gtk.Button(label=_("Insert table"))
        insert.add_css_class("tonal")
        insert.add_css_class("small")
        insert.connect("clicked", lambda *_: self.pick_custom())
        box.attach(insert, 0, 2, 2, 1)
        return box

    def pick_custom(self) -> None:
        for sb in self.spins:
            sb.update()  # take what has been typed, even if the field was not left
        self.pick(self.spins[0].get_value_as_int(), self.spins[1].get_value_as_int())

    def highlight(self, cols: int, rows: int) -> None:
        self.size = (cols, rows)
        for r, row in enumerate(self.cells):
            for c, cell in enumerate(row):
                (cell.add_css_class if c < cols and r < rows else cell.remove_css_class)("on")
        self.status.set_label(_("{cols} columns × {rows} rows").format(cols=cols, rows=rows) if cols else _("Pick a size"))

    def pick(self, cols: int, rows: int) -> None:
        self.on_pick(cols, rows)

    def activate_keyboard(self) -> None:
        """Keyboard users get a sensible default instead of a mouse-only control."""
        self.pick(3, 3)


def _table_submenu(on_pick: Callable[[int, int], None]) -> Gtk.MenuButton:
    """A "Table" row that opens the size picker beside the menu, so the menu itself stays short."""
    pop = Gtk.Popover(position=Gtk.PositionType.RIGHT)
    holder = Gtk.Box(margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
    pop.set_child(holder)

    def build(_p) -> None:
        if holder.get_first_child() is None:
            holder.append(TableGridPicker(lambda c, r: (pop.popdown(), on_pick(c, r))))

    pop.connect("show", build)
    return _sub_row(_("Table"), "table_chart", pop)


def _signature_submenu(canvas, close: Callable[[], None]) -> Gtk.MenuButton:
    pop = Gtk.Popover(position=Gtk.PositionType.RIGHT)

    def show(p) -> None:
        p.set_child(signature_panel(canvas.app.library, canvas.add_picture, canvas,
                                    lambda: (p.popdown(), close()), canvas.toast))

    pop.connect("show", show)
    return _sub_row(_("Signature"), "signature", pop)


def _sub_row(label: str, ic: str, pop: Gtk.Popover) -> Gtk.MenuButton:
    inner = Gtk.Box(spacing=8)
    inner.append(icon(ic))
    inner.append(Gtk.Label(label=label, xalign=0, hexpand=True))
    inner.append(icon("chevron_right"))
    row = Gtk.MenuButton(popover=pop, direction=Gtk.ArrowType.RIGHT)
    row.set_child(inner)
    row.add_css_class("menu-sub")
    row.update_property([Gtk.AccessibleProperty.LABEL], [label])
    hover = Gtk.EventControllerMotion()  # like the other submenus
    hover.connect("enter", lambda *_: row.popup())
    row.add_controller(hover)
    return row


def build_insert_panel(canvas, page: int, index: int, close: Callable[[], None], for_block: Block | None = None,
                       top: Gtk.Widget | None = None) -> Gtk.Widget:
    """Everything you can put at (page, index): block types, a table grid, saved blocks, and,
    when opened from a block, what you can do with that block."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    box.set_size_request(216, -1)
    outer = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, max_content_height=620,
                               min_content_width=228, child=box)  # scrolls inside a short window instead of running off it
    if top is not None:  # editing commands for what was right-clicked
        box.append(top)
        box.append(Gtk.Separator())
    head = selectable(Gtk.Label(label=_("Insert here"), xalign=0))
    head.add_css_class("heading")
    box.append(head)

    tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=2,
                        column_spacing=2, row_spacing=0, homogeneous=True)
    # block types added by plugins appear after the built-in ones
    builtin = {"header", "text", "field", "signature", "spacer", "table"}
    extra = [(sp.label, sp.icon, sp.create) for sp in (block_specs[n] for n in block_specs) if sp.insertable and sp.type not in builtin]
    for label, ic, factory in [*QUICK_BLOCKS, *extra]:
        b = Gtk.Button()
        inner = Gtk.Box(spacing=8, halign=Gtk.Align.START)
        inner.append(icon(ic))
        inner.append(Gtk.Label(label=label))
        b.set_child(inner)
        b.add_css_class("menu-row")
        b.add_css_class("insert-block")
        if label == _("Field"):
            b.set_tooltip_text(_("A label with a line to fill in: text, number, date, period or choice"))
        b.connect("clicked", lambda *_, f=factory: (close(), canvas.insert_at(page, index, f())))
        tiles.append(b)
    box.append(tiles)

    box.append(_table_submenu(lambda c, r: (close(), canvas.insert_at(page, index, make_table(r, c)))))
    if top is None:  # otherwise Paste is already above
        clip = Gtk.Button()
        inner = Gtk.Box(spacing=8)
        inner.append(icon("content_paste"))
        inner.append(Gtk.Label(label=_("Paste"), xalign=0))
        clip.set_child(inner)
        clip.add_css_class("menu-row")
        clip.set_tooltip_text(_("Paste what you copied here: text, a table, a picture (Ctrl+V)"))
        clip.connect("clicked", lambda *_: (close(), read_clipboard(
            lambda html, text: paste(canvas, html, text, at=(page, index)))))
        box.append(clip)
    if not hasattr(canvas.session, "saved_id"):  # a saved block can't carry pictures
        box.append(_signature_submenu(canvas, close))
        picture = Gtk.Button()
        inner = Gtk.Box(spacing=8)
        inner.append(icon("image"))
        inner.append(Gtk.Label(label=_("Picture"), xalign=0))
        picture.set_child(inner)
        picture.add_css_class("menu-row")
        picture.connect("clicked", lambda *_: (close(), choose_picture(
            canvas, lambda data, mime: canvas.add_picture(data, mime, photo=True), canvas.toast)))
        box.append(picture)

    saved = canvas.app.library.list_blocks()
    if saved:
        s_head = selectable(Gtk.Label(label=_("Saved blocks"), xalign=0))
        s_head.add_css_class("subheading")
        box.append(s_head)
        for sb in saved[:8]:
            row = Gtk.Box(spacing=4)
            name = Gtk.Button(label=sb.name, hexpand=True)
            name.add_css_class("menu-row")
            name.get_child().set_halign(Gtk.Align.START)
            name.set_tooltip_text(_("Insert"))
            name.connect("clicked", lambda *_, sb=sb: (close(), canvas.insert_all(page, index, sb.instantiate_all(False))))
            empty = Gtk.Button()
            empty.set_child(icon("add_circle"))
            empty.add_css_class("flat")
            empty.add_css_class("circle")
            empty.add_css_class("small")
            empty.set_tooltip_text(_("Insert a blank copy"))
            empty.update_property([Gtk.AccessibleProperty.LABEL], [_("Insert a blank copy of {name}").format(name=sb.name)])
            empty.connect("clicked", lambda *_, sb=sb: (close(), canvas.insert_all(page, index, sb.instantiate_all(True))))
            row.append(name)
            row.append(empty)
            box.append(row)

    if for_block is not None:
        box.append(Gtk.Separator())
        held = for_block.id in canvas.held
        for label, ic, fn in (
            (_("Move up"), "arrow_upward", lambda: canvas.session.move_block(for_block, -1)),
            (_("Move down"), "arrow_downward", lambda: canvas.session.move_block(for_block, 1)),
            (_("Place in line with text") if held else _("Position freely"), "open_with",
             lambda: canvas.unplace(for_block) if held else canvas.place_freely(for_block)),
            (_("Duplicate"), "content_copy", lambda: canvas.session.duplicate_block(for_block)),
            (_("Save to Blocks…"), "bookmark_add", lambda: canvas.save_block_as(for_block)),
            (_("Delete"), "delete", lambda: canvas.session.remove_block(for_block)),
        ):
            b = Gtk.Button()
            inner = Gtk.Box(spacing=8, halign=Gtk.Align.START)
            inner.append(icon(ic))
            inner.append(Gtk.Label(label=label))
            b.set_child(inner)
            b.add_css_class("menu-row")
            b.connect("clicked", lambda *_, fn=fn: (close(), fn()))
            box.append(b)
    return outer
