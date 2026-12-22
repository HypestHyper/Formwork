"""Resolved document -> HTML. Block renderers are a registry keyed by block type."""

from __future__ import annotations

import base64
import copy
from dataclasses import dataclass
from html import escape
from typing import Callable

from ..core.pages import box_of, held, obstacles
from ..core.blocks import span_grid
from ..core.richtext import css_family, safe_color, segments
from ..core.signature import to_svg
from ..core.model import Letterhead, Page, page_sheets
from ..core.modes import ResolvedBlock, ResolvedDocument
from ..core.registry import Registry
from ..core.elements import on_sheet
from ..core.pages import is_plain
from ..core.wrap import blocked, rows, staircases
from .css import build_css, copy_bands, effective_margins, page_layers, page_dims_mm, repeats
from .overlay import AssetLoader, data_uri, element_svg, svg

@dataclass
class RenderContext:
    resolved: ResolvedDocument
    letterhead: Letterhead | None = None
    load_asset: AssetLoader | None = None
    fillable: bool = False
    window: tuple | None = None  # (first row, end row, with headings): the part of a split table to draw
    mark_rows: bool = False      # give table rows ids, to measure them

    @property
    def blank(self) -> bool:
        return not self.resolved.mode.filled

    @property
    def locale(self):
        return self.resolved.locale


BlockHtml = Callable[[ResolvedBlock, RenderContext], str]
html_renderers: Registry[BlockHtml] = Registry("html renderer")


def register_html_renderer(block_type: str) -> Callable[[BlockHtml], BlockHtml]:
    def deco(fn: BlockHtml) -> BlockHtml:
        html_renderers.register(block_type, fn)
        return fn
    return deco


def e(text: object) -> str:
    return escape("" if text is None else str(text))


# ------------------------------------------------------------------ built-in block renderers


def _style(get) -> str:
    """Inline CSS for the formatting set on a block or item; `get(name)` reads one property."""
    rules = []
    family = css_family(get("font") or "")
    if family:
        rules.append(f"font-family:{family}")
    if get("size_pt"):
        rules.append(f'font-size:{float(get("size_pt")):.2f}pt')
    if get("bold"):
        rules.append("font-weight:bold")
    if get("italic"):
        rules.append("font-style:italic")
    if get("underline"):
        rules.append("text-decoration:underline")
    if safe_color(get("color")):
        rules.append(f'color:{safe_color(get("color"))}')
    return e(";".join(rules))


def _styled(attrs: str) -> str:
    return f' style="{attrs}"' if attrs else ""


@register_html_renderer("text")
def _text(rb: ResolvedBlock, ctx: RenderContext) -> str:
    b = rb.block
    pieces = []
    for text, styles in segments(b.text, b.runs):
        piece = e(text)
        for tag in styles:
            piece = f"<{tag}>{piece}</{tag}>"
        pieces.append(piece)
    css = _style(lambda name: getattr(b, name, None))
    if b.min_height_mm:
        css += f";min-height:{b.min_height_mm:.1f}mm"
    if b.line_spacing != 1.0:
        css += f";line-height:{1.35 * b.line_spacing:.3f}"
    if b.space_before_mm:  # (padding: margins would merge with the gap above)
        css += f";padding-top:{b.space_before_mm:.1f}mm"
    if b.space_after_mm:
        css += f";padding-bottom:{b.space_after_mm:.1f}mm"
    style = _styled(css.lstrip(";"))
    return f'<p class="text size-{e(b.size)} align-{e(b.align)}"{style}>{"".join(pieces) or "&#160;"}</p>'


@register_html_renderer("header")
def _header(rb: ResolvedBlock, ctx: RenderContext) -> str:
    b = rb.block
    lvl = min(max(int(b.level), 1), 3)
    style = _styled(_style(lambda name: getattr(b, name, None)))
    return f'<h{lvl} class="align-{e(b.align)}"{style}>{e(b.text) or "&#160;"}</h{lvl}>'


@register_html_renderer("spacer")
def _spacer(rb: ResolvedBlock, ctx: RenderContext) -> str:
    return f'<div class="spacer" style="height:{float(rb.block.height_mm):.2f}mm"></div>'


