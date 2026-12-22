"""Everything placed at a fixed spot on a sheet, as one SVG per sheet: the template's elements, page
numbers, hole and fold marks (behind the text, as the page's background) and the document's pictures (over
it). Either way it sits at the same millimetre on every sheet however the text flows.
"""

from __future__ import annotations

import base64
from html import escape
from typing import Any, Callable

from ..core.pages import box_of
from ..core.richtext import segments
from ..core.binding import Marks
from ..core.decor import border_lines, watermark_angle, watermark_size
from ..core.elements import BASELINE, LINE_SPACING, PT_MM, number_text

AssetLoader = Callable[[str], tuple[str, str, bytes]]  # id -> (name, mime, data)


def data_uri(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _text(item: dict[str, Any], content: str, family: str) -> str:
    size = item["size"] * PT_MM
    anchor = {"left": "start", "center": "middle", "right": "end"}[item["align"]]
    x = item["x"] + {"left": 0, "center": item["w"] / 2, "right": item["w"]}[item["align"]]
    style = (f'font-family="{escape(family)}" font-size="{size:.3f}" text-anchor="{anchor}"'
             f' fill="{item["color"] or "#000000"}"'
             + (' font-weight="bold"' if item["bold"] else "") + (' font-style="italic"' if item["italic"] else ""))
    return "".join(f'<text x="{x:.2f}" y="{item["y"] + BASELINE * size + i * size * LINE_SPACING:.2f}" {style}>{escape(line)}</text>'
                   for i, line in enumerate(content.split("\n")) if line.strip())


def element_svg(item: dict[str, Any], family: str, load_asset: AssetLoader | None,
                number: tuple[int, int] | None = None) -> str:
    kind = item["kind"]
    box = f'x="{item["x"]:.2f}" y="{item["y"]:.2f}" width="{item["w"]:.2f}" height="{item["h"]:.2f}"'
    if kind == "text":
        return _text(item, item["text"], family)
    if kind == "number":
        text = number_text(item["format"], number)
        return _text(item, text, family) if text else ""
    if kind == "line":
        return f'<rect {box} fill="#000000"/>'
    if kind == "box":
        return f'<rect {box} fill="none" stroke="#000000" stroke-width="0.3"/>'
    if load_asset is None:
        return ""
    try:
        _name, mime, data = load_asset(item["asset"])
    except KeyError:
        return ""
    fit = {"left": "xMinYMid", "center": "xMidYMid", "right": "xMaxYMid"}[item["align"]]
    return f'<image {box} preserveAspectRatio="{fit} meet" href="{data_uri(mime, data)}"/>'


def frames_svg(laid: list) -> str:
    """Text shapes of one sheet (render/frames.py), in paper millimetres."""
    out = []
    for item in laid:
        frame = item.frame
        if frame["image"]:
            out.append(shape_image_svg(frame))
        if frame["outline"]:
            out.append(outline_svg(frame["points"], frame["line"]))
        px = 25.4 / 96
        first = item.family.split(",")[0].strip().strip('"')
        color = frame["color"] or "#000000"
        style = f'font-family="{escape(first)}" font-size="{item.size_px * px:.3f}" fill="{color}"'
        for line in item.lines:
            if not line.text.strip():
                continue
            baseline = line.y + line.layout.get_baseline() / 1024
            mine = [[a - line.start, b - line.start, k] for a, b, k in item.runs]
            done = 0
            for piece, kinds in segments(line.text, mine):  # one <text> per stretch, where Pango put it
                x = line.x + line.layout.index_to_pos(len(line.text[:done].encode())).x / 1024
                done += len(piece)
                weight = ((' font-weight="bold"' if frame["bold"] or "b" in kinds else "")
                          + (' font-style="italic"' if frame["italic"] or "i" in kinds else ""))
                out.append(f'<text x="{x * px:.2f}" y="{baseline * px:.2f}" {style}{weight}>{escape(piece)}</text>')
                if "u" in kinds:
                    end = line.x + line.layout.index_to_pos(len(line.text[:done].encode())).x / 1024
                    under = (baseline + item.size_px * 0.12) * px
                    out.append(f'<path d="M{x * px:.2f} {under:.2f}H{end * px:.2f}" stroke="{color}" stroke-width="{item.size_px * px * 0.06:.3f}"/>')
    return "".join(out)


def image_box(frame: dict) -> tuple[float, float, float, float]:
    """Where the picture inside a shape is drawn (it covers the shape, then zoom and shift)."""
    x, y, w, h = box_of(frame["points"])
    iw, ih = w * frame["zoom"], h * frame["zoom"]
    return x + (w - iw) / 2 + frame["dx"] * iw / 2, y + (h - ih) / 2 + frame["dy"] * ih / 2, iw, ih


def shape_image_svg(frame: dict) -> str:
    path = " L".join(f"{x:.2f} {y:.2f}" for x, y in frame["points"])
    name = f'c{abs(hash(path)):x}'
    x, y, w, h = image_box(frame)
    return (f'<clipPath id="{name}"><path d="M{path} Z"/></clipPath><g clip-path="url(#{name})">'
            f'<image x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" preserveAspectRatio="xMidYMid slice" '
            f'href="data:{frame["image"]["mime"]};base64,{frame["image"]["data"]}"/></g>')


def outline_svg(points: list, thickness: float = 0.3) -> str:
    """A text shape's outline as a thin line."""
    path = " L".join(f"{x:.2f} {y:.2f}" for x, y in points)
    return f'<path d="M{path} Z" fill="none" stroke="#000000" stroke-width="{thickness:.2f}" stroke-linejoin="round"/>'


def picture_svg(p: dict[str, Any]) -> str:
    box = f'x="{p["x"]:.2f}" y="{p["y"]:.2f}" width="{p["w"]:.2f}" height="{p["h"]:.2f}"'
    radius = min(p.get("radius", 0), p["w"] / 2, p["h"] / 2)
    keep = "none" if p.get("free") else "xMidYMid meet"
    out, clip = "", ""
    if radius:
        name = f'r{abs(hash((p["x"], p["y"], p["w"], p["h"], radius))):x}'
        out = f'<clipPath id="{name}"><rect {box} rx="{radius:.2f}" ry="{radius:.2f}"/></clipPath>'
        clip = f' clip-path="url(#{name})"'
    out += f'<image {box}{clip} preserveAspectRatio="{keep}" href="data:{p["mime"]};base64,{p["data"]}"/>'
    if p.get("frame"):
        out += (f'<rect {box} rx="{radius:.2f}" ry="{radius:.2f}" fill="none" stroke="{p["color"]}" '
                f'stroke-width="{p["frame"]:.2f}"/>')
    return out


def decor_svg(decor: dict | None, width: float, height: float, family: str = "sans-serif") -> str:
    """Page colour, border and watermark (core/decor.py), behind everything else on the sheet."""
    if not decor:
        return ""
    out = ""
    if decor.get("color"):
        out += f'<rect x="0" y="0" width="{width:g}" height="{height:g}" fill="{decor["color"]}"/>'
    mark = decor.get("watermark")
    if mark:
        size = watermark_size(mark["text"], width, height, mark["diagonal"])
        angle = watermark_angle(width, height, mark["diagonal"])
        out += (f'<text x="{width / 2:.2f}" y="{height / 2:.2f}" font-family="{escape(family)}" font-size="{size:.2f}" '
                f'font-weight="bold" text-anchor="middle" dominant-baseline="central" fill="{mark["color"]}" '
                f'fill-opacity="{mark["opacity"]:.2f}" transform="rotate({angle:.2f} {width / 2:.2f} {height / 2:.2f})">'
                f'{escape(mark["text"])}</text>')
    border = decor.get("border")
    if border:
        for inset, line in border_lines(border):
            dash = {"dashed": f' stroke-dasharray="{line * 4:.2f} {line * 2:.2f}"',
                    "dotted": f' stroke-dasharray="0 {line * 2:.2f}" stroke-linecap="round"'}.get(border["style"], "")
            out += (f'<rect x="{inset:.2f}" y="{inset:.2f}" width="{width - 2 * inset:.2f}" height="{height - 2 * inset:.2f}" '
                    f'fill="none" stroke="{border["color"]}" stroke-width="{line:.2f}"{dash}/>')
    return out


def marks_svg(m: Marks, binding: bool, folds: bool) -> str:
    """Thin grey marks for printing, only the kinds asked for; "" when there is nothing to draw."""
    parts = []
    if binding:
        for x, y, r in m.holes:
            parts.append(f'<circle cx="{x:g}" cy="{y:g}" r="{r:g}"/><path d="M{x - 1:g} {y:g}h2M{x:g} {y - 1:g}v2"/>')
        parts += [f'<path d="M{a:g} {b:g}L{c:g} {d:g}" stroke-width="0.6"/>' for a, b, c, d in m.staples]
        parts += [f'<path d="M{a:g} {b:g}L{c:g} {d:g}" stroke-dasharray="1.5 1.5"/>' for a, b, c, d in m.creases]
    if folds:
        parts += [f'<path d="M4 {y:g}h5"/>' for y in m.folds]
    return f'<g fill="none" stroke="#888888" stroke-width="0.2">{"".join(parts)}</g>' if parts else ""


def svg(parts: str, x: float, y: float, width: float, height: float) -> str:
    """A standalone SVG showing the region (x, y, width, height) of the paper, in millimetres."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}mm" height="{height:g}mm" '
            f'viewBox="{x:g} {y:g} {width:g} {height:g}">{parts}</svg>')
