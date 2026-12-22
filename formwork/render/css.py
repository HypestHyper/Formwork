"""Print stylesheet. Neutral and print-friendly: never themed with the app's UI palette."""

from __future__ import annotations

from ..core.binding import MIN_MARGIN, keep_clear, marks
from ..core.elements import on_sheet, placed, sheet_numbers
from ..core.model import PAGE_SIZES_MM, Layout, Letterhead, safe_font_family
from ..core.pages import frames_for, is_plain, margins_for, number_elements
from .frames import lay_frames
from .overlay import AssetLoader, data_uri, decor_svg, element_svg, frames_svg, marks_svg, picture_svg, svg

def page_dims_mm(layout: Layout) -> tuple[float, float]:
    w, h = PAGE_SIZES_MM.get(layout.page_size, PAGE_SIZES_MM["A4"])
    return (h, w) if layout.orientation == "landscape" else (w, h)


def effective_margins(layout: Layout, letterhead: Letterhead | None,
                      sheet: int = 0) -> tuple[float, float, float, float]:
    """Where text may go: the sheet's own margins if it has them, else the document's, else the template's.
    The template's defaults are widened to keep clear of holes, staples and the printer's blind edge;
    margins somebody set by hand are taken as they are."""
    own = margins_for(layout.pages, sheet) if sheet else None
    margins = own or tuple(layout.margins_mm if layout.own_margins or letterhead is None else letterhead.margins_mm)
    # no margins at all would run text off the paper (older imported copies were saved like that)
    if max(margins) < 0.5 and not layout.own_margins and not own:
        margins = Layout().margins_mm
    if letterhead and not (own or layout.own_margins or letterhead.free_margins):
        margins = keep_clear(letterhead.binding_spec(), margins)  # type: ignore[arg-type]
    return margins  # type: ignore[return-value]


def repeats(layout: Layout) -> bool:
    """With one copy per sheet the template's elements sit where they were put. With several, each copy
    carries its own header and footer."""
    return layout.copies_per_page <= 1


def copy_bands(layout: Layout, letterhead: Letterhead | None) -> tuple[list, list, float, float]:
    """For several copies on a sheet: (header elements, footer elements, top margin, bottom margin of the
    sheet). The elements above the text are repeated at the head of each copy, those below at its foot."""
    top, _r, bottom, _l = effective_margins(layout, letterhead)
    if letterhead is None or repeats(layout):
        return [], [], top, bottom
    w, h = page_dims_mm(layout)
    items = [placed(e, w, h) for e in letterhead.elements if e["kind"] != "number"]
    head = [e for e in items if e["y"] + e["h"] <= top + 0.5]
    foot = [e for e in items if e["y"] >= h - bottom - 0.5]
    outer_top = max(MIN_MARGIN, min((e["y"] for e in head), default=top))
    outer_bottom = max(MIN_MARGIN, h - max((e["y"] + e["h"] for e in foot), default=h - bottom))
    return head, foot, min(outer_top, top), min(outer_bottom, bottom)


def first_numbered(layout: Layout, letterhead: Letterhead | None) -> int:
    return layout.number_from or (letterhead.number_from if letterhead else 1)


def page_margins(layout: Layout, letterhead: Letterhead | None) -> tuple[float, float, float, float]:
    """The paper's margins for the flowing content."""
    _t, right, _b, left = effective_margins(layout, letterhead)
    _head, _foot, top, bottom = copy_bands(layout, letterhead)
    return top, right, bottom, left


def usable_height_mm(layout: Layout, letterhead: Letterhead | None) -> float:
    t, _, b, _ = page_margins(layout, letterhead)
    return page_dims_mm(layout)[1] - t - b


def needs_page_count(letterhead: Letterhead | None, pictures: list | None = None, layout: Layout | None = None) -> bool:
    """Page numbers can only be written once we know how many sheets there are; a picture left past the
    last sheet (text was deleted) moves to it."""
    if pictures or layout is not None and (layout.number or layout.pages):
        return True
    return letterhead is not None and any(e["kind"] == "number" or e["pages"] != "all" for e in letterhead.elements)


def _uri(parts: str, w: float, h: float) -> str:
    return data_uri("image/svg+xml", svg(parts, 0, 0, w, h).encode())


def _background(parts: str, w: float, h: float, top: float, left: float) -> str:
    if not parts:
        return "background: none;"
    # the page's background is placed from the text area, so step back by the margins to the paper's corner
    return f'background: url("{_uri(parts, w, h)}") no-repeat -{left}mm -{top}mm; background-size: {w}mm {h}mm;'