FieldHtml = Callable[[ResolvedBlock, RenderContext], str]
_field_cells: dict[str, FieldHtml] = {}
_field_inputs: dict[str, FieldHtml] = {}


def register_field_html(kind: str, cell: FieldHtml | None = None, control: FieldHtml | None = None) -> None:
    """How a field type prints (`cell`: the table cells after the label) and what it becomes in a fillable
    PDF (`control`). Left out, it prints its text and becomes a text box."""
    if cell:
        _field_cells[kind] = cell
    if control:
        _field_inputs[kind] = control


def _value_cell(rb: ResolvedBlock, ctx: RenderContext) -> str:
    return f'<td class="value">{e(rb.data.get("text", ""))}</td>'


def _plain_cell(rb: ResolvedBlock, ctx: RenderContext) -> str:
    return f'<td class="value plain">{e(rb.data.get("text", ""))}</td>'


def _period_cell(rb: ResolvedBlock, ctx: RenderContext) -> str:
    if not ctx.blank:
        return _value_cell(rb, ctx)
    return f'<td class="value"></td><td class="sep">{e(ctx.locale.period_sep)}</td><td class="value"></td>'


def _text_input(rb: ResolvedBlock, ctx: RenderContext) -> str:
    """The form control holds the value on filled exports. (A period is one box: "from - to".)"""
    shown = "" if ctx.blank else rb.data.get("text", "")
    return f'<input type="text" name="{e(rb.block.id)}" value="{e(shown)}">'


def _number_input(rb: ResolvedBlock, ctx: RenderContext) -> str:
    b = rb.block
    shown = "" if ctx.blank else rb.data.get("text", "")
    if b.unit:  # printed beside the box instead
        shown = shown.removesuffix(b.unit).strip()
    return f'<input type="text" name="{e(b.id)}" value="{e(shown)}">'


def _check_input(rb: ResolvedBlock, ctx: RenderContext) -> str:
    ticked = " checked" if not ctx.blank and rb.block.value else ""
    return f'<input type="checkbox" name="{e(rb.block.id)}"{ticked}>'


def _choice_input(rb: ResolvedBlock, ctx: RenderContext) -> str:
    picked = None if ctx.blank else rb.block.value
    options = '<option value=""></option>' + "".join(
        f'<option value="{e(o)}"{" selected" if o == picked else ""}>{e(o)}</option>' for o in rb.block.choices())
    return f'<select name="{e(rb.block.id)}">{options}</select>'


register_field_html("period", cell=_period_cell)
register_field_html("number", control=_number_input)
register_field_html("check", cell=_plain_cell, control=_check_input)
register_field_html("choice", cell=_plain_cell, control=_choice_input)
register_field_html("serial", control=lambda rb, ctx: e(rb.block.value or ""))


@register_html_renderer("field")
def _field(rb: ResolvedBlock, ctx: RenderContext) -> str:
    b = rb.block
    label = f'<td class="label">{e(b.label)}</td>' if b.label else ""
    # (a document number keeps its prefix in `unit`: that is not a unit to print)
    unit = f'<td class="unit">{e(b.unit)}</td>' if b.unit and b.kind == "number" and (ctx.blank or ctx.fillable) else ""
    if ctx.fillable:
        mid = f'<td class="value form">{_field_inputs.get(b.kind, _text_input)(rb, ctx)}</td>'
    else:
        mid = _field_cells.get(b.kind, _value_cell)(rb, ctx)
    return f'<table class="field"><tr>{label}{mid}{unit}</tr></table>'


@register_html_renderer("signature")
def _signature(rb: ResolvedBlock, ctx: RenderContext) -> str:
    drawings = rb.data.get("drawings") or [None] * len(rb.block.labels)
    cells = []
    for label, drawing in zip(rb.block.labels, drawings):
        ink = f'<img class="ink" alt="" src="{_svg_uri(drawing)}">' if drawing else ""
        cells.append(f'<td><div class="pad">{ink}</div><div class="line">{e(label)}</div></td>')
    return f'<table class="sign"><tr>{"".join(cells)}</tr></table>'


def _svg_uri(drawing: dict) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(to_svg(drawing).encode()).decode("ascii")


