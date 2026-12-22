"""Picture or scan -> editable Document."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..core.registry import Registry
from ..core.model import Document, Layout, Page
from ..ocr.backend import OcrBackend, OcrError
from ..ocr import language
from . import lines, tables
from .exact import build_exact
from .image import load_bitmap, mask_lines
from .layout import build_layout
from ..i18n import _


@dataclass
class ImportResult:
    document: Document
    notes: list[str] = field(default_factory=list)
    text: str = ""            # everything that was read, for the search index
    tables: int = 0
    words: int = 0


def _page_setup(width: int, height: int) -> tuple[str, str, tuple[float, float]]:
    """(paper, orientation, (width_mm, height_mm)) closest to the picture's proportions."""
    landscape = width > height
    ratio = max(width, height) / min(width, height)
    paper, mm = ("A4", (210.0, 297.0)) if abs(ratio - 1.414) <= abs(ratio - 1.294) else ("Letter", (215.9, 279.4))
    if landscape:
        mm = (mm[1], mm[0])
    return paper, "landscape" if landscape else "portrait", mm


def _title(block) -> str:
    """A centred line near the top of the page, else the largest one there."""
    top = [i for i in block.items if i["kind"] == "text" and i["y"] < block.height_mm * 0.3 and len(i["text"]) > 8]
    mid = block.width_mm / 2
    off = lambda i: abs(i["x"] + i["w"] / 2 - mid)  # noqa: E731
    centred = sorted((i for i in top if off(i) < 0.05 * block.width_mm and i["w"] < 0.7 * block.width_mm), key=off)
    best = centred or sorted(top, key=lambda i: (-i["size"], -len(i["text"])))
    return best[0]["text"] if best else ""


@dataclass
class _Page:
    """What was read off the picture, for an import style to turn into a document."""

    bitmap: object
    words: list
    grids: list
    horizontal: list
    name: str


@dataclass(frozen=True)
class ImportStyle:
    """A way a picture of a form comes in. Register one and the import question offers it."""

    label: str
    says: str
    build: Callable  # (page, locale, notes: list to add to) -> Document


def _exact(page: _Page, locale: str, notes: list[str]) -> Document:
    # A4 or Letter paper, whichever the picture fits better; the picture is scaled onto it without stretching
    bitmap = page.bitmap
    paper, orientation, page_mm = _page_setup(bitmap.width, bitmap.height)
    if paper == "Letter" and bitmap.height / bitmap.width < 297 / 210:
        paper, page_mm = "A4", (210.0, 297.0) if orientation == "portrait" else (297.0, 210.0)
    block = build_exact(bitmap, page.words, page.grids, page_mm, notes)
    title = _title(block) or page.name
    doc = Document(title=title[:80], locale=locale, pages=[Page([block] if block.items else [])])
    doc.layout = Layout(page_size=paper, orientation=orientation)  # the exact sheet itself prints edge to edge
    return doc


def _flowing(page: _Page, locale: str, notes: list[str]) -> Document:
    bitmap = page.bitmap
    paper, orientation, page_mm = _page_setup(bitmap.width, bitmap.height)
    layout = build_layout(page.words, page.grids, page.horizontal, bitmap.width, bitmap.height, page_mm, page.name)
    doc = Document(title=layout.title[:80] or page.name, locale=locale, pages=[Page(layout.blocks)])
    doc.layout = Layout(page_size=paper, orientation=orientation)
    notes += layout.notes
    return doc


import_styles: Registry[ImportStyle] = Registry("import style")
import_styles.register("flow", ImportStyle(_("Flowing document"), _("makes headings and paragraphs that move as you edit."), _flowing))
import_styles.register("exact", ImportStyle(_("Exact copy"), _("keeps every line, field and table where it is on the picture."), _exact))


def import_form(
    data: bytes,
    mime: str,
    backend: OcrBackend,
    langs: str = "ron+eng",
    locale: str = "en",
    name: str = _("Imported form"),
    progress: Callable[[str], None] | None = None,
    style: str = "exact",
    narrow: bool = True,
) -> ImportResult:
    """`style`: "exact" keeps everything where it is on the picture; "flow" makes an ordinary document
    with headings, paragraphs and fields that move as you edit."""
    say = progress or (lambda _m: None)
    if not backend.available():
        raise OcrError(_("Tesseract isn't installed. Install the `tesseract` package to read pictures."))
    langs = backend.pick_languages(langs)
    say(_("Preparing the picture"))
    bitmap = load_bitmap(data, mime)
    say(_("Looking for tables and lines"))
    h, v = lines.horizontal(bitmap), lines.vertical(bitmap)
    grids = tables.find_tables(h, v)
    say(_("Reading the text"))
    clean = mask_lines(bitmap, list(lines.line_rects(h, v)))
    words = backend.recognize_words(clean, langs)
    allowed = langs.split("+")
    found = allowed[0] if len(allowed) == 1 else language.detect([w.text for w in words], allowed)
    # "auto": with several languages allowed, find out which one this is and read again with just that
    if narrow and found and len(allowed) > 1:
        closer = language.narrowed(found, allowed)
        if closer != langs:
            say(_("Reading it again in the right language"))
            words, langs = backend.recognize_words(clean, closer), closer
    if found == "ron":
        locale = "ro"
    say(_("Building the document"))
    notes: list[str] = []
    doc = import_styles[style].build(_Page(bitmap, words, grids, h, name), locale, notes)
    if found:
        if found in language.SPELLING:
            doc.meta["spelling"] = language.SPELLING[found]
    if abs(bitmap.skew_deg) >= 0.5:
        notes.append(_("The photo was tilted, so it was levelled by {value:.1f}°.").format(value=abs(bitmap.skew_deg)))
    if not words:
        notes.append(_("No text was found. Is the picture sharp and the right way up?"))
    text = " ".join(w.text for w in sorted(words, key=lambda w: (w.block, w.par, w.line, w.x)))
    return ImportResult(doc, notes, text, len(grids), len(words))
