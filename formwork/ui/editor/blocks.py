"""Block editors and the "add block" catalogue. Register your own with register_block_spec()."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ...core.blocks import FieldBlock, HeaderBlock, ShapeBlock, SignatureBlock, SpacerBlock, TableBlock, TextBlock
from ...core.exact import ExactBlock
from ...core.model import Block, UnknownBlock
from ...core.registry import Registry
from .widgets import EditorContext
from ..selectable import selectable
from ...i18n import _

EditorFactory = Callable[[Block, EditorContext], Gtk.Widget]


@dataclass
class BlockSpec:
    type: str
    label: str
    icon: str
    create: Callable[[], Block]
    editor: EditorFactory | None = None  # only for types with no page view
    insertable: bool = True  # offered in the "add block" bar


block_specs: Registry[BlockSpec] = Registry("block editor")


def register_block_spec(spec: BlockSpec) -> BlockSpec:
    return block_specs.register(spec.type, spec)


def _unknown_editor(b: Block, ctx: EditorContext) -> Gtk.Widget:
    lbl = selectable(Gtk.Label(label=_("“{type}” blocks aren't supported by this version. The data is kept and will print as nothing.").format(type=b.type),
                    xalign=0, wrap=True))
    lbl.add_css_class("dim")
    return lbl


# ------------------------------------------------------------------ catalogue
# Built-in types are edited on the page (ui/page/views.py); `editor` is for types that have no page view.

for _spec in (
    BlockSpec("header", _("Heading"), "title", lambda: HeaderBlock(text=_("Heading"))),
    BlockSpec("text", _("Text"), "text_fields", lambda: TextBlock(text="")),
    BlockSpec("field", _("Field"), "edit", lambda: FieldBlock(label=_("Label"))),
    BlockSpec("table", _("Table"), "table_chart", lambda: _new_table()),
    # no longer offered: a block of one's own does the job. Kept so documents that have one still open and print.
    BlockSpec("signature", _("Signature line"), "horizontal_rule", lambda: SignatureBlock(), insertable=False),
    BlockSpec("spacer", _("Spacer"), "space_bar", lambda: SpacerBlock()),
    BlockSpec("shape", _("Shape"), "crop_square", lambda: ShapeBlock(), insertable=False),
    BlockSpec("exact", _("Exact copy"), "document_scanner", lambda: ExactBlock(), insertable=False),
):
    register_block_spec(_spec)


def _new_table() -> TableBlock:
    from ...core.blocks import Column

    t = TableBlock(columns=[Column(_("Item")), Column(_("Value"), "number")])
    for _i in range(2):
        t.add_row()
    return t


def build_editor(block: Block, ctx: EditorContext) -> Gtk.Widget:
    spec = block_specs.get(block.type)
    if spec is None or spec.editor is None or isinstance(block, UnknownBlock):
        return _unknown_editor(block, ctx)
    return spec.editor(block, ctx)


def spec_for(block: Block) -> tuple[str, str]:
    """(label, icon) for the card header."""
    spec = block_specs.get(block.type)
    return (spec.label, spec.icon) if spec else (block.type, "widgets")