@register_html_renderer("table")
def _table(rb: ResolvedBlock, ctx: RenderContext) -> str:
    b, d = rb.block, rb.data
    kinds = [c.kind for c in b.columns]

    def cls(i: int, blank_row: bool = False) -> str:
        return ' class="num"' if kinds[i] == "number" and not blank_row else ""

    anchors, covered = span_grid(d.get("spans", []))

    def attrs(r: int, i: int, base: str = "") -> str:
        s = anchors.get((r, i))
        extra = ""
        if s:
            extra = (f' colspan="{s["cols"]}"' if s["cols"] > 1 else "") + (f' rowspan="{s["rows"]}"' if s["rows"] > 1 else "")
            n = s["rows"]
            if n > 1 and r >= 0 and not any(b.row_height(r + k) for k in range(n)):
                # as tall as the rows it covers (a row with no cell of its own would shrink to nothing), as in a spreadsheet
                pt = ctx.letterhead.font_size_pt if ctx.letterhead else 10.5  # the body size, as in css.py
                row = pt * 0.3528 * 1.35 + 2.4 + 0.21  # a line, 1.2 mm above and below, and the 0.6 pt rule
                extra += f' style="height:{n * row:.2f}mm"'
        return base + extra

    centred = ' style="text-align:center"'  # (a backslash inside an f-string needs Python 3.12)
    head = "".join(
        f'<th{attrs(-1, i, cls(i))}{centred if anchors.get((-1, i), {}).get("cols", 1) > 1 else ""}>{e(h) or "&#160;"}</th>'
        for i, h in enumerate(d["headers"]) if (-1, i) not in covered
    )
    row_cls = ' class="blank"' if ctx.blank else ""

    def cell(r: int, i: int, v: str) -> str:
        computed = b.columns[i].formula or (r < len(b.rows) and i < len(b.rows[r]) and str(b.rows[r][i] or "").startswith("="))
        if ctx.fillable and not computed:  # a PDF can't work formulas out: those stay as printed
            return f'<input type="text" name="{e(b.id)}-{r}-{i}" value="{e(v)}">'
        return e(v) or "&#160;"  # an empty cell is as tall as a filled one

    def tall(r: int) -> str:
        mm = b.row_height(r)
        return f' style="height:{mm:.2f}mm"' if mm else ""

    first, end, headed = ctx.window or (0, len(d["cells"]) + 1, True)

    def mark(name) -> str:
        return f' id="r-{e(b.id)}-{name}"' if ctx.mark_rows else ""

    body = "".join(
        f"<tr{mark(r)}{row_cls}{tall(r)}>" + "".join(f"<td{attrs(r, i, cls(i))}>{cell(r, i, v)}</td>" for i, v in enumerate(row) if (r, i) not in covered) + "</tr>"
        for r, row in enumerate(d["cells"]) if first <= r < end
    )
    foot = ""
    if d["has_totals"] and end > len(d["cells"]):
        n = len(kinds)
        totals = d["totals"]
        cells = []
        for i in range(n):
            if i in totals:
                cells.append(f"<td{cls(i)}>{e(totals[i])}</td>")
            elif i == 0:
                cells.append(f"<td>{e(ctx.locale.total_label)}</td>")
            else:
                cells.append("<td></td>")
        foot = f'<tfoot><tr{mark("foot")}>' + "".join(cells) + "</tr></tfoot>"
    edges = b.column_edges()
    share = [(end - start) / (edges[-1] or 1) * 100 for start, end in zip(edges, edges[1:])]
    colgroup = "<colgroup>" + "".join(f'<col style="width:{w:.2f}%">' for w in share) + "</colgroup>"
    narrow = f' style="width:{b.width_pct:.2f}%"' if b.width_pct < 100 else ""
    title = f'<div class="table-title">{e(b.title)}</div>' if b.title and not first else ""
    once = "" if b.repeat_header else " once"
    header = f'<thead><tr{tall(-1)}>{head}</tr></thead>' if headed else ""
    return f'{title}<table class="grid{once}"{narrow}>{colgroup}{header}<tbody>{body}</tbody>{foot}</table>'


