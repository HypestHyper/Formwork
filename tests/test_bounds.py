"""Text shapes, per-page margins, movable page numbers and export switches, checked on the printed PDF."""

import io

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Poppler", "0.18")
pypdf = pytest.importorskip("pypdf")

from formwork.core.blocks import Column, FieldBlock, TableBlock, TextBlock  # noqa: E402
from formwork.core.elements import new_picture  # noqa: E402
from formwork.core.model import Document, Layout, Page  # noqa: E402
from formwork.core.pages import (box_of, circle, default_number, ellipse, fitted, frames_for, new_frame,  # noqa: E402
                                 rectangle, simplify, spans_at)
from formwork.core.templates import builtin  # noqa: E402
from formwork.render.frames import lay_frames  # noqa: E402
from formwork.render.options import ExportOptions  # noqa: E402
from formwork.render.pdf import render_pdf  # noqa: E402
from tests.test_wrap import PNGS, WORDS, _characters  # noqa: E402


def _inside(char, shape, slack=0.8):
    _n, x0, y0, x1, y1 = char
    return any(a - slack <= x0 and x1 <= b + slack for a, b in spans_at(shape, (y0 + y1) / 2))


SHAPES = {
    "circle": circle(20, 30, 120, 130),
    "ellipse": ellipse(5, 30, 205, 230),
    "triangle": [[105, 5], [205, 260], [5, 260]],
    "L shape": [[8, 8], [90, 8], [90, 140], [200, 140], [200, 285], [8, 285]],
    "freehand": simplify([[40, 40], [120, 30], [180, 80], [150, 140], [185, 220], [100, 260], [30, 200], [60, 120]]),
}


@pytest.mark.parametrize("name", list(SHAPES))
@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_text_stays_inside_its_shape_up_to_the_paper_edge(name, align):
    doc = Document(title="s", pages=[Page([])])
    doc.layout.pages = {"1": {"frames": [new_frame(SHAPES[name], text=WORDS * 40, align=align, valign="top")]}}
    chars = list(_characters(render_pdf(doc)))
    assert len(chars) > 150
    assert [c for c in chars if not _inside(c, SHAPES[name])] == []


def test_several_circles_each_with_their_own_text_and_overflow_can_chain():
    left, right = circle(5, 5, 100, 100), circle(110, 5, 205, 100)
    doc = Document(title="c", pages=[Page([])])
    doc.layout.pages = {"1": {"frames": [new_frame(left, text="ALPHA words"), new_frame(right, text="BRAVO words")]}}
    chars = list(_characters(render_pdf(doc)))
    assert chars and all(_inside(c, left) or _inside(c, right) for c in chars)
    text = pypdf.PdfReader(io.BytesIO(render_pdf(doc))).pages[0].extract_text()
    assert "ALPHA" in text and "BRAVO" in text
    long = " ".join(f"w{i}" for i in range(420))
    first = new_frame(left, text=long, continues=True, valign="top")
    second = new_frame(right, text="", valign="top")
    a, b = lay_frames([first, second])
    words = " ".join(l.text for l in a.lines + b.lines).split()
    assert b.lines and words == long.split()[: len(words)]                       # carries on where it stopped
    assert (len(words) == 420) == (not b.overflow)
    alone = lay_frames([new_frame(left, text=long)])[0]
    assert alone.overflow and not alone.lines[-1].text.endswith("w419")
    middle = lay_frames([new_frame(left, text="one short line")])[0]
    y = middle.lines[0].y / (96 / 25.4)
    assert 40 < y < 58                                                           # in the middle of the circle


def test_shapes_on_every_page_can_be_overridden_per_page():
    doc = Document(title="p", pages=[Page([TextBlock(text="a")]), Page([TextBlock(text="b")]), Page([TextBlock(text="c")])])
    every = new_frame(rectangle(10, 250, 200, 280), text="EVERYWHERE")
    doc.layout.pages = {"all": {"frames": [every]}, "2": {"frames": [new_frame(circle(50, 50, 120, 120), text="TWO")]},
                        "3": {"free": True}}
    texts = [p.extract_text() for p in pypdf.PdfReader(io.BytesIO(render_pdf(doc))).pages]
    assert "EVERYWHERE" in texts[0] and "EVERYWHERE" in texts[1] and "TWO" in texts[1] and "EVERYWHERE" not in texts[2]
    assert [f["text"] for f in frames_for(doc.layout.pages, 2)] == ["EVERYWHERE", "TWO"]
    assert Document.from_dict(doc.to_dict()).layout.pages == doc.layout.pages and "TWO" in doc.search_text()
    assert Layout.from_dict({"pages": {"x": {"frames": 1}, "1": {"frames": [{"points": [[1, 2]]}], "number": "?"}}}).pages == {}


