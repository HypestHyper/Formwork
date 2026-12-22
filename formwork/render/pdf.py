"""HTML -> PDF with WeasyPrint (imported lazily so the rest of the app works without it)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, Sequence

from ..core.pages import STACK_GAP, box_of, contents, held, obstacles
from ..core.formulas import FormulaEngine
from ..core.storage import Storage
from ..core.model import Document, Letterhead
from ..core.modes import Mode, resolve
from ..core.wrap import MIN_LINE, gaps
from .css import effective_margins, needs_page_count, page_dims_mm
from .html import flows, lines_html, measure_html, pieces, render_html, sheet_blocked, sheet_floor
from .options import ExportOptions


class PdfRenderer(Protocol):
    def render(self, html: str, pages: Sequence[int] | None = None, forms: bool = False) -> bytes: ...
    def page_count(self, html: str) -> int: ...
    def anchors(self, html: str) -> tuple[int, dict[str, tuple[int, float]]]: ...  # (sheets, id -> (sheet index, mm down))
    def join(self, htmls: Sequence[str]) -> bytes: ...  # one PDF, each part numbered from its own first sheet


class WeasyPrintRenderer:
    @staticmethod
    def _document(html: str):
        from weasyprint import HTML, URLFetcher  # lazy: heavy import, optional dependency

        class EmbeddedOnly(URLFetcher):
            """Documents and pictures get shared: nothing may be read from disk or the network while printing."""

            def fetch(self, url, headers=None):
                if not url.startswith("data:"):
                    raise ValueError(f"not embedded: {url[:80]}")
                return super().fetch(url, headers)

        return HTML(string=html, url_fetcher=EmbeddedOnly())

    def render(self, html: str, pages: Sequence[int] | None = None, forms: bool = False) -> bytes:
        """`pages` keeps only those sheets (1 = the first), numbered as they were; `forms` makes a PDF
        that can be filled in on a computer."""
        document = self._document(html)
        extra = {"pdf_forms": True} if forms else {}
        if pages is None:
            return document.write_pdf(**extra)
        laid_out = document.render(**extra)
        chosen = [page for n, page in enumerate(laid_out.pages, 1) if n in pages]
        if not chosen:
            raise ValueError("no pages are selected")
        return laid_out.copy(chosen).write_pdf(**extra)

    def join(self, htmls: Sequence[str]) -> bytes:
        laid = [self._document(html).render() for html in htmls]
        return laid[0].copy([page for document in laid for page in document.pages]).write_pdf()

    def page_count(self, html: str) -> int:
        return len(self._document(html).render().pages)

    def anchors(self, html: str) -> tuple[int, dict[str, tuple[int, float]]]:
        pages = self._document(html).render().pages
        found: dict[str, tuple[int, float]] = {}
        for i, page in enumerate(pages):
            for name, at in page.anchors.items():
                found.setdefault(name, (i, at[1] * 25.4 / 96))
        return len(pages), found


def _lines(block, sheet: int, down: float, resolved, letterhead, limit: float | None = None,
           inside: float | None = None):
    """Lay out a paragraph that starts `down` mm into a sheet's text area. Returns (lines, height in px,
    cut, whether anything on the sheet is beside it)."""
    import gi

    gi.require_version("Pango", "1.0")
    from gi.repository import Pango

    from .linebreak import lay_out

    layout = resolved.layout
    _top, right, _bottom, left = effective_margins(layout, letterhead, sheet)
    px = 96 / 25.4  # CSS pixels per mm, the units the PDF is laid out in
    base = letterhead.font_size_pt if letterhead else 10.5
    heading = block.type == "header"
    scale = {1: 1.6, 2: 1.3, 3: 1.1}.get(block.level, 1.3) if heading else {"small": 0.82, "large": 1.2}.get(block.size, 1.0)
    size = (block.size_pt or base * scale) * 96 / 72
    font = Pango.FontDescription()
    family = block.font or (letterhead.font_family if letterhead else "sans-serif")
    font.set_family(family.split(",")[0].strip().strip('"'))
    font.set_absolute_size(size * Pango.SCALE)
    if heading or block.bold:
        font.set_weight(Pango.Weight.BOLD)
    if getattr(block, "italic", False):
        font.set_style(Pango.Style.ITALIC)
    taken = sheet_blocked(layout, letterhead, obstacles(layout.pages, resolved.document.pictures, resolved.parts), sheet)
    width = page_dims_mm(layout)[0] - left - right

    if inside is not None:  # in a shape of its own: its width, nothing to go around
        taken, width = [], inside

    def free(a: float, b: float) -> list[tuple[float, float]]:
        return [(x1 * px, x2 * px) for x1, x2 in gaps(taken, width, down + a / px, down + b / px)]

    lines, height, cut = lay_out(block.text, font, getattr(block, "runs", []), block.align, width * px, MIN_LINE * px,
                                 free, line_h=size * (1.2 if heading else 1.35), limit=limit)
    beside = any(a < down + height / px and b > down for a, b, _x1, _x2 in taken)
    return lines, height, cut, beside


def _cut(block, sheet: int, down: float, resolved, letterhead, spare: float = 0.0) -> int | None:
    """Where a paragraph starting `down` mm into a sheet's text area has to carry on to the next sheet."""
    layout = resolved.layout
    top, _right, bottom, _left = effective_margins(layout, letterhead, sheet)
    floor = sheet_floor(layout, letterhead, obstacles(layout.pages, resolved.document.pictures, resolved.parts), sheet)
    reach = page_dims_mm(layout)[1] - top - bottom - 1 if floor is None else floor
    cut = _lines(block, sheet, down, resolved, letterhead, (reach - down - spare) * 96 / 25.4)[2]
    return cut if cut and cut < len(block.text) else None