@register_html_renderer("exact")
def _exact(rb: ResolvedBlock, ctx: RenderContext) -> str:
    b = rb.block
    parts = []
    for it in rb.data["items"]:
        at = f'left:{it["x"]:.2f}mm;top:{it["y"]:.2f}mm'
        if it["kind"] in ("text", "field"):
            text = it["text"] if it["kind"] == "text" else it["value"]
            if not text:
                continue
            extra = _style(it.get)
            parts.append(f'<div class="x-t" style="{at};font-size:{it["size"]:.2f}pt{";" + extra if extra else ""}">{e(text)}</div>')
        elif it["kind"] == "line":
            parts.append(f'<div class="x-i x-line" style="{at};width:{it["w"]:.2f}mm;height:{it["h"]:.2f}mm"></div>')
        elif it["kind"] == "image":
            src = _svg_uri(it["drawing"]) if it.get("drawing") else f'data:image/png;base64,{e(it["png"])}'
            fit = ";object-fit:contain;object-position:center bottom" if it.get("drawing") else ""
            parts.append(f'<img class="x-i" alt="" style="{at};width:{it["w"]:.2f}mm;height:{it["h"]:.2f}mm{fit}" src="{src}">')
        elif it["kind"] == "table":
            parts.append(_exact_table(it, at, ctx))
    return f'<div class="exact" style="width:{b.width_mm:.2f}mm;height:{b.height_mm:.2f}mm">{"".join(parts)}</div>'


def _exact_table(it: dict, at: str, ctx: RenderContext) -> str:
    """A table with the original column widths and row heights."""
    d, columns = it["data"], it["table"]["columns"]
    n = len(columns)
    widths = [float(c.get("width") or 1) for c in columns]
    scale = it["w"] / (sum(widths) or 1)
    cols = "".join(f'<col style="width:{w * scale:.2f}mm">' for w in widths)
    anchors, covered = span_grid(d.get("spans", []))
    rows = [d["headers"]] + d["cells"]
    if d["has_totals"]:
        rows.append([d["totals"].get(i, ctx.locale.total_label if i == 0 else "") for i in range(n)])
    heights = it.get("rows_mm") or []
    fallback = it["h"] / max(1, len(rows))
    body = []
    for k, row in enumerate(rows):
        r = k - 1  # -1 is the header row, as in span records
        height = heights[k] if k < len(heights) else fallback
        cells = []
        for c, value in enumerate(row[:n]):
            if (r, c) in covered:
                continue
            s = anchors.get((r, c))
            extra = (f' colspan="{s["cols"]}"' if s and s["cols"] > 1 else "") + (f' rowspan="{s["rows"]}"' if s and s["rows"] > 1 else "")
            aligns = it["head_align"] if r < 0 else it["body_align"]
            align = aligns[c] if c < len(aligns) else "left"
            cells.append(f'<td{extra} style="height:{height:.2f}mm;text-align:{align}">{e(value)}</td>')
        body.append(f"<tr>{''.join(cells)}</tr>")
    return (f'<table class="x-i x-grid" style="{at};width:{it["w"]:.2f}mm;font-size:{it["size"]:.2f}pt">'
            f'<colgroup>{cols}</colgroup>{"".join(body)}</table>')


# ------------------------------------------------------------------ document


def _band(ctx: RenderContext, items: list, top: float, height: float) -> str:
    """A copy's header or footer: the elements in that strip of the sheet, as one picture."""
    if not items or height <= 0:
        return ""
    _t, right, _b, left = effective_margins(ctx.resolved.layout, ctx.letterhead)
    width = page_dims_mm(ctx.resolved.layout)[0] - left - right
    family = ctx.letterhead.font_family
    parts = "".join(element_svg(e, family, ctx.load_asset) for e in items)
    uri = data_uri("image/svg+xml", svg(parts, left, top, width, height).encode())
    return f'<img class="band" alt="" style="width:{width:.2f}mm;height:{height:.2f}mm" src="{uri}">'


def _copy_furniture(ctx: RenderContext, sheet: int) -> tuple[str, str]:
    """Header and footer for each copy when there are several on a sheet."""
    layout, lh = ctx.resolved.layout, ctx.letterhead
    if lh is None or repeats(layout):
        return "", ""
    head, foot, outer_top, outer_bottom = copy_bands(layout, lh)
    shows = lambda e_: on_sheet(e_, sheet) and not is_plain(layout.pages, sheet)  # noqa: E731
    head, foot = [x for x in head if shows(x)], [x for x in foot if shows(x)]
    top, _r, bottom, _l = effective_margins(layout, lh)
    page_h = page_dims_mm(layout)[1]
    return (_band(ctx, head, outer_top, top - outer_top),
            _band(ctx, foot, page_h - bottom, bottom - outer_bottom))


