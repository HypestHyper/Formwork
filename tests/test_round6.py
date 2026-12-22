"""Nested folders, folders in the export, shapes on exact copies."""

from formwork.core.library import Library
from formwork.core.model import Document


def test_folders_nest_and_travel_with_the_export(tmp_path):
    lib = Library(tmp_path / "a.db")
    outer = lib.add_folder("documents", "Outer")
    inner = lib.add_folder("documents", "Inner", outer)
    doc = Document(title="d")
    lib.save_document(doc)
    lib.move_to_folder([doc.id], inner)
    assert dict(lib.list_folders("documents"))[inner] == "Outer / Inner"
    assert not lib.move_folder(outer, inner) and not lib.move_folder(outer, outer)

    other = Library(tmp_path / "b.db")
    other.import_bundle(lib.export_bundle())
    assert dict(other.list_folders("documents"))[inner] == "Outer / Inner" and other.filing()[doc.id] == inner

    lib.delete_folder(inner)
    assert lib.filing()[doc.id] == outer
    lib.delete_folder(outer)
    assert doc.id not in lib.filing() and lib.list_folders("documents") == []


def test_a_shape_with_text_prints_on_an_exact_copy():
    from formwork.core.exact import ExactBlock
    from formwork.core.model import Page
    from formwork.core.pages import new_frame, rectangle
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf

    doc = Document(title="x", pages=[Page([ExactBlock()])])
    doc.layout.pages = {"1": {"frames": [new_frame(rectangle(20, 20, 120, 60), text="PENNED")]}}
    assert "PENNED" in open_pdf(render_pdf(doc)).get_page(0).get_text()


def _table_doc(x1, x2):
    from formwork.core.blocks import Column, TableBlock, TextBlock
    from formwork.core.model import Page
    from formwork.core.pages import new_frame, rectangle

    table = TableBlock(columns=[Column("QQA"), Column("QQB")])
    for _ in range(8):
        table.add_row()
    doc = Document(title="t", pages=[Page([TextBlock(text="word " * 700), table])])
    # a box much shorter than the table: text has to keep clear of what actually prints
    doc.layout.pages = {"1": {"frames": [new_frame(rectangle(x1, 60, x2, 70), wrap=True, outline=False, block=table.id)]}}
    return doc


def _characters(doc):
    from formwork.render.pdf import render_pdf
    from tests.test_wrap import _characters as characters

    pdf = render_pdf(doc)
    return [c for c in characters(pdf)]


def test_text_goes_around_a_table_in_a_shape():
    chars = _characters(_table_doc(75, 135))
    table = [c for c in chars if c[0] == 0 and 75 < c[1] < 135 and 60 < c[2] < 95]
    beside = [c for c in chars if c[0] == 0 and 65 < c[2] < 100]
    assert table and any(c[3] < 73 for c in beside) and any(c[1] > 137 for c in beside)
    # the only letters in the table's column at its height are its two headings
    assert len(table) == 6, len(table)


def test_text_goes_above_and_below_a_wide_table_and_it_returns_when_the_shape_goes():
    doc = _table_doc(20, 190)
    chars = _characters(doc)
    heading = min(c[2] for c in chars if c[0] == 0 and 60 < c[2] < 70)
    assert 60 <= heading < 70 and any(c[2] < 55 for c in chars) and any(c[2] > 130 for c in chars)
    doc.layout.pages = {}
    assert max(c[2] for c in _characters(doc) if c[0] == 0) > 130  # still printed, in the text


def test_the_screen_puts_a_held_table_on_the_page_not_in_the_text():
    import pytest

    pytest.importorskip("gi")
    from formwork.core.pages import held

    doc = _table_doc(75, 135)
    back = Document.from_dict(doc.to_dict())
    assert list(held(back.layout)) == [doc.pages[0].blocks[1].id]
    back.layout.copies_per_page = 2
    assert held(back.layout) == {}


def test_a_table_in_the_text_prints_below_a_full_width_placed_one():
    from formwork.core.blocks import Column, TableBlock, TextBlock

    doc = _table_doc(15, 195)
    later = TableBlock(columns=[Column("ZZA"), Column("ZZB")])
    later.add_row()
    doc.pages[0].blocks[0] = TextBlock(text="word " * 130)  # ends just above the placed table: no room for a table there
    doc.pages[0].blocks.append(later)
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf

    page = open_pdf(render_pdf(doc)).get_page(0)
    text = page.get_text()
    _ok, boxes = page.get_text_layout()
    at = {name: boxes[text.index(name)].y1 * 25.4 / 72 for name in ("QQA", "ZZA")}
    assert at["ZZA"] > at["QQA"] + 25, at  # below the whole placed table, not on it


def test_table_sizes_print_and_follow_rows(tmp_path):
    from formwork.core.blocks import Column, TableBlock
    from formwork.core.model import Page
    from formwork.render.pdf import render_pdf
    from formwork.ui.pdfview import open_pdf

    t = TableBlock(columns=[Column("AAA"), Column("BBB")])
    t.add_row()
    t.add_row(["CCC", ""])
    t.set_widths([20, 30])  # half the room, split 2:3
    t.set_row_height(0, 30)
    page = open_pdf(render_pdf(Document(title="s", pages=[Page([t])]))).get_page(0)
    text, (_ok, boxes) = page.get_text(), page.get_text_layout()
    at = {k: (boxes[text.index(k)].x1 * 25.4 / 72, boxes[text.index(k)].y1 * 25.4 / 72) for k in ("AAA", "BBB", "CCC")}
    assert abs((at["BBB"][0] - at["AAA"][0]) - 0.2 * 180) < 1.0  # the second column starts a fifth across (15 mm margins)
    assert at["CCC"][1] - at["AAA"][1] > 35                     # under a row dragged to 30 mm

    t.insert_row(0)
    assert t.row_mm == [0.0, 30.0] and t.row_height(1) == 30
    t.delete_row(1)
    assert t.row_mm == [0.0]
    back = TableBlock.from_dict({**t.to_dict(), "row_mm": ["x", 9999], "width_pct": -4})
    assert back.row_mm == [200.0] and back.width_pct == 10  # junk dropped, sizes clamped
