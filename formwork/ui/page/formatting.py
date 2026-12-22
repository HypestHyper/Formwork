"""What the formatting bar can do to the thing being edited.

Each block type that holds text registers a *target*: what it supports, what is currently set, and how to
change it. The bar knows nothing about blocks; a new block type gets formatting by registering one here.
"""

from __future__ import annotations

from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango  # noqa: E402

from ...core.blocks import HeaderBlock, TextBlock
from ...core.model import Block
from ...core.registry import Registry
from ...core.richtext import apply_changes, covered, is_list_line, list_changes, safe_color, toggle_words
from ...i18n import _

EMPHASIS = {"bold": "b", "italic": "i", "underline": "u"}
STYLES = (("text", _("Normal text")), ("h1", _("Heading 1")), ("h2", _("Heading 2")), ("h3", _("Heading 3")))
PANGO_FAMILY = {"sans": "sans-serif", "serif": "serif", "mono": "monospace"}


class Target:
    supports: frozenset[str] = frozenset()

    def value(self, key: str) -> Any: ...
    def apply(self, key: str, value: Any) -> None: ...


targets: Registry[Callable[[Block, Any], "Target | None"]] = Registry("format target")


def register_format_target(block_type: str, factory) -> None:
    targets.register(block_type, factory, replace=True)


def target_for(block: Block | None, host) -> Target | None:
    factory = targets.get(block.type) if block is not None else None
    return factory(block, host) if factory else None


def attributes(host_metrics, size_pt: float, *, font: str = "", bold: bool = False, italic: bool = False,
               underline: bool = False, color: str = "") -> Pango.AttrList:
    """Pango attributes for a one-line box on the page."""
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_size_new_absolute(max(1, round(host_metrics.font_px(size_pt) * Pango.SCALE))))
    if font:
        attrs.insert(Pango.attr_family_new(PANGO_FAMILY.get(font, font)))
    if bold:
        attrs.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
    if italic:
        attrs.insert(Pango.attr_style_new(Pango.Style.ITALIC))
    if underline:
        attrs.insert(Pango.attr_underline_new(Pango.Underline.SINGLE))
    if safe_color(color):
        attrs.insert(Pango.attr_foreground_new(*(int(color[i:i + 2], 16) * 257 for i in (1, 3, 5))))
    return attrs


def switch_style(block: Block, host, style: str) -> None:
    """Paragraph <-> heading, keeping the words and the look that both kinds share."""
    if (style == "text" and isinstance(block, TextBlock)) or (isinstance(block, HeaderBlock) and style == f"h{block.level}"):
        return
    shared = {k: getattr(block, k) for k in ("text", "align", "font", "size_pt", "italic", "underline", "color")}
    new = TextBlock(**shared) if style == "text" else HeaderBlock(level=int(style[1]), **shared)
    new.id = block.id
    host.session.replace_block(block, new)


class _TextTarget(Target):
    supports = frozenset({"style", "font", "size_pt", "bold", "italic", "underline", "color", "align", "list", "indent",
                          "line_spacing", "space_before_mm", "space_after_mm"})

    def __init__(self, block: TextBlock, host) -> None:
        self.block, self.host = block, host

    def _view(self) -> Gtk.Widget | None:
        slot = self.host.slots.get(self.block.id)
        return slot.view if slot is not None else None

    def _selection(self) -> tuple[int, int] | None:
        view = self._view()
        if view is None:
            return None
        bounds = view.primary.get_buffer().get_selection_bounds()
        return (bounds[0].get_offset(), bounds[1].get_offset()) if bounds else None

    def cursor(self) -> int:
        view = self._view()
        if view is None:
            return 0
        buf = view.primary.get_buffer()
        return buf.get_iter_at_mark(buf.get_insert()).get_offset()

    def in_list(self) -> bool:
        return is_list_line(self.block.text, self.cursor())

    def value(self, key: str) -> Any:
        b = self.block
        if key == "style":
            return "text"
        if key in EMPHASIS:
            sel = self._selection()
            if sel:
                return getattr(b, key) or covered(b.runs, *sel, EMPHASIS[key])
            return getattr(b, key) or covered(b.runs, 0, len(b.text), EMPHASIS[key]) and bool(b.text)
        return getattr(b, key)

    def apply(self, key: str, value: Any) -> None:
        b = self.block
        if key == "style":
            switch_style(b, self.host, value)
            return
        if key in ("list", "indent"):
            start, end = self._selection() or (self.cursor(),) * 2
            changes = (list_changes(b.text, "toggle", value, start=start, end=end) if key == "list"
                       else list_changes(b.text, "indent", start=start, end=end, step=value))
            view = self._view()
            if view is None or not hasattr(view, "primary"):
                b.text, b.runs = apply_changes(b.text, b.runs, changes)
                self.host.ctx.changed(b, "text")
                self.host.refresh_block(b)
                return
            # in the text itself, so the cursor and selection stay where they were
            buf = view.primary.get_buffer()
            buf.begin_user_action()
            for line, old, mark in reversed(changes):
                at = buf.get_iter_at_line(line)[1]
                if old:
                    buf.delete(at, buf.get_iter_at_offset(at.get_offset() + old))
                    at = buf.get_iter_at_line(line)[1]
                if mark:
                    buf.insert(at, mark)
            buf.end_user_action()
            return
        sel = self._selection() if key in EMPHASIS else None
        if sel:  # just the selected words
            b.runs, whole = toggle_words(b.runs, getattr(b, key), *sel, EMPHASIS[key], len(b.text))
            setattr(b, key, whole)
        else:
            if key in EMPHASIS and not value:  # off for the whole box, including stretches inside it
                b.runs = [r for r in b.runs if r[2] != EMPHASIS[key]]
            setattr(b, key, value)
        self.host.ctx.changed(b, f"format:{key}")
        view = self._view()
        if key == "align" or view is None:
            self.host.refresh_block(b)
        else:
            view.refresh_format()  # in place, so the selection stays


class _HeadingTarget(Target):
    supports = frozenset({"style", "font", "size_pt", "italic", "underline", "color", "align"})

    def __init__(self, block: HeaderBlock, host) -> None:
        self.block, self.host = block, host

    def value(self, key: str) -> Any:
        return f"h{self.block.level}" if key == "style" else getattr(self.block, key, False)

    def apply(self, key: str, value: Any) -> None:
        if key == "style":
            switch_style(self.block, self.host, value)
            return
        setattr(self.block, key, value)
        self.host.ctx.changed(self.block, f"format:{key}")
        self.host.refresh_block(self.block)


register_format_target("text", _TextTarget)
register_format_target("header", _HeadingTarget)