def _on_top(parts: str, w: float, h: float) -> str:
    """Laid over the text. Margin boxes are painted after the page's content, and the corner one starts at
    the paper's corner whatever the margins, so a sheet-sized picture in it covers the sheet."""
    return (f'@top-left-corner {{ content: url("{_uri(parts, w, h)}"); vertical-align: top; text-align: left;'
            " margin: 0; padding: 0; overflow: visible; }")


def page_layers(layout: Layout, lh: Letterhead | None, pictures: list, sheets: int,
                     load_asset: AssetLoader | None) -> str:
    """@page rules for each sheet's fixed content: the template behind the text, the document's pictures
    (signatures, stamps) over it."""
    w, h = page_dims_mm(layout)
    top, _r, _b, left = page_margins(layout, lh)
    head, foot, _t, _bt = copy_bands(layout, lh)
    elements = [placed(e, w, h) for e in lh.elements if e["kind"] != "number"] if lh else []
    template = lh.elements if lh else []
    if not repeats(layout):  # header and footer are drawn inside each copy instead
        elements = [e for e in elements if e not in head and e not in foot]
    family = safe_font_family(lh.font_family) if lh else "sans-serif"
    printed_marks = marks_svg(marks(lh.binding_spec(), w, h), lh.print_binding, lh.print_fold) if lh else ""
    numbers = sheet_numbers(sheets, first_numbered(layout, lh), layout.unnumbered, layout.number_start)
    decor = decor_svg(layout.decor, w, h, family)

    def sheet_parts(n: int) -> str:
        drawn = "" if is_plain(layout.pages, n) else "".join(
            element_svg(e, family, load_asset) for e in elements if on_sheet(e, n))
        return decor + printed_marks + drawn

    def placed_on(n: int) -> str:
        """The document's own things, printed over the text; a full-page sheet shows these too."""
        drawn = "".join(element_svg(e, family, load_asset, numbers[n - 1])
                        for e in number_elements(layout, template, n, w, h) if on_sheet(e, n))
        frames = frames_for(layout.pages, n)
        if frames:
            drawn += frames_svg(lay_frames(frames, family))
        return drawn

    last = max(1, sheets)
    pictures = [{**p, "sheet": min(p["sheet"], last)} for p in pictures]

    def pictures_on(n: int) -> str:
        return "".join(picture_svg(p) for p in pictures if p["sheet"] == n)

    varies = (bool(pictures) or bool(layout.pages) or bool(layout.number)
              or any(e["kind"] == "number" or e["pages"] != "all" for e in template))
    if not varies:
        parts = sheet_parts(1) if sheets else ""
        return f"@page {{ {_background(parts, w, h, top, left)} }}" if parts else ""
    rules = []
    for n in range(1, last + 1):
        behind = sheet_parts(n) if n <= sheets else ""
        over = (placed_on(n) if n <= sheets else "") + pictures_on(n)
        declarations = []
        n_top, n_left = top, left
        if margins_for(layout.pages, n):
            t_, r_, b_, l_ = effective_margins(layout, lh, n)
            declarations.append(f"margin: {t_}mm {r_}mm {b_}mm {l_}mm;")
            n_top, n_left = t_, l_
        if behind:
            declarations.append(_background(behind, w, h, n_top, n_left))
        if over:
            declarations.append(_on_top(over, w, h))
        if declarations:  # an exact copy keeps `@page full`'s empty background, but gets its pictures
            rules.append(f"@page :nth({n}) {{ {' '.join(declarations)} }}")
    return "\n".join(rules)


