"""Sizes for drawing a page on screen. GTK-free so the arithmetic is testable.

One printed millimetre is `PX_PER_MM * zoom` screen pixels; one point of text is 96/72 px at 100 %.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...core.model import Layout, Letterhead, safe_font_family
from ...render.css import effective_margins, page_dims_mm

PX_PER_MM = 96 / 25.4
PT_TO_PX = 96 / 72
MIN_ZOOM, MAX_ZOOM = 0.4, 2.0
ZOOM_STEPS = (0.5, 0.67, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)


@dataclass(frozen=True)
class PageMetrics:
    width_mm: float
    height_mm: float
    margins_mm: tuple[float, float, float, float]  # top right bottom left
    font_family: str
    font_pt: float
    zoom: float = 1.0

    @classmethod
    def for_document(cls, layout: Layout, letterhead: Letterhead | None, zoom: float = 1.0) -> "PageMetrics":
        w, h = page_dims_mm(layout)
        return cls(w, h, effective_margins(layout, letterhead),
                   safe_font_family(letterhead.font_family) if letterhead else "sans-serif",
                   letterhead.font_size_pt if letterhead else 10.5, clamp_zoom(zoom))

    def px(self, mm: float) -> int:
        return round(mm * PX_PER_MM * self.zoom)

    def font_px(self, pt: float) -> float:
        return pt * PT_TO_PX * self.zoom

    @property
    def page_w(self) -> int:
        return self.px(self.width_mm)

    @property
    def page_h(self) -> int:
        return self.px(self.height_mm)

    @property
    def content_w(self) -> int:
        t, r, b, l = self.margins_mm
        return self.px(self.width_mm - l - r)

    def css(self, scope: str = "") -> str:
        """Scaled rules for the paper. Static look (white, black text) lives in the main stylesheet.

        `scope` is the style class of one canvas: style providers apply to the whole display, so without it
        the zoom of one tab would restyle the pages of all the others."""
        css = self._rules()
        if not scope:
            return css
        out = []
        for line in css.splitlines():
            if "{" in line:
                selectors, _, body = line.partition("{")
                line = ", ".join(f".{scope} {s.strip()}" for s in selectors.split(",")) + " {" + body
            out.append(line)
        return "\n".join(out)

    def _rules(self) -> str:
        t, r, b, l = (self.px(m) for m in self.margins_mm)
        f = self.font_px(self.font_pt)
        fam = self.font_family
        return f"""
.pg-paper {{ min-width: {self.page_w}px; min-height: {self.page_h}px; }}
.pg-paper {{ font-family: {fam}, "Noto Sans", "DejaVu Sans", sans-serif; font-size: {f:.2f}px; }}
.pg-body {{ padding: {t}px {r}px {b}px {l}px; }}
.pg-text, .pg-text text, .pg-entry, .pg-entry text, textview.pg-text text {{ font-size: {f:.2f}px; }}
.pg-small, .pg-small text {{ font-size: {f * 0.82:.2f}px; }}
.pg-large, .pg-large text {{ font-size: {f * 1.2:.2f}px; }}
.pg-h1, .pg-h1 text {{ font-size: {f * 1.6:.2f}px; font-weight: 700; }}
.pg-h2, .pg-h2 text {{ font-size: {f * 1.3:.2f}px; font-weight: 700; }}
.pg-h3, .pg-h3 text {{ font-size: {f * 1.1:.2f}px; font-weight: 700; }}
.pg-cell, .pg-cell text {{ font-size: {f:.2f}px; }}
entry.pg-entry.pg-cell {{ padding: 1px {round(1.8 * PX_PER_MM * self.zoom)}px; min-height: {round(f * 1.35 + 2.61 * PX_PER_MM * self.zoom) - 3}px; }}
entry.pg-h1 {{ margin-bottom: -{round(f * 1.6 * 0.16)}px; }}  /* print sets headings tighter (line height 1.2) */
entry.pg-h2 {{ margin-bottom: -{round(f * 1.3 * 0.16)}px; }}
entry.pg-h3 {{ margin-bottom: -{round(f * 1.1 * 0.16)}px; }}
.pg-table-title {{ margin-bottom: {max(0, self.px(1.5) - 2)}px; }}
.pg-grid {{ margin-bottom: {max(0, self.px(1.0))}px; }}  /* print leaves 4 mm under a table, 3 mm elsewhere */
entry.pg-x, entry.pg-x text {{ font-size: 3px; }}
.pg-body.pg-bleed {{ padding: 0; }}
.pg-first-gap {{ margin-top: -{max(4, self.px(3.0) - 3)}px; }}
menubutton.pg-datepicker > button {{ font-size: {f:.2f}px; padding: 0 2px; min-width: 0; }}
menubutton.pg-datepicker .icon {{ font-size: {f * 1.1:.2f}px; min-width: {round(f * 1.1)}px; }}
"""


def clamp_zoom(z: float) -> float:
    return max(MIN_ZOOM, min(MAX_ZOOM, z))


def fit_zoom(available_px: int, width_mm: float, gutter_px: int = 48) -> float:
    """Zoom at which a page of `width_mm` fills `available_px` minus a gutter."""
    page_px_at_100 = width_mm * PX_PER_MM
    return clamp_zoom((available_px - gutter_px) / page_px_at_100)


def step_zoom(current: float, direction: int) -> float:
    """Next preset above (+1) or below (-1) `current`."""
    if direction > 0:
        return next((z for z in ZOOM_STEPS if z > current + 0.01), ZOOM_STEPS[-1])
    return next((z for z in reversed(ZOOM_STEPS) if z < current - 0.01), ZOOM_STEPS[0])