def _carry_text(resolved, letterhead, rb, n: int, y: float, pad: float, width: float, frame: dict) -> None:
    """A paragraph in a shape that runs past its sheet carries on at the top of the following ones."""
    layout, block = resolved.layout, rb.block
    px, page_h = 96 / 25.4, page_dims_mm(layout)[1]
    parts, cuts, offset, sheet, top = [], [], 0, n, y
    rest = block
    while len(parts) < 100:
        room = page_h - effective_margins(layout, letterhead, sheet)[2] - (top + pad)
        lines, height, cut, _beside = _lines(rest, sheet, 0.0, resolved, letterhead, max(1.0, room) * px, width)
        if cut is not None and not lines:  # not even a line: take what one would need
            lines, height, cut, _beside = _lines(rest, sheet, 0.0, resolved, letterhead, 12 * px, width)
        parts.append((sheet, top, height / px + 2 * pad))
        if cut is None or cut <= 0:
            break
        offset += cut
        cuts.append(offset)
        rest = pieces(rb, cuts)[len(cuts)].block
        sheet += 1
        top = effective_margins(layout, letterhead, sheet)[0] - pad
    resolved.parts[frame["id"]] = parts
    resolved.windows[block.id] = [("text", cuts, k) for k in range(len(parts))]


def place_held(resolved, letterhead, load, renderer: PdfRenderer) -> None:
    """Where each block that sits in a shape comes out: a table taller than the rest of its sheet carries on,
    row by row, at the top of the following ones."""
    layout = resolved.layout
    in_shapes = held(layout)
    page_h = page_dims_mm(layout)[1]
    every = {rb.block.id: rb for page in resolved.pages for rb in page.blocks}
    stacked: set = set()
    for _n, frame in in_shapes.values():
        ids = [i for i in contents(frame) if i in every]
        if len(ids) < 2 or frame["id"] in resolved.parts:
            continue
        n = in_shapes[ids[0]][0]
        x, y, w, h = box_of(frame["points"])
        pad, down = frame["pad_in"], 0.0
        for ident in ids:
            _pages, at = renderer.anchors(measure_html(resolved, every[ident], letterhead, load, max(10.0, w - 2 * pad)))
            resolved.spots[ident] = y + down
            down += at["end"][1] + STACK_GAP
        resolved.parts[frame["id"]] = [(n, y, max(h, down - STACK_GAP + 2 * pad))]
        stacked.update(ids)
    for page in resolved.pages:
        for rb in page.blocks:
            if rb.block.id not in in_shapes or rb.block.id in stacked:
                continue
            n, frame = in_shapes[rb.block.id]
            x, y, w, h = box_of(frame["points"])
            pad = frame["pad_in"]
            _pages, at = renderer.anchors(measure_html(resolved, rb, letterhead, load, max(10.0, w - 2 * pad)))
            end = at["end"][1]
            ident = rb.block.id
            if rb.block.type == "text" and end + y + pad > page_h - effective_margins(layout, letterhead, n)[2] + 0.5:
                _carry_text(resolved, letterhead, rb, n, y, pad, max(10.0, w - 2 * pad), frame)
                continue
            rows = [at[k][1] for k in (f"r-{ident}-{r}" for r in range(len(rb.data.get("cells", [])))) if k in at]
            if f"r-{ident}-foot" in at:
                rows.append(at[f"r-{ident}-foot"][1])
            if not rows:
                resolved.parts[frame["id"]] = [(n, y, max(h, end + 2 * pad))]
                continue
            spans = rb.data.get("spans", [])
            inside = {r for s in spans if s["r"] >= 0 for r in range(s["r"] + 1, s["r"] + s["rows"])}
            sizes = [b - a for a, b in zip(rows, [*rows[1:], end])]
            parts, windows, start, sheet, top = [], [], 0, n, y
            head, headed = rows[0], True
            while True:
                bottom = effective_margins(layout, letterhead, sheet)[2]
                room, used, stop = page_h - bottom - (top + pad), head if headed else 0.0, start
                while stop < len(sizes) and used + sizes[stop] <= room + 0.5:
                    used += sizes[stop]
                    stop += 1
                while stop in inside and stop > start:  # a merged cell is never cut
                    stop -= 1
                    used -= sizes[stop]
                if stop <= start and start < len(sizes):  # not even one row: take one, so it always ends
                    stop = start + 1
                    while stop in inside:
                        stop += 1
                    used = (head if headed else 0.0) + sum(sizes[start:stop])
                parts.append((sheet, top, used + 2 * pad))
                windows.append((start, stop if stop < len(sizes) else len(rb.data["cells"]) + 1, headed))
                if stop >= len(sizes):
                    break
                start, sheet, headed = stop, sheet + 1, rb.block.repeat_header
                top = effective_margins(layout, letterhead, sheet)[0] - pad
            resolved.parts[frame["id"]] = parts
            resolved.windows[ident] = windows