def _block_html(rb: ResolvedBlock, ctx: RenderContext) -> str:
    fn = html_renderers.get(rb.block.type)
    return fn(rb, ctx) if fn else f"<!-- unsupported block type {e(rb.block.type)} -->"


def _on_sheet(pictures: list, sheet: int) -> list:
    return [p for p in pictures if p["sheet"] == sheet or p["sheet"] == 0 and sheet not in p.get("not_on", ())]


def _text_area(layout, letterhead, sheet: int) -> tuple[float, float, float, float]:
    top, right, bottom, left = effective_margins(layout, letterhead, sheet)
    page_w, page_h = page_dims_mm(layout)
    return left, top, page_w - left - right, page_h - top - bottom - 1


def sheet_blocked(layout, letterhead, pictures: list, sheet: int) -> list:
    """The stretches of one sheet's text area that paragraphs flow around (see `wrap.gaps`)."""
    return blocked(_on_sheet(pictures, sheet), *_text_area(layout, letterhead, sheet))


def flows(layout, pictures: list) -> bool:
    """Whether text has to flow around pictures (not with several copies a sheet)."""
    return layout.copies_per_page <= 1 and any(p["wrap"] != "front" for p in pictures)


def pieces(rb: ResolvedBlock, cuts: list[int]) -> list[ResolvedBlock]:
    """A paragraph in the parts it takes on successive sheets."""
    if not cuts:
        return [rb]
    out = []
    edges = [0, *cuts, len(rb.block.text)]
    for k, (a, b) in enumerate(zip(edges, edges[1:])):
        part = copy.copy(rb.block)
        part.text = rb.block.text[a:b].rstrip("\n")
        part.runs = [[max(0, s - a), min(b, e_) - a, style] for s, e_, style in rb.block.runs if e_ > a and s < b]
        if k:
            part.id = f"{rb.block.id}~{k}"
        out.append(ResolvedBlock(part, rb.data))
    return out


def _runs(blocks: list, starts: list[str] | None) -> list[list]:
    """One document page's blocks split where a new printed sheet begins."""
    runs: list[list] = [[]]
    for block in blocks:
        if starts and block.id in starts and runs[-1]:
            runs.append([])
        runs[-1].append(block)
    return runs


def lines_html(block, lines: list, height: float) -> str:
    """A paragraph set line by line where `linebreak.lay_out` put it (CSS floats can't wrap on both sides)."""
    out = []
    for line in lines:
        start, end = line.start, line.start + len(line.text)
        runs = [[max(0, a - start), min(end, b) - start, k] for a, b, k in getattr(block, "runs", [])
                if b > start and a < end]
        words = []
        for text, styles in segments(line.text, runs):
            piece = e(text)
            for tag in styles:
                piece = f"<{tag}>{piece}</{tag}>"
            words.append(piece)
        align = "left" if block.align == "justify" else block.align
        justify = ";text-align-last:justify" if block.align == "justify" and not line.last else ""
        out.append(f'<div style="position:absolute;white-space:nowrap;left:{line.left:.2f}px;top:{line.y:.2f}px;'
                   f'width:{line.width:.2f}px;text-align:{e(align)}{justify}">{"".join(words)}</div>')
    css = _style(lambda name: getattr(block, name, None))
    height = max(height, getattr(block, "min_height_mm", 0) * 96 / 25.4)
    css += f";position:relative;height:{height:.2f}px;white-space:normal"
    if block.type == "header":
        level = min(max(int(block.level), 1), 3)
        return f'<h{level}{_styled(css.lstrip(";"))}>{"".join(out)}</h{level}>'
    return f'<div class="text size-{e(block.size)}"{_styled(css.lstrip(";"))}>{"".join(out)}</div>'


def _flowed(rb: ResolvedBlock, ctx: RenderContext, wrapping: bool, set_lines: dict[str, str]) -> str:
    html = set_lines.get(rb.block.id) or _block_html(rb, ctx)
    if not wrapping:
        return html
    ident = e(rb.block.id)  # the two ids tell us which sheet it starts and ends on
    return f'<div class="flow" id="b-{ident}">{html}<div id="e-{ident}"></div></div>'