def test_one_page_can_have_its_own_margins():
    doc = Document(title="m", pages=[Page([TextBlock(text=WORDS * 6)]), Page([TextBlock(text=WORDS * 6)]),
                                     Page([TextBlock(text=WORDS * 6)])])
    doc.layout.pages = {"2": {"margins": [60, 70, 20, 10]}}
    chars = list(_characters(render_pdf(doc, letterhead=builtin("letterhead"))))
    body = lambda n: [c for c in chars if c[0] == n and 40 < c[2] < 250]
    second = [c for c in body(1) if c[2] > 59]
    assert min(c[1] for c in second) < 11 and max(c[3] for c in second) <= 140.5      # narrower and further left
    assert max(c[3] for c in body(0)) > 170 and max(c[3] for c in body(2)) > 170


def test_page_numbers_move_and_can_exist_without_a_template():
    doc = Document(title="n", pages=[Page([TextBlock(text="a")]), Page([TextBlock(text="b")])])
    doc.layout.number = default_number(210, 297)
    doc.layout.number["x"], doc.layout.number["y"] = 10.0, 10.0
    doc.layout.pages = {"2": {"number": [160.0, 285.0]}}
    chars = list(_characters(render_pdf(doc)))
    top = [c for c in chars if c[2] < 14]
    assert top and all(c[0] == 0 for c in top) and min(c[1] for c in top) > 15
    assert any(c[0] == 1 and c[1] > 165 and c[2] > 280 for c in chars)
    moved = Document(title="m", pages=[Page([TextBlock(text="a")])])
    moved.layout.pages = {"1": {"number": [5.0, 5.0]}}
    assert any(c[2] < 12 for c in _characters(render_pdf(moved, letterhead=builtin("numbered"))))


def test_resizing_keeps_the_outline_shape():
    shape = fitted(circle(10, 10, 50, 50), 100, 100, 80, 80)
    assert box_of(shape) == pytest.approx((100, 100, 80, 80), abs=0.05)
    assert box_of(circle(60, 60, 20, 40)) == pytest.approx((20, 20, 40, 40), abs=0.05)   # dragged up and left


def test_export_switches_leave_things_out_without_touching_the_document():
    lh = builtin("letterhead")
    table = TableBlock(columns=[Column("A")])
    doc = Document(title="e", pages=[Page([TextBlock(text="BODY"), table, FieldBlock(label="L", value="v")]),
                                     Page([TextBlock(text="SECOND")])],
                   pictures=[new_picture(PNGS["circle"], "image/png", 1, 120, 200, 30, 1.0, filled_only=True),
                             new_picture(PNGS["opaque"], "image/png", 1, 40, 200, 30, 1.0, filled_only=False)])
    before = doc.to_dict()

    def pages(**options):
        data = render_pdf(doc, letterhead=lh, options=ExportOptions(**options))
        return pypdf.PdfReader(io.BytesIO(data)).pages

    everything = pages()
    assert "Your organisation" in everything[0].extract_text() and "1 / 2" in everything[0].extract_text()
    assert len(everything[0].images) == 2
    bare = pages(template=False, numbers=False)
    assert "Your organisation" not in bare[0].extract_text() and "/ 2" not in bare[0].extract_text()
    assert len(pages(signatures=False)[0].images) == 1 and len(pages(photos=False, signatures=False)[0].images) == 0
    only = pages(pages=(2,))
    assert len(only) == 1 and "SECOND" in only[0].extract_text() and "2 / 2" in only[0].extract_text()
    with pytest.raises(ValueError):
        pages(pages=())
    assert doc.to_dict() == before


def test_words_in_a_shape_can_be_formatted():
    from formwork.core.richtext import toggle_words
    from formwork.core.pages import set_frame_text
    from formwork.render.overlay import frames_svg

    assert toggle_words([], True, 0, 3, "b", 7) == ([[3, 7, "b"]], False)   # un-bold part of a bold box
    frame = new_frame(rectangle(10, 10, 100, 60), text="one two three", runs=[[4, 7, "b"], [8, 13, "u"], [0, 99, "x"]])
    assert frame["runs"] == [[4, 7, "b"], [8, 13, "u"]]
    svg = frames_svg(lay_frames([frame]))
    assert 'font-weight="bold">two</text>' in svg and ">three</text><path" in svg
    set_frame_text(frame, "zero one two three")
    assert frame["runs"][0] == [9, 12, "b"]
    # what carries into the next shape keeps its bold
    first = new_frame(rectangle(10, 10, 60, 22), text="word " * 40, runs=[[195, 199, "b"]], continues=True)
    laid = lay_frames([first, new_frame(rectangle(10, 40, 190, 200))])[1]
    (a, b, _k), = laid.runs
    assert 0 <= a < b and b - a == 4