def _flowed(resolved, letterhead, load, renderer: PdfRenderer, forms: bool = False) -> str:
    """HTML with text kept around pictures and inside drawn shapes. Which blocks start a sheet depends on
    the flowing, and the flowing on which sheet a block is on, so lay out until it settles."""
    starts: list[str] = []
    set_lines: dict[str, str] = {}
    splits: dict[str, list[int]] = {}
    spare: dict[tuple[str, int], float] = {}  # room left unused where the PDF fitted less than we measured
    count = None
    layout = resolved.layout
    top = effective_margins(layout, letterhead)[0]
    shown = [p for p in resolved.document.pictures if resolved.mode.filled or not p["filled_only"]]
    in_shapes = held(layout)
    resolved_blocks = [rb for page in resolved.pages for rb in page.blocks if rb.block.id not in in_shapes]
    for _ in range(30):
        html = render_html(resolved, letterhead=letterhead, load_asset=load, sheet_count=count, starts=starts,
                           set_lines=set_lines, splits=splits, fillable=forms)
        sheets, where = renderer.anchors(html)
        pictures = obstacles(layout.pages, shown, resolved.parts)
        new, setting, last, split = list(starts), {}, None, False
        for original in resolved_blocks:
            for part in pieces(original, splits.get(original.block.id, [])):
                block = part.block
                at, end = where.get(f"b-{block.id}"), where.get(f"e-{block.id}")
                if at is None:
                    continue
                top = effective_margins(layout, letterhead, at[0] + 1)[0]
                floor = sheet_floor(layout, letterhead, pictures, at[0] + 1)
                # over the edge of the sheet, or past where its shape ends (4 mm is the gap under a block)
                spills = end is not None and (end[0] > at[0] or floor is not None and end[1] - top > floor + 4)
                begins = last is None or at[0] > last
                # a paragraph beside something is set line by line, which can't break by itself: never let it be
                # taller than its sheet (it would jump to the next one whole), and count it as spilling
                laid = None
                if block.type in ("text", "header"):
                    lines, height, _c, beside = _lines(block, at[0] + 1, at[1] - top, resolved, letterhead)
                    if beside:
                        reach = page_dims_mm(layout)[1] - top - effective_margins(layout, letterhead, at[0] + 1)[2] - 1
                        room = max(0.0, (reach if floor is None else floor) - (at[1] - top)) * 96 / 25.4
                        spills = spills or height > room + 0.5
                        laid = lines_html(block, lines, min(height, room))
                # a block that landed on a new sheet, or would be split, starts one...
                if last is not None and block.id not in new and (at[0] > last or spills and not begins):
                    new.append(block.id)
                # ...and a paragraph longer than the room on its sheet is cut and carried on
                elif spills and block.type == "text" and (begins or block.id in new) and not split:
                    base, _, piece = block.id.partition("~")
                    k = int(piece or 0)
                    done = splits.get(base, [])
                    if len(done) > k:  # cut already, and it still runs over: cut a line earlier
                        spare[(base, k)] = spare.get((base, k), 0.0) + 5.0
                        splits[base] = done[:k]
                        new = [s for s in new if not (s.startswith(f"{base}~") and int(s.rsplit("~", 1)[1]) > k)]
                        split = True
                    else:
                        # this cut, and at once those of the sheets that follow, each starting at its top
                        offset, rest, down, sheet, index = (done[k - 1] if k else 0), block, at[1] - top, at[0] + 1, k
                        cuts = list(done)
                        while len(cuts) < 200:
                            cut = _cut(rest, sheet, down, resolved, letterhead, spare.get((base, index), 0.0))
                            if not cut:
                                break
                            offset += cut
                            cuts.append(offset)
                            index, sheet, down = index + 1, sheet + 1, 0.0
                            new.append(f"{base}~{index}")
                            rest = pieces(original, cuts)[index].block
                        if len(cuts) > len(done):
                            splits[base] = cuts
                            split = True
                last = end[0] if end is not None else at[0]
                if laid is not None:
                    setting[block.id] = laid
        if new == starts and setting == set_lines and count == sheets and not split:
            break
        starts, set_lines, count = new, setting, sheets
    return html