def sheet_staircases(layout, letterhead, pictures: list, sheet: int) -> tuple[list, list]:
    """What text keeps out of on one sheet (its pictures), measured from the text area's corner."""
    return staircases(_on_sheet(pictures, sheet), *_text_area(layout, letterhead, sheet))


def _float_rows(layout, letterhead, pictures: list, sheet: int) -> tuple[list, float | None]:
    """(rows to lay as floats, floor). Below the floor nothing more fits on the sheet: that part gets no
    floats (floats reaching the bottom push an empty page out); whoever lays out checks it instead."""
    stairs = sheet_staircases(layout, letterhead, pictures, sheet)
    top, right, bottom, left = effective_margins(layout, letterhead, sheet)
    full = page_dims_mm(layout)[0] - left - right - 0.5
    low = page_dims_mm(layout)[1] - top - bottom - 6  # a full-width obstacle higher up still pushes things below it
    out = rows(*stairs)
    floor = None
    while out and out[-1][1] >= full and sum(height for height, _l, _r in out) >= low:
        floor = sum(height for height, _l, _r in out[:-1])
        out.pop()
    return out, floor


def sheet_floor(layout, letterhead, pictures: list, sheet: int) -> float | None:
    """How far down the text area of a sheet text may reach, when something covers the whole width at the bottom."""
    return _float_rows(layout, letterhead, pictures, sheet)[1]


def _floats(ctx: RenderContext, pictures: list, sheet: int) -> str:
    """Invisible floats shaped like what text must avoid on this sheet. They are written top to bottom,
    alternating sides, because a float may never sit higher than one written before it."""
    layout, lh = ctx.resolved.layout, ctx.letterhead
    steps, _floor = _float_rows(layout, lh, pictures, sheet)
    sides = [side for side, column in (("left", 1), ("right", 2)) if any(row[column] for row in steps)]
    top, _r, bottom, _l = effective_margins(layout, lh, sheet)
    room = page_dims_mm(layout)[1] - top - bottom - 4
    out, down = [], 0.0
    for height, left, right in steps:
        height = min(height, room - down)
        if height <= 0:
            break
        down += height
        for side in sides:
            width = left if side == "left" else right
            out.append(f'<div style="float:{side};clear:{side};width:{width:.2f}mm;height:{height:.2f}mm"></div>')
    return "".join(out)


def measure_html(resolved: ResolvedDocument, rb: ResolvedBlock, letterhead, load_asset, width: float) -> str:
    """One block alone on endless paper of its width, to learn how tall it and its table rows print."""
    ctx = RenderContext(resolved, letterhead, load_asset, False)
    ctx.mark_rows = True
    return (f'<!doctype html><html lang="{e(resolved.locale.code)}"><head><meta charset="utf-8">'
            f'<style>{build_css(resolved.layout, letterhead)}\n@page {{ size: {width:.2f}mm 5000mm; margin: 0; }}</style>'
            f'</head><body><div class="placed">{_block_html(rb, ctx)}<div id="end"></div></div></body></html>')


