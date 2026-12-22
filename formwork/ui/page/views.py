"""How each block looks and edits on the page, plus the Format-group tools shown in the ribbon.

Register your own with `register_page_view`. A block type without a page view falls back to the
form-style editor inside a bordered box, so plugins keep working.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from ...core.blocks import FieldBlock, HeaderBlock, SignatureBlock, SpacerBlock, TableBlock, TextBlock
from ...core.model import Block
from ...core.richtext import list_changes, list_line, list_mark
from ...core.registry import Registry
from ..editor.table import CellEntry, TableEditor
from ..editor.widgets import EditorContext, entry, spin
from .fields import field_tools, value_widgets
from ..signature import preview, signature_panel
from ..tools import export_table
from .flow import FlowedText, lay_out, narrowest_px
from .formatting import PANGO_FAMILY, attributes
from ...i18n import _

PageView = Callable[[Block, "PageHost"], Gtk.Widget]
ToolsFactory = Callable[[Block, "PageHost"], list[Gtk.Widget]]


@dataclass
class PageViewSpec:
    view: PageView
    tools: ToolsFactory | None = None


page_views: Registry[PageViewSpec] = Registry("page view")


def register_page_view(block_type: str, view: PageView, tools: ToolsFactory | None = None) -> None:
    page_views.register(block_type, PageViewSpec(view, tools), replace=True)


class PageHost:
    """What a page view may ask of the canvas that shows it (kept small so views stay testable)."""

    ctx: EditorContext
    zoom: float
    tables: dict[str, "TableEditor"]  # block id -> its live table widget (for the ribbon's table tools)

    def px(self, mm: float) -> int: ...
    def text_height(self, text: str, size: str = "normal", block: Block | None = None) -> int: ...  # wrapped height here
    def format_moved(self) -> None: ...  # the caret or focused box changed
    def insert_after(self, block: Block, new: Block, focus: bool = True) -> None: ...
    def remove_and_focus_previous(self, block: Block) -> None: ...
    def refresh_block(self, block: Block) -> None: ...  # rebuild one block's view after a property change
    def reflow(self) -> None: ...  # lay the sheets out again
    def focus_in_place(self, widget: Gtk.Widget) -> None: ...  # focus without scrolling the page
    def see_through(self, on: bool) -> None: ...  # fade pictures while the text around them is typed


ALIGN_X = {"left": 0.0, "center": 0.5, "right": 1.0, "justify": 0.0}
ALIGNS = [("left", _("Left"), "format_align_left"), ("center", _("Center"), "format_align_center"), ("right", _("Right"), "format_align_right")]


def _flat(text: str, on_change, placeholder: str, *classes: str, **props) -> Gtk.Entry:
    props.setdefault("width_chars", 4)  # GTK's default minimum is ~150px, which would push past a zoomed-out sheet
    return entry(text, on_change, placeholder, "pg-entry", *classes, **props)


# ------------------------------------------------------------------ text and heading


class WrappingTextView(Gtk.TextView):
    """GtkTextView reports a constant size request, so a parent never asks how tall it is at a given
    width and every paragraph is squeezed to one line on a long page. Say the truth."""

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH


def _line_h(font: Pango.FontDescription) -> float:
    return font.get_size() / Pango.SCALE * 1.35  # the printed line height (render/css.py)


def _text_view(b: TextBlock, host: PageHost) -> Gtk.Widget:
    tv = WrappingTextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, hexpand=True, accepts_tab=False)
    tv.add_css_class("pg-text")
    tv.add_css_class(f"pg-{b.size}")
    tv.set_justification({"left": Gtk.Justification.LEFT, "center": Gtk.Justification.CENTER, "right": Gtk.Justification.RIGHT,
                          "justify": Gtk.Justification.FILL}.get(b.align, Gtk.Justification.LEFT))
    buf = tv.get_buffer()
    buf.set_enable_undo(False)
    buf.set_text(b.text)
    box_tag = buf.create_tag("fmt-box")
    run_tags = {"b": buf.create_tag("fmt-b", weight=Pango.Weight.BOLD), "i": buf.create_tag("fmt-i", style=Pango.Style.ITALIC),
                "u": buf.create_tag("fmt-u", underline=Pango.Underline.SINGLE)}

    def box_format() -> None:
        """The style of the whole paragraph, as one tag over all of it."""
        base = host.metrics.font_pt * {"small": 0.82, "normal": 1.0, "large": 1.2}.get(b.size, 1.0)
        box_tag.props.scale = (b.size_pt / base) if b.size_pt else 1.0
        box_tag.props.weight = Pango.Weight.BOLD if b.bold else Pango.Weight.NORMAL
        box_tag.props.style = Pango.Style.ITALIC if b.italic else Pango.Style.NORMAL
        box_tag.props.underline = Pango.Underline.SINGLE if b.underline else Pango.Underline.NONE
        box_tag.props.foreground = b.color or "#000000"
        box_tag.props.family = PANGO_FAMILY.get(b.font, b.font) or host.metrics.font_family.split(",")[0].strip().strip('"')
        if b.line_spacing != 1.0:
            box_tag.props.line_height = b.line_spacing
        else:
            box_tag.props.line_height_set = False
        buf.apply_tag(box_tag, buf.get_start_iter(), buf.get_end_iter())

    def run_format() -> None:
        for tag in run_tags.values():
            buf.remove_tag(tag, buf.get_start_iter(), buf.get_end_iter())
        for start, end, style in b.runs:
            buf.apply_tag(run_tags[style], buf.get_iter_at_offset(start), buf.get_iter_at_offset(end))

    def read_runs() -> list:
        """Where the formatted stretches are now (typing moves them along)."""
        runs = []
        for style, tag in run_tags.items():
            it = buf.get_start_iter()
            while True:
                if not it.starts_tag(tag) and not it.forward_to_tag_toggle(tag):
                    break
                start = it.get_offset()
                it.forward_to_tag_toggle(tag)
                runs.append([start, it.get_offset(), style])
                if it.is_end():
                    break
        return sorted(runs)

    box_format()
    run_format()

    hint = Gtk.Label(label=_("Type here"), xalign=0, can_target=False, halign=Gtk.Align.START, valign=Gtk.Align.START)
    hint.add_css_class("pg-placeholder")
    hint.set_visible(not b.text)
    # GtkTextView doesn't report its wrapped height to its parents reliably, which collapses paragraphs on a
    # long page. The sheet has a fixed width, so measure the text ourselves and ask for exactly that much.
    def fit() -> None:
        tv.set_size_request(-1, max(host.text_height(b.text, b.size, b), host.px(b.min_height_mm)))

    fit()
    overlay = Gtk.Overlay(child=tv)
    overlay.add_overlay(hint)
    _add_grip(overlay, tv, b, host, "min_height_mm", 0)

    def changed(buffer: Gtk.TextBuffer) -> None:
        b.text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        box_format()  # newly typed letters take the paragraph's style
        b.runs = read_runs()
        hint.set_visible(not b.text)
        fit()
        host.ctx.changed(b, "text")

    buf.connect("changed", changed)
    buf.connect("mark-set", lambda _b, _it, mark: mark.get_name() in ("insert", "selection_bound") and host.format_moved())

    def refresh_format() -> None:
        box_format()
        run_format()
        fit()
        spacing()

    overlay.refresh_format = refresh_format  # type: ignore[attr-defined]
    keys = Gtk.EventControllerKey()

    def on_key(_c, keyval, _code, state) -> bool:
        if keyval == Gdk.KEY_BackSpace and not b.text:  # Backspace in an empty paragraph removes it
            host.remove_and_focus_previous(b)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            return list_enter()
        return False

    def list_enter() -> bool:
        """Enter in a bulleted or numbered line starts the next item; in an empty item it ends the list."""
        at = buf.get_iter_at_mark(buf.get_insert())
        level, kind, words = list_line(b.text, at.get_offset())
        if not kind:
            return False
        line = at.get_line()
        start = buf.get_iter_at_line(line)[1]
        end = start.copy()
        end.forward_to_line_end()
        buf.begin_user_action()
        if not words.strip():  # an empty item: no mark, the list ends here
            buf.delete(start, end)
        else:
            buf.insert_at_cursor("\n" + list_mark(level, kind))
            for n, old, mark in reversed(list_changes(b.text, "renumber")):
                it = buf.get_iter_at_line(n)[1]
                buf.delete(it, buf.get_iter_at_offset(it.get_offset() + old))
                buf.insert(buf.get_iter_at_line(n)[1], mark)
        buf.end_user_action()
        return True

    keys.connect("key-pressed", on_key)
    tv.add_controller(keys)
    # beside a picture, the paragraph is drawn wrapped until it is clicked
    stack = Gtk.Stack(vhomogeneous=False, hhomogeneous=False)
    stack.add_named(overlay, "edit")
    stack.primary = tv  # type: ignore[attr-defined]
    stack.refresh_format = refresh_format  # type: ignore[attr-defined]
    state: dict = {"wrapped": None, "text": b.text}

    def edit(offset: int) -> None:
        stack.set_visible_child_name("edit")
        if state.get("through"):
            host.see_through(True)
        buf.place_cursor(buf.get_iter_at_offset(offset))
        # the text box keeps the height it had while hidden until asked to measure again
        GLib.idle_add(lambda: (host.focus_in_place(tv), False)[1])
        GLib.timeout_add(80, lambda: (tv.queue_resize(), False)[1])

    flowed = FlowedText(edit)
    stack.add_named(flowed, "flow")

    def wrap(insets, free, top: float, limit: float | None = None) -> int | None:
        """`insets(y0, y1)` and `free(y0, y1)` (the gaps lines fill) in sheet pixels; `top` is where this paragraph starts. With a `limit` (the
        sheet's height), returns the character where the next sheet has to take over."""
        m = host.metrics
        local = lambda a, z: free(top + a, top + z)  # noqa: E731
        font = host.font_for(b, b.size)
        lines, height, cut = lay_out(b.text, font, b.runs, b.align, host.width_for(b), narrowest_px(host.px), local,
                                     line_h=_line_h(font) * b.line_spacing, limit=None if limit is None else limit - top)
        left, right = insets(top, top + height)
        if not (left or right) and cut is None:
            state["wrapped"] = None
            tv.set_left_margin(0)
            tv.set_right_margin(0)
            fit()
            stack.set_visible_child_name("edit")
            return None
        state["wrapped"], state["text"] = True, b.text
        flowed.show_lines(b.text, lines, max(height, host.px(b.min_height_mm)), b.color, b.align == "justify")
        # while typing, the text box keeps to one column clear of the obstacles; with text on both sides
        # there is no such column, so it takes the full width and the obstacles fade (`see_through`)
        # (mostly on both sides: the rounded tip of a picture at the margin doesn't count)
        narrowed = {line.y for line in lines if line.width < host.width_for(b) - 1}
        state["through"] = (len(lines) - len({line.y for line in lines})) * 2 > len(narrowed)
        if m.content_w - left - right < max(narrowest_px(host.px), m.content_w * 0.45):
            state["through"] = True  # a column that narrow is no place to type: full width, obstacles faded
        if state["through"]:
            left, right = 0, 0
        tv.set_left_margin(int(left))
        tv.set_right_margin(int(right))
        if state["through"]:
            fit()  # full width again: our own measured height holds
        else:
            tv.set_size_request(-1, -1)
        stack.set_visible_child_name("flow")
        return cut

    def continuation(free, offset: int, limit: float) -> tuple[Gtk.Widget, int | None]:
        """The rest of the paragraph on a following sheet: (widget, where to carry on again)."""
        rest = b.text[offset:]
        runs = [[max(0, s - offset), e_ - offset, style] for s, e_, style in b.runs if e_ > offset]
        part = FlowedText(lambda at: edit(offset + at))
        font = host.font_for(b, b.size)
        lines, height, cut = lay_out(rest, font, runs, b.align, host.width_for(b),
                                     narrowest_px(host.px), free, line_h=_line_h(font) * b.line_spacing, limit=limit)
        part.show_lines(rest, lines, height, b.color, b.align == "justify")
        return part, (offset + cut if cut else None)

    def spacing() -> None:
        """Room above and below the paragraph (Line and paragraph spacing)."""
        stack.set_margin_top(host.px(b.space_before_mm) if b.space_before_mm else 0)
        stack.set_margin_bottom(host.px(b.space_after_mm) if b.space_after_mm else 0)

    spacing()
    stack.continuation = continuation  # type: ignore[attr-defined]
    stack.edit = edit  # type: ignore[attr-defined]

    def left_the_box() -> None:
        pointer = tv.get_display().get_default_seat().get_pointer()
        if pointer is not None and pointer.get_modifier_state() & Gdk.ModifierType.BUTTON1_MASK:
            # still clicking elsewhere: rewrapping now would move the text under the pointer
            GLib.timeout_add(50, lambda: (left_the_box(), False)[1])
            return
        if state["wrapped"] and not (tv.get_state_flags() & Gtk.StateFlags.FOCUS_WITHIN):
            if state.get("through"):
                host.see_through(False)
            if b.text != state["text"]:
                host.reflow()  # the wrapping has to be worked out again
            else:
                stack.set_visible_child_name("flow")

    focus = Gtk.EventControllerFocus()
    # not at once: the click that took the focus away has to finish before text moves
    focus.connect("leave", lambda *_: GLib.timeout_add(250, lambda: (left_the_box(), False)[1]))
    tv.add_controller(focus)
    stack.wrap = wrap  # type: ignore[attr-defined]
    return stack


def _heading_view(b: HeaderBlock, host: PageHost) -> Gtk.Widget:
    e = _flat(b.text, None, _("Heading"), f"pg-h{b.level}", xalign=ALIGN_X.get(b.align, 0.0))

    def changed(text: str) -> None:
        b.text = text
        host.ctx.changed(b, "text")

    e.connect("changed", lambda w: changed(w.get_text()))

    def enter(_w) -> None:  # on to the block below, if there is one
        page, index = host.session.locate(b)
        below = host.session.doc.pages[page].blocks[index + 1:index + 2]
        if below and below[0].id in host.slots:
            host.slots[below[0].id].focus_primary()

    e.connect("activate", enter)
    e.line = 1.2  # headings print tighter than text
    default = host.metrics.font_pt * {1: 1.6, 2: 1.3, 3: 1.1}.get(b.level, 1.3)
    e.base_attrs = attributes(host.metrics, b.size_pt or default, font=b.font, bold=True, italic=b.italic,
                              underline=b.underline, color=b.color)
    e.set_attributes(e.base_attrs)
    def wrap(insets, free, top: float, limit: float | None = None) -> int | None:
        """Beside a picture: set it on both sides, as it prints (drawn that way until it is being typed in)."""
        font = host.font_for(b, "normal").copy()
        font.set_absolute_size(host.metrics.font_px(b.size_pt or default) * Pango.SCALE)
        font.set_weight(Pango.Weight.BOLD)
        local = lambda a, z: free(top + a, top + z)  # noqa: E731
        lines, height, _cut = lay_out(b.text, font, [], b.align, host.width_for(b), narrowest_px(host.px), local,
                                      line_h=font.get_size() / Pango.SCALE * 1.2)
        e.flow = (lines, height) if any(insets(top, top + height)) else None
        e.queue_resize()
        e.queue_draw()
        return None

    e.wrap = wrap  # type: ignore[attr-defined]
    e.primary = e  # type: ignore[attr-defined]
    return e


# ------------------------------------------------------------------ field


def _field_view(b: FieldBlock, host: PageHost) -> Gtk.Widget:
    ctx = host.ctx
    row = Gtk.Box(spacing=host.px(2))
    row.add_css_class("pg-field-row")
    row.set_size_request(-1, host.px(6.7))  # the printed row: 6.5 mm and its dotted rule, text sitting at the bottom
    label = _flat(b.label, None, _("Label"), "pg-field-label")
    label.set_hexpand(False)
    label.wraps = False  # printed labels stay on one line
    label.set_width_chars(1)
    label.set_max_width_chars(1)
    label.connect("changed", lambda w: (setattr(b, "label", w.get_text()), w.queue_resize(),
                                         ctx.changed(b, "label")))
    row.append(label)

    for widget in value_widgets(b, host):
        row.append(widget)
    row.primary = label  # type: ignore[attr-defined]
    child = row.get_first_child()
    while child is not None:
        child.set_valign(Gtk.Align.END)
        child = child.get_next_sibling()
    return row


# ------------------------------------------------------------------ signature and spacer


def _sign_pad(b: SignatureBlock, i: int, host: PageHost) -> Gtk.Widget:
    """The space above a signature line: click it to place a signature there."""
    pad = Gtk.MenuButton(tooltip_text=_("Click to sign"))
    pad.add_css_class("pg-sign-pad")
    pad.update_property([Gtk.AccessibleProperty.LABEL], [_("Sign for {value}").format(value=b.labels[i])])
    height = host.px(16)
    if b.drawing(i) is not None:  # drawn into the line by an earlier version
        pad.set_child(preview(b.drawing(i), host.px(40), height))
    else:
        hint = Gtk.Label(label=_("Click to sign"), valign=Gtk.Align.CENTER)
        hint.add_css_class("pg-sign-hint")
        pad.set_child(hint)
    pad.set_size_request(-1, height)
    pop = Gtk.Popover()

    def show(p) -> None:
        def pick(data: bytes, mime: str) -> None:
            if b.drawing(i) is not None:
                b.set_drawing(i, None)
                host.ctx.changed(b, f"sign{i}")
            host.add_picture(data, mime, pad)

        p.set_child(signature_panel(host.app.library, pick, host, p.popdown, host.toast))

    pop.connect("show", show)
    pad.set_popover(pop)
    return pad


def _signature_view(b: SignatureBlock, host: PageHost) -> Gtk.Widget:
    row = Gtk.Box(spacing=int(host.px(8)), homogeneous=True, margin_top=host.px(8) - (0 if b.id in getattr(host, "held", {}) else host.px(2.4)),
                  margin_start=host.px(4), margin_end=host.px(4))  # each signer has 4 mm either side on paper
    first = None
    for i, label in enumerate(b.labels):
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col.append(_sign_pad(b, i, host))
        e = _flat(label, lambda v, i=i: (b.labels.__setitem__(i, v), host.ctx.changed(b, f"label{i}")), _("Signer"), "pg-signer", xalign=0.5)
        col.append(e)
        row.append(col)
        first = first or e
    row.primary = first  # type: ignore[attr-defined]
    return row


def _signature_tools(b: SignatureBlock, host: PageHost) -> list[Gtk.Widget]:
    def add() -> None:
        b.labels.append(_("Signature"))
        host.ctx.changed(b, "labels")
        host.refresh_block(b)

    def remove() -> None:
        if len(b.labels) > 1:
            b.labels.pop()
            b.drawings = b.drawings[:len(b.labels)]
            host.ctx.changed(b, "labels")
            host.refresh_block(b)

    return [_tool_button(_("Add signer"), "add", add), _tool_button(_("Remove last"), "close", remove)]


def _add_grip(over: Gtk.Overlay, widget: Gtk.Widget, b, host: PageHost, attr: str, least: float,
              shorter: int = 0) -> None:
    """A strip along the bottom of `over` to drag `widget` taller or shorter."""
    grip = Gtk.Box(valign=Gtk.Align.END, halign=Gtk.Align.END, margin_end=24)  # the middle is the "+" button's
    grip.add_css_class("pg-hgrip")
    grip.set_size_request(48, 6)
    grip.set_cursor_from_name("ns-resize")
    grip.set_tooltip_text(_("Drag to set the height"))
    over.add_overlay(grip)
    drag = Gtk.GestureDrag()
    state: dict = {}

    def begin(gesture, _x, _y) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        state.update(px=widget.get_height() + shorter, new=None)

    def update(_g, _dx, dy: float) -> None:
        state["new"] = max(least, round((state["px"] + dy) / host.px(100) * 100))
        widget.set_size_request(-1, max(1, host.px(state["new"]) - shorter))

    def end(*_a) -> None:
        if state.get("new") is not None:
            setattr(b, attr, float(state["new"]))
            host.ctx.changed(b, attr)
            host.reflow_soon()

    drag.connect("drag-begin", begin)
    drag.connect("drag-update", update)
    drag.connect("drag-end", end)
    grip.add_controller(drag)


def _spacer_view(b: SpacerBlock, host: PageHost) -> Gtk.Widget:
    box = Gtk.Box(halign=Gtk.Align.FILL, hexpand=True)
    box.add_css_class("pg-spacer")
    under = max(4, host.px(3.0) - 3)  # the page puts a gap under every block; print puts none under a space
    box.set_size_request(-1, max(1, host.px(b.height_mm) - under))
    lab = Gtk.MenuButton(hexpand=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, tooltip_text=_("Set the height"))
    lab.set_child(Gtk.Label(label=_("Space · {height_mm:g} mm").format(height_mm=b.height_mm)))
    lab.add_css_class("pg-spacer-label")
    lab.add_css_class("flat")
    pop = Gtk.Popover()
    line = Gtk.Box(spacing=6, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    value = Gtk.SpinButton.new_with_range(1, 500, 1)
    value.set_digits(1)
    value.set_value(b.height_mm)
    value.update_property([Gtk.AccessibleProperty.LABEL], [_("Height in millimetres")])

    def apply(*_a) -> None:
        value.update()  # what is typed but not yet entered
        pop.popdown()
        b.height_mm = value.get_value()
        host.ctx.changed(b, "h")
        GLib.idle_add(lambda: (host.refresh_block(b), host.reflow_soon(), False)[2])

    enter = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)  # the spin button keeps Enter
    enter.connect("key-pressed", lambda _c, k, *_: k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and (apply() or True))
    value.add_controller(enter)
    ok = Gtk.Button(label=_("Apply"))
    ok.connect("clicked", apply)
    for w in (value, Gtk.Label(label="mm"), ok):
        line.append(w)
    pop.set_child(line)
    lab.set_popover(pop)
    over = Gtk.Overlay(child=box)
    over.add_overlay(lab)  # over the space, so the label never makes it taller than it prints
    _add_grip(over, box, b, host, "height_mm", 1, under)
    over.primary = over  # type: ignore[attr-defined]
    over.beside_shapes = True  # type: ignore[attr-defined]  (in print a space runs under a shape)
    return over


def _spacer_tools(b: SpacerBlock, host: PageHost) -> list[Gtk.Widget]:
    return [spin(b.height_mm, 1, 200, 1, lambda v: (setattr(b, "height_mm", v), host.ctx.changed(b, "h"), host.refresh_block(b)))]


# ------------------------------------------------------------------ table


def _table_view(b: TableBlock, host: PageHost) -> Gtk.Widget:
    TableEditor.px_per_mm = host.px(100) / 100  # (before building: row heights are set as cells are made)
    TableEditor.room = host.width_for(b)
    te = TableEditor(b, host.ctx, page=True)
    te.primary = te.headers[0] if te.headers else te  # type: ignore[attr-defined]
    te.on_unsplit = host.reflow_soon
    host.tables[b.id] = te
    if b.id not in getattr(host, "held", {}) and hasattr(host, "place_freely"):
        te.extra_menu = [(_("Position freely"), "open_with", lambda: host.place_freely(b))]
    return te


def _table_tools(b: TableBlock, host: PageHost) -> list[Gtk.Widget]:
    te = host.tables.get(b.id)
    if te is None:
        return []

    def now() -> TableEditor:  # the page may have been rebuilt since these buttons were made
        return host.tables.get(b.id, te)

    def cur() -> int:
        return now()._current.col if now()._current is not None else 0

    def column_settings() -> None:
        now().show_column_settings(min(cur(), len(now().block.columns) - 1))

    def row_at() -> int | None:
        c = now()._current
        return c.row if c is not None and c.row is not None and c.row >= 0 else None

    def formula() -> None:
        cell = now()._current
        if isinstance(cell, CellEntry) and cell.row is not None:
            now().start_formula(cell)
        else:
            host.toast(_("Click in a cell first, then Insert function"))

    def large(label, ic, fn, tip=None):
        from ..ribbon import big_button
        return big_button(label, ic, fn, tip, large=True)

    merge = _tool_button(_("Merge cells"), "cell_merge", lambda: now().merge_selection(), _("Merge the selected cells (Shift+click to select)"))
    split = _tool_button(_("Split cell"), "splitscreen", lambda: now().split_cell(), _("Split the merged cell back into cells"))
    te.merge_button, te.split_button = merge, split
    te._update_merge_state()
    rows = lambda: len(now().block.rows)  # noqa: E731
    repeat = _tool_button(_("Repeat header"), "table_rows", lambda: now().toggle_repeat_header(),
                          _("Repeat the header row at the top of every printed page"))
    # Excel-like groups on the Table tab
    return [
        (_("Rows & columns"), [
            large(_("Insert row"), "add_row_below", lambda: now().insert_row(row_at() + 1 if row_at() is not None else rows()),
                  _("Insert a row below the current one")),
            _tool_button(_("Row above"), "add_row_above", lambda: now().insert_row(row_at() if row_at() is not None else 0)),
            _tool_button(_("Column left"), "add_column_left", lambda: now().insert_column(cur())),
            _tool_button(_("Column right"), "add_column_right", lambda: now().insert_column(cur() + 1)),
            _tool_button(_("Delete row"), "delete_sweep", lambda: row_at() is not None and now().delete_row(row_at())),
            _tool_button(_("Delete column"), "delete", lambda: len(now().block.columns) > 1 and now()._delete_col(cur())),
        ]),
        (_("Merge"), [merge, split]),
        (_("Formulas"), [
            large(_("AutoSum"), "functions", lambda: now().toggle_totals(), _("A total row under the table (Σ)")),
            _tool_button(_("Insert function"), "function", formula, _("Write a formula in the current cell (=)")),
        ]),
        (_("Number"), [large(_("Number format"), "percent", column_settings,
                          _("The column's type, decimals, default formula and total"))]),
        (_("Table"), [repeat, _labelled_spin(_("Rows in blank copy"), b.blank_rows, lambda v: (
            setattr(now().block, "blank_rows", int(v)), host.ctx.changed(now().block, "blank_rows")))]),
        (_("Data"), [large(_("Save as Excel"), "download", lambda: export_table(now(), now().block, host.ctx.locale, host.toast),
                        _("Save the table as an Excel (.xlsx) or CSV file"))]),
    ]


def _tool_button(label: str, ic: str, fn, tooltip: str | None = None) -> Gtk.Button:
    from ..ribbon import small_button

    return small_button(label, ic, fn, tooltip)


def _labelled_spin(label: str, value: float, on_change) -> Gtk.Widget:
    box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
    lbl = Gtk.Label(label=label)
    lbl.add_css_class("small")
    box.append(lbl)
    box.append(spin(value, 0, 40, 1, on_change))
    return box


register_page_view("text", _text_view)
register_page_view("header", _heading_view)
register_page_view("field", _field_view, field_tools)
register_page_view("signature", _signature_view, _signature_tools)
register_page_view("spacer", _spacer_view, _spacer_tools)
register_page_view("table", _table_view, _table_tools)
