"""Drawn signatures: cleaning, smoothing, SVG and printing."""

from xml.dom.minidom import parseString

from formwork.core.blocks import SignatureBlock
from formwork.core.model import Document, Page, block_from_dict
from formwork.core.modes import resolve
from formwork.core.signature import bounds, clean_drawing, smooth, to_svg
from formwork.render.html import render_html

DRAWING = {"strokes": [[[10, 50], [20, 20], [30, 60], [40, 25], [50, 55]], [[60, 40]]], "smooth": 3, "thickness": 2.0}


def test_smoothing_keeps_the_ends_and_evens_out_the_middle():
    points = [[0, 0], [10, 20], [20, 0], [30, 20], [40, 0]]
    out = smooth(points, 4)
    assert out[0] == (0, 0) and out[-1] == (40, 0) and len(out) == 5
    assert max(y for _, y in out) < 20
    assert smooth(points, 0) == [(float(x), float(y)) for x, y in points]


def test_svg_is_well_formed_and_cropped_to_the_ink():
    svg = to_svg(clean_drawing(DRAWING))
    dom = parseString(svg)
    assert dom.documentElement.tagName == "svg" and len(dom.getElementsByTagName("path")) == 2
    x, y, w, h = bounds(clean_drawing(DRAWING))
    assert x < 10 and w < 70 and f'viewBox="{x:.1f} {y:.1f} {w:.1f} {h:.1f}"' in svg


def test_untrusted_drawings_are_dropped_or_clamped():
    assert clean_drawing({"strokes": []}) is None and clean_drawing("x") is None
    d = clean_drawing({"strokes": [[[1e9, "a"], [1, 2], 5]], "smooth": 99, "thickness": '"/><script>'})
    assert d["strokes"] == [[[5000.0, 0.0], [1.0, 2.0]]] and d["smooth"] == 10 and d["thickness"] == 2.6
    block = block_from_dict({"type": "signature", "labels": ["A"], "drawings": [{"strokes": "no"}, DRAWING]})
    assert block.drawings == [None]


def test_filled_copy_prints_the_signature_and_blank_does_not():
    block = SignatureBlock(labels=["Me", "You"])
    block.set_drawing(1, clean_drawing(DRAWING))
    doc = Document(title="s", pages=[Page([block])])
    assert render_html(resolve(doc, "filled")).count("data:image/svg+xml;base64,") == 1
    assert "data:image/svg" not in render_html(resolve(doc, "blank"))
    assert block.cleared().drawings == []