def build_css(layout: Layout, letterhead: Letterhead | None) -> str:
    t, r, b, l = page_margins(layout, letterhead)
    w, h = page_dims_mm(layout)
    family = safe_font_family(letterhead.font_family) if letterhead else "sans-serif"  # never raw: letterheads are shared
    size = letterhead.font_size_pt if letterhead else 10.5
    n = max(1, layout.copies_per_page)
    # WeasyPrint applies min-height to the content box, so padding is subtracted here;
    # 1mm slack avoids spill-over pages.
    copy_pad = 2.0 if n > 1 else 0.0
    copy_h = (usable_height_mm(layout, letterhead) - 1) / n - copy_pad - 0.5
    return f"""
@page {{ size: {w}mm {h}mm; margin: {t}mm {r}mm {b}mm {l}mm; }}
* {{ box-sizing: border-box; }}
html {{ font-family: {family}, "Noto Sans", "DejaVu Sans", "Liberation Sans", sans-serif;
        font-size: {size}pt; color: #000; line-height: 1.35; }}
body {{ margin: 0; }}
.sheet {{ break-after: page; }}
.sheet:last-child {{ break-after: auto; }}
.copy {{ break-inside: avoid; {f"padding-top: {copy_pad}mm; min-height: {copy_h:.2f}mm;" if n > 1 else ""} }}
.cut {{ height: 0; border-top: 0.4pt dashed #888; }}
.band {{ display: block; }}
.wrapped .copy {{ break-inside: auto; position: relative; }}  /* "avoid" makes WeasyPrint drop text below floats instead of beside */
h1, h2, h3 {{ margin: 0 0 3mm; line-height: 1.2; }}
h1 {{ font-size: 1.6em; }} h2 {{ font-size: 1.3em; }} h3 {{ font-size: 1.1em; }}
.text {{ margin: 0 0 3mm; white-space: pre-line; }}
.size-small {{ font-size: 0.82em; }} .size-large {{ font-size: 1.2em; }}
.align-center {{ text-align: center; }} .align-right {{ text-align: right; }}
.align-justify {{ text-align: justify; }}
.spacer {{ display: block; }}
table.field {{ width: 100%; border-collapse: collapse; margin: 0 0 2.5mm; }}
table.field td {{ padding: 0; vertical-align: bottom; }}
table.field td.label {{ white-space: nowrap; padding-right: 2mm; width: 1%; }}
table.field td.value {{ border-bottom: 0.6pt dotted #000; height: 6.5mm; padding-left: 1mm; }}
table.field td.sep {{ width: 1%; text-align: center; padding: 0 1.5mm; }}
table.field td.unit {{ white-space: nowrap; width: 1%; padding-left: 1.5mm; }}
table.field td.plain {{ border-bottom: none; }}
input[type=text], select {{ width: 100%; height: 5.5mm; border: none; background: #eef3fb; font: inherit; padding: 0 1mm; }}
input[type=checkbox] {{ width: 4mm; height: 4mm; }}
.table-title {{ font-weight: bold; margin: 0 0 1.5mm; }}
table.grid {{ width: 100%; border-collapse: collapse; margin: 0 0 4mm; table-layout: fixed; }}
.placed table.grid {{ margin: 0; }}  /* its box is as tight as the table */
.placed > :last-child {{ margin-bottom: 0; }}
.sheet.full {{ position: relative; }}
table.grid.once thead {{ display: table-row-group; }}  /* headings on the first sheet only */
table.grid th, table.grid td {{ border: 0.6pt solid #000; padding: 1.2mm 1.8mm; vertical-align: middle; overflow-wrap: anywhere; }}
table.grid th {{ background: #e8e8e8; text-align: left; font-weight: bold; }}
table.grid td.num, table.grid th.num {{ text-align: right; }}
table.grid tr {{ break-inside: avoid; }}
table.grid thead {{ display: table-header-group; }}
table.grid tfoot {{ display: table-row-group; }}  /* totals once, at the end: not on every sheet */
table.grid tbody tr.blank td {{ height: 8mm; }}
table.grid tfoot td {{ font-weight: bold; background: #f3f3f3; }}
table.sign {{ width: 100%; border-collapse: collapse; margin: 8mm 0 3mm; break-inside: avoid; table-layout: fixed; }}
table.sign td {{ width: 1%; padding: 0 4mm; text-align: center; vertical-align: bottom; }}
table.sign td .pad {{ height: 16mm; }}
table.sign td .pad img.ink {{ display: block; width: 100%; height: 16mm; object-fit: contain; object-position: center bottom; }}
table.sign td .line {{ border-top: 0.6pt solid #000; padding-top: 1mm; }}
@page full {{ margin: 0; background: none; }}
.sheet.full {{ page: full; }}
.exact {{ position: relative; overflow: hidden; break-inside: avoid; }}
.exact .x-t {{ position: absolute; white-space: pre; line-height: 1; margin: 0; }}
.exact .x-i {{ position: absolute; margin: 0; }}
.exact .x-line {{ background: #000; }}
table.x-grid {{ border-collapse: collapse; table-layout: fixed; line-height: 1.15; }}
table.x-grid td {{ border: 0.6pt solid #000; padding: 0 1mm; vertical-align: middle; overflow: hidden; }}
"""
