"""Placed tables that carry on, headings per table, shapes that hold any block, copying with contents."""

import pytest

from formwork.core.blocks import Column, ShapeBlock, TableBlock, TextBlock, block_from_dict
from formwork.core.model import Document, Page
from formwork.core.pages import new_frame, rectangle


def _doc(repeat: bool, rows: int = 60, top: float = 200.0):
    table = TableBlock(columns=[Column("HEADAA"), Column("Total", "number", formula="=1+1")], repeat_header=repeat)
    for i in range(rows):
        table.add_row([f"item{i:02d}", None])
    table.set_total(1, "=SUM([Total])")
    doc = Document(title="long", pages=[Page([TextBlock(text="word " * 900), table])])
    doc.layout.pages = {"1": {"frames": [new_frame(rectangle(70, top, 140, top + 10), wrap=True, outline=False,
                                                   pad_in=0, pad_out=1.5, block=table.id)]}}
    return doc


def _pages(doc):
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf

    pdf = open_pdf(render_pdf(doc))
    return [pdf.get_page(n) for n in range(pdf.get_n_pages())]


@pytest.mark.parametrize("repeat", [True, False])
def test_a_placed_table_carries_on_with_or_without_headings(repeat):
    pages = [p.get_text() for p in _pages(_doc(repeat))]
    holding = [i for i, text in enumerate(pages) if "item" in text]
    assert len(holding) >= 2
    all_text = "".join(pages)
    assert all(all_text.count(f"item{i:02d}") == 1 for i in range(60))  # every row once, none lost
    assert all_text.count("HEADAA") == (len(holding) if repeat else 1)
    assert pages[holding[-1]].count("120") == 1  # the formula total, once, at the end


def test_page_text_never_runs_over_a_table_that_carries_on():
    mm = 25.4 / 72
    for page in _pages(_doc(True))[:2]:
        text, (_ok, boxes) = page.get_text(), page.get_text_layout()
        rows = [boxes[text.index(w)] for w in ("item", "HEADAA") if w in text]
        if not rows:
            continue
        top = min(r.y1 for r in rows) * mm
        last = max(boxes[i].y2 for i in range(len(text)) if text.startswith("item", i)) * mm
        for i in range(len(text)):
            if text.startswith("word", i):
                x, y = boxes[i].x1 * mm, (boxes[i].y1 + boxes[i].y2) / 2 * mm
                assert not (71 < x < 138 and top + 1 < y < last - 1), (x, y)


def test_a_flowing_table_follows_the_same_choice():
    table = TableBlock(columns=[Column("HEADAA")], repeat_header=False)
    for i in range(80):
        table.add_row([f"item{i:02d}"])
    pages = _pages(Document(title="f", pages=[Page([table])]))
    assert len(pages) >= 2 and "".join(p.get_text() for p in pages).count("HEADAA") == 1
    table.repeat_header = True
    assert "".join(p.get_text() for p in _pages(Document(title="f", pages=[Page([table])]))).count("HEADAA") == len(pages)


def test_a_saved_shape_keeps_its_block_and_formulas_only_when_asked():
    doc = _doc(True, rows=2)
    table = doc.pages[0].blocks[1]
    frame = doc.layout.pages["1"]["frames"][0]
    full = block_from_dict(ShapeBlock(frame={**frame, "block": ""}, held=table.to_dict()).to_dict())
    inside = block_from_dict(full.held)
    assert inside.columns[1].formula == "=1+1" and inside.totals and inside.rows[0][1] == "=1+1"
    assert "item00" in full.search_text() and block_from_dict(full.cleared().to_dict()).held["rows"] == []
    bad = block_from_dict({**full.to_dict(), "held": {"type": "shape"}})
    assert bad.held == {}


@pytest.mark.parametrize("orientation", ["portrait", "landscape"])
def test_a_long_paragraph_beside_something_starts_on_its_first_sheet(orientation):
    """It used to jump whole to the second sheet, leaving the first one bare."""
    doc = _doc(True, rows=30, top=60.0)
    doc.layout.orientation = orientation
    pages = [p.get_text() for p in _pages(doc)]
    assert pages[0].count("word") > 150, pages[0].count("word")
    assert sum(text.count("word") for text in pages) == 900  # nothing lost or printed twice


def test_romanian_ocr_uses_comma_letters():
    from formwork.ocr.backend import _letters

    assert _letters("Asociaţia chiriaş", "ron+eng") == "Asociația chiriaș"
    assert _letters("Şişli", "tur") == "Şişli"


def test_a_heading_runs_on_both_sides_of_a_picture():
    from formwork.core.blocks import HeaderBlock
    from formwork.core.elements import new_picture
    from tests.test_wrap import PNGS, _characters as characters

    from formwork.render.pdf import render_pdf

    doc = Document(title="h", pages=[Page([HeaderBlock(text="wide heading words " * 12)])])
    doc.pictures = [new_picture(PNGS["opaque"], "image/png", 1, 80, 14, 40, 1.0, filled_only=False, wrap="box")]
    chars = [c for c in characters(render_pdf(doc)) if c[2] < 45]
    assert any(c[3] < 78 for c in chars) and any(c[1] > 122 for c in chars)
    assert not [c for c in chars if 81 < (c[1] + c[3]) / 2 < 119 and c[2] < 50]


def test_a_paragraph_in_a_shape_carries_on_to_the_next_sheet():
    text = TextBlock(text=" ".join(f"w{i:04d}" for i in range(600)))
    doc = Document(title="p", pages=[Page([TextBlock(text="top"), text])])
    doc.layout.pages = {"1": {"frames": [new_frame(rectangle(40, 200, 120, 210), wrap=True, outline=False, pad_in=0,
                                                   block=text.id)]}}
    pages = [p.get_text() for p in _pages(doc)]
    assert len(pages) >= 2 and "w0000" in pages[0] and "w0599" in pages[-1]
    every = " ".join(pages)
    assert all(every.count(f"w{i:04d}") == 1 for i in range(600))