def render_html(
    resolved: ResolvedDocument,
    *,
    letterhead: Letterhead | None = None,
    load_asset: AssetLoader | None = None,
    sheet_count: int | None = None,
    starts: list[str] | None = None,
    set_lines: dict[str, str] | None = None,
    splits: dict[str, list[int]] | None = None,
    fillable: bool = False,
) -> str:
    """`sheet_count` is the number of printed sheets, for page numbers (a guess when not known).

    `starts` names the blocks that begin a printed sheet, which is needed to wrap text around pictures:
    the room kept free for them is laid at the head of their sheet. `set_lines` is the ready-made HTML of the
    paragraphs that sit beside a picture, by block id (see `lines_html`).
    """
    ctx = RenderContext(resolved, letterhead, load_asset, fillable)
    layout = resolved.layout
    n = max(1, layout.copies_per_page)
    pictures = [p for p in resolved.document.pictures if resolved.mode.filled or not p["filled_only"]]
    holes = obstacles(layout.pages, pictures, resolved.parts)  # what text keeps out of: pictures and shapes
    in_shapes = held(layout)
    wrapping = flows(layout, holes) or bool(in_shapes)
    placed: dict[int, list] = {}  # sheet -> the blocks sitting in shapes there
    sheets: list[str] = []
    for page in resolved.pages:
        by_id = {id(rb.block): rb for rb in page.blocks}
        for full, blocks in page_sheets(Page([rb.block for rb in page.blocks])):
            if full:  # an exact copy is the sheet itself: no margins, letterhead or copies around it
                inner = "".join(_block_html(by_id[id(b)], ctx) for b in blocks)
                sheets.append(f'<section class="sheet full">{inner}</section>')
                continue
            had = len(blocks)
            for b in blocks:
                if b.id in in_shapes:
                    placed.setdefault(in_shapes[b.id][0], []).append(by_id[id(b)])
            blocks = [b for b in blocks if b.id not in in_shapes]
            if had and not blocks and sheets:
                continue  # all of it sits in shapes: no sheet of its own
            if wrapping and splits:
                resolved_blocks = [piece for b in blocks for piece in pieces(by_id[id(b)], splits.get(b.id, []))]
                by_id = {**by_id, **{id(rb.block): rb for rb in resolved_blocks}}
                blocks = [rb.block for rb in resolved_blocks]
            for run in _runs(blocks, starts if wrapping else None):
                inner = "".join(_flowed(by_id[id(b)], ctx, wrapping, set_lines or {}) for b in run)
                if wrapping:
                    inner = _floats(ctx, holes, len(sheets) + 1) + inner
                header, footer = _copy_furniture(ctx, len(sheets) + 1)
                copy = f'<div class="copy">{header}{inner}{footer}</div>'
                cuts = '<div class="cut"></div>'.join([copy] * n)
                sheets.append(f'<section class="sheet{" wrapped" if wrapping else ""}">{cuts}</section>')
    # now that the sheets are known, put each held block on its own, adding bare sheets if it lies beyond them
    spots: dict[int, list[str]] = {}
    for n, held_here in placed.items():
        for rb in held_here:
            frame = in_shapes[rb.block.id][1]
            x, y, w, h = box_of(frame["points"])
            pad = frame["pad_in"]
            parts = resolved.parts.get(frame["id"]) or [(n, y, h)]
            windows = resolved.windows.get(rb.block.id) or [None]
            if rb.block.id in resolved.spots:  # one of several in the shape: at its own height
                parts = [(parts[0][0], resolved.spots[rb.block.id], 0)]
            for k, ((sheet, top, _h), window) in enumerate(zip(parts, windows)):
                part = rb
                if window and window[0] == "text":  # a paragraph carried over: this sheet's stretch of it
                    part, window = pieces(rb, window[1])[window[2]], None
                ctx.window = window
                ident = e(rb.block.id) + (f"~{k}" if k else "")
                spots.setdefault(sheet, []).append((ident, x + pad, top + pad, max(10.0, w - 2 * pad),
                                                    _block_html(part, ctx)))
                ctx.window = None
    while len(sheets) < max(spots, default=0):
        header, footer = _copy_furniture(ctx, len(sheets) + 1)
        sheets.append(f'<section class="sheet wrapped"><div class="copy">{header}{footer}</div></section>')
    for n, items in spots.items():
        full = '<section class="sheet full">' in sheets[n - 1]  # an exact copy: measured from the paper itself
        top, _r, _b, left = (0, 0, 0, 0) if full else effective_margins(layout, letterhead, n)
        inner = "".join(f'<div class="placed" id="b-{ident}" style="position:absolute;left:{x - left:.2f}mm;'
                        f'top:{y - top:.2f}mm;width:{w:.2f}mm">{html}</div>' for ident, x, y, w, html in items)
        if full:
            sheets[n - 1] = sheets[n - 1].replace("</section>", f"{inner}</section>")
        else:
            sheets[n - 1] = sheets[n - 1].replace('<div class="copy">', f'<div class="copy">{inner}', 1)
    lang = e(resolved.locale.code)
    layers = page_layers(layout, letterhead, pictures, sheet_count or len(sheets), load_asset)
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        f"<title>{e(resolved.document.title)}</title><style>{build_css(layout, letterhead)}\n{layers}</style></head>"
        f'<body>{"".join(sheets)}</body></html>'
    )
