"""Shapes, picture look, folders, partial saves, numbering and margin overrides."""

import base64
import io

import pytest

from formwork.core.blocks import Column, ShapeBlock, TableBlock, TextBlock
from formwork.core.elements import clean_picture, new_picture
from formwork.core.library import Library, SavedBlock
from formwork.core.model import Document, Layout, Page, block_from_dict
from formwork.core.pages import new_frame, obstacles, rectangle

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def test_folders_hold_items_and_give_them_back():
    lib = Library()
    folder = lib.add_folder("document", " Water ")
    lib.move_to_folder(["a", "b"], folder)
    assert lib.list_folders("document") == [(folder, "Water")] and lib.list_folders("block") == []
    lib.move_to_folder(["a"], None)
    assert lib.filing() == {"b": folder}
    lib.delete_folder(folder)
    assert lib.filing() == {} and lib.list_folders("document") == []


def test_part_of_a_block_keeps_its_formatting():
    text = TextBlock(text="one two three", runs=[[4, 7, "b"]], color="#ff0000", font="serif")
    part = text.part(4, 13)
    assert (part.text, part.runs, part.color, part.font) == ("two three", [[0, 3, "b"]], "#ff0000", "serif")
    table = TableBlock(columns=[Column("a"), Column("b", "number"), Column("c")], rows=[["1", "2", "3"], ["4", "5", "6"]],
                       totals={"1": "=SUM([b])"})
    whole = table.part(0, 1, 1, 2)
    assert [c.name for c in whole.columns] == ["b", "c"] and whole.rows == [["2", "3"], ["5", "6"]] and whole.totals == {"0": "=SUM([b])"}
    assert table.part(1, 0, 1, 0).rows == [["4"]] and table.part(1, 0, 1, 0).totals == {}


def test_shapes_push_page_text_out_and_survive_loading_and_saving():
    frame = new_frame(rectangle(20, 30, 80, 90), wrap=True, pad_out=5, line=1.2, text="in",
                      image={"mime": "image/png", "data": base64.b64encode(PNG).decode()}, zoom=2)
    pages = {"2": {"frames": [frame]}}
    (hole,) = obstacles(pages, [])
    assert (hole["sheet"], hole["x"], hole["pad"], hole["wrap"]) == (2, 20, 5, "shape") and hole["shape"][5] == [0.0, 1.0]
    assert obstacles({"1": {"frames": [new_frame(rectangle(0, 0, 9, 9))]}}, []) == []  # old shapes don't move text
    lib = Library()
    saved = SavedBlock("spot", ShapeBlock(frame=frame))
    lib.save_block(saved)
    back = lib.load_block(saved.id).block
    assert back.frame["line"] == 1.2 and back.frame["image"]["mime"] == "image/png" and back.cleared().frame["text"] == ""
    assert block_from_dict({"type": "shape", "frame": {"points": "junk"}}).frame == {}


def test_picture_look_is_clamped_and_printed():
    from formwork.render.overlay import picture_svg

    made = new_picture(PNG, "image/png", 1, 10, 10, 40, 1)
    p = clean_picture({**made, "radius": 4, "frame": 99, "free": True, "color": "red\"/>"})
    assert (p["radius"], p["frame"], p["color"], p["pad"]) == (4, 10, "#000000", 3.0)
    svg = picture_svg(p)
    assert "clipPath" in svg and 'preserveAspectRatio="none"' in svg and 'stroke-width="10.00"' in svg


def test_numbers_start_where_the_document_says_and_full_sheets_get_them():
    pypdf = pytest.importorskip("pypdf")
    from formwork.core.exact import ExactBlock
    from formwork.core.templates import builtin
    from formwork.render.css import first_numbered
    from formwork.render.pdf import render_pdf

    cover = builtin("cover")
    assert first_numbered(Layout(), cover) == 2 and first_numbered(Layout(number_from=1), cover) == 1
    exact = ExactBlock(items=[{"kind": "text", "x": 20, "y": 30, "w": 100, "size": 11, "text": "Imported", "bold": False}])
    exact.sanitize()
    from formwork.core.pages import default_number

    doc = Document(title="n", pages=[Page([exact]), Page([TextBlock(text="two")])], layout=Layout(number=default_number(210, 297)))
    first = pypdf.PdfReader(io.BytesIO(render_pdf(doc))).pages[0].extract_text()
    assert "1" in first.replace("Imported", "")


def test_text_flows_around_a_shape_in_print():
    pytest.importorskip("pypdf")
    from formwork.render.pdf import render_pdf
    from tests.test_wrap import WORDS, _characters

    frame = new_frame(rectangle(15, 15, 110, 90), wrap=True, pad_out=4)
    doc = Document(title="w", pages=[Page([TextBlock(text=WORDS * 2)])], layout=Layout(pages={"1": {"frames": [frame]}}))
    inside = [c for c in _characters(render_pdf(doc)) if c[0] == 0 and c[1] < 108 and 18 < (c[2] + c[4]) / 2 < 88]
    assert not inside, inside[:5]


def test_smoothing_a_closed_outline_keeps_its_size():
    from formwork.core.pages import box_of, smooth_outline

    rough = [[40, 80], [70, 75], [100, 90], [90, 130], [55, 135], [35, 105]]
    for amount in (0, 40, 100):
        _x, _y, w, h = box_of(smooth_outline(rough, amount))
        assert w > 52 and h > 48, (amount, w, h)
