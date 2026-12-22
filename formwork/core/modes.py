"""Output modes: blank (handwriting) vs filled (values + computed totals).

``resolve`` walks a document and asks each block for its display data in the mode,
producing a renderer-independent ResolvedDocument.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .formulas import FormulaEngine, SimpleEngine
from .localization import EN, Locale, locales
from .model import Block, Document, Layout
from .registry import Registry


@dataclass(frozen=True)
class Mode:
    name: str
    filled: bool


modes: Registry[Mode] = Registry("mode")
BLANK = modes.register("blank", Mode("blank", filled=False))
FILLED = modes.register("filled", Mode("filled", filled=True))


@dataclass
class ResolveContext:
    mode: Mode
    locale: Locale = EN
    engine: FormulaEngine = field(default_factory=SimpleEngine)

    @property
    def filled(self) -> bool:
        return self.mode.filled


@dataclass
class ResolvedBlock:
    block: Block
    data: dict[str, Any]


@dataclass
class ResolvedPage:
    blocks: list[ResolvedBlock]


@dataclass
class ResolvedDocument:
    document: Document
    mode: Mode
    locale: Locale
    pages: list[ResolvedPage]
    parts: dict = field(default_factory=dict)    # {shape id: [(sheet, top, height)]}, found while printing
    windows: dict = field(default_factory=dict)  # {block id: [(first row, end row, headings?)]} of a split table
    spots: dict = field(default_factory=dict)    # {block id: top mm} of blocks sharing a shape

    @property
    def layout(self) -> Layout:
        return self.document.layout


def resolve(
    doc: Document,
    mode: Mode | str = FILLED,
    engine: FormulaEngine | None = None,
    locale: Locale | None = None,
) -> ResolvedDocument:
    if isinstance(mode, str):
        mode = modes[mode]
    loc = locale or locales.get(doc.locale) or EN
    ctx = ResolveContext(mode, loc, engine or SimpleEngine())
    pages = [ResolvedPage([ResolvedBlock(b, b.resolve(ctx)) for b in p.blocks]) for p in doc.pages]
    return ResolvedDocument(doc, mode, loc, pages)