def render_pdf(
    doc: Document,
    mode: Mode | str = "filled",
    *,
    library: Storage | None = None,
    letterhead: Letterhead | None = None,
    engine: FormulaEngine | None = None,
    renderer: PdfRenderer | None = None,
    out: str | Path | None = None,
    options: ExportOptions | None = None,
) -> bytes:
    """Render `doc` to PDF bytes (and write to `out` if given).

    The letterhead is `letterhead` if passed, else looked up from `doc.letterhead_id` in `library`.
    `options` leaves things out for this export only.
    """
    if letterhead is None and library is not None and doc.letterhead_id:
        try:
            letterhead = library.load_letterhead(doc.letterhead_id)
        except KeyError:
            letterhead = None
    if options is not None:
        doc, letterhead = options.apply(doc, letterhead)
    renderer = renderer or WeasyPrintRenderer()
    resolved = resolve(doc, mode, engine)
    load = library.get_asset if library else None
    shown = [p for p in doc.pictures if resolved.mode.filled or not p["filled_only"]]
    forms = bool(options and options.fillable)
    if held(doc.layout):
        place_held(resolved, letterhead, load, renderer)
    html = render_html(resolved, letterhead=letterhead, load_asset=load, fillable=forms)
    if flows(doc.layout, obstacles(doc.layout.pages, shown)) or held(doc.layout):
        html = _flowed(resolved, letterhead, load, renderer, forms)
    elif needs_page_count(letterhead, doc.pictures, doc.layout):
        count = None
        for _ in range(3):  # margins of single pages can change how many there are
            sheets = renderer.page_count(html)
            if sheets == count:
                break
            count = sheets
            html = render_html(resolved, letterhead=letterhead, load_asset=load, sheet_count=count, fillable=forms)
    data = renderer.render(html, options.pages if options else None, forms)
    if out is not None:
        Path(out).write_bytes(data)
    return data


def render_many(docs: list[Document], mode: str = "filled", *, library: Storage | None = None,
                renderer: PdfRenderer | None = None) -> bytes:
    """Several documents as one PDF, each numbered from its own first page."""
    renderer = renderer or WeasyPrintRenderer()
    if not docs:
        raise ValueError("there is nothing to print")
    htmls: list[str] = []

    class Collect:
        """Lays out like the real renderer, but keeps each finished page source instead of printing it."""
        page_count, anchors = renderer.page_count, renderer.anchors

        def render(self, html, pages=None, forms=False):
            htmls.append(html)
            return b""

    for doc in docs:
        render_pdf(doc, mode, library=library, renderer=Collect())
    return renderer.join(htmls)
