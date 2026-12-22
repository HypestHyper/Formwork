"""Exact-copy pages: the block, how it prints, and building one from a picture."""

import io
from pathlib import Path

import pytest

from formwork.core import exact as _registered  # noqa: F401
from formwork.core.exact import ExactBlock
from formwork.core.model import Document, Page, block_from_dict
from formwork.core.modes import resolve
from formwork.ocr import language
from formwork.render.html import render_html


def _block():
    table = {"type": "table", "columns": [{"name": "Room", "width": 40}, {"name": "Qty", "kind": "number", "width": 20}],
             "rows": [["Kitchen", "2"], ["Bath", "3"]], "totals": {"1": "=SUM([Qty])"}}
    return ExactBlock(items=[
        {"kind": "text", "x": 10, "y": 10, "w": 30, "size": 11, "text": "Name:", "bold": True},
        {"kind": "field", "x": 42, "y": 10, "w": 50, "size": 11, "value": "Ana Pop"},
        {"kind": "line", "x": 42, "y": 15, "w": 50, "h": 0.3},
        {"kind": "image", "x": 10, "y": 80, "w": 20, "h": 10, "png": "aGk=", "filled_only": True},
        {"kind": "table", "x": 10, "y": 30, "w": 60, "h": 32, "size": 10, "table": table, "rows_mm": [8, 8, 8, 8],
         "head_align": ["left", "center"], "body_align": ["left", "right"], "printed": [[0, 0], [1, 0]]},
    ])


def test_filled_copy_shows_values_and_blank_copy_keeps_only_what_is_printed():
    doc = Document(title="x", pages=[Page([_block()])])
    filled, blank = (render_html(resolve(doc, mode)) for mode in ("filled", "blank"))
    for text in ("Ana Pop", "Kitchen", ">5<", "data:image/png", "left:42.00mm"):
        assert text in filled
    assert "Name:" in blank and "Kitchen" in blank and "x-line" in blank
    for gone in ("Ana Pop", "data:image/png", ">5<", ">2<"):
        assert gone not in blank


def test_round_trip_and_hostile_values_are_dropped_or_clamped():
    again = block_from_dict(_block().to_dict())
    assert again.items == block_from_dict(again.to_dict()).items and len(again.items) == 5
    bad = block_from_dict({"type": "exact", "width_mm": "wide", "items": [
        {"kind": "text", "x": float("nan"), "y": 10**9, "w": -3, "size": 5000, "text": 7},
        {"kind": "image", "x": 0, "y": 0, "w": 1, "h": 1, "png": '"><script>'},
        {"kind": "table", "table": "nope"}, {"kind": "script"}, "junk"]})
    assert bad.width_mm == 210 and len(bad.items) == 1
    item = bad.items[0]
    assert item["x"] == 0 and item["y"] == 1000 and item["w"] == 0.1 and item["size"] == 96 and item["text"] == ""


def test_empty_copy_forgets_what_was_written_in():
    empty = _block().cleared()
    assert [i["value"] for i in empty.items if i["kind"] == "field"] == [""]
    assert not [i for i in empty.items if i["kind"] == "image"]
    table = next(i for i in empty.items if i["kind"] == "table")["table"]
    assert table["rows"] == [["Kitchen", None], ["Bath", None]]
    assert "Ana Pop" in _block().search_text() and "Kitchen" in _block().search_text()


def test_language_is_chosen_among_the_allowed_ones():
    ro = "Vă facem cunoscut că în urma citirii contoarelor de apă instalate în apartament".split()
    assert language.detect(ro, ["ron", "eng", "deu", "spa"]) == "ron"
    assert language.detect("the meter of the flat is on the wall and for that".split(), ["ron", "eng"]) == "eng"
    assert language.detect(["12", "34"], ["ron", "eng"]) is None


def test_a_picture_becomes_boxes_in_the_same_places():
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw

    from formwork.importer import import_form
    from formwork.ocr.backend import OcrWord

    img = Image.new("L", (1700, 2404), 255)  # A4 proportions: 1 px is 210/1700 mm
    draw = ImageDraw.Draw(img)

    def blob(x, y, w, h=24):
        for k in range(x, x + w, 14):          # something letter-like where the "word" is
            draw.rectangle((k, y, k + 7, y + h), fill=0)

    words = [OcrWord("Invoice", 170, 200, 150, 28, 96), OcrWord("Name", 170, 400, 100, 26, 96),
             OcrWord("Ana", 330, 398, 60, 26, 95)]
    for w in words:
        blob(w.x, w.y, w.w, w.h)
    draw.line((300, 432, 900, 432), fill=0, width=3)                       # the line "Ana" is written on
    draw.line([(1000, 600), (1060, 520), (1090, 640), (1180, 540), (1260, 610)], fill=0, width=8)  # a scribble
    out = io.BytesIO()
    img.save(out, "PNG")

    class Backend:
        def available(self): return True
        def pick_languages(self, langs): return langs
        def recognize_words(self, image, langs): return list(words)

    doc = import_form(out.getvalue(), "image/png", Backend(), "eng", name="scan").document
    block = doc.pages[0].blocks[0]
    assert block.type == "exact" and doc.layout.page_size == "A4"
    per_px = 210 / 1700
    by_kind = lambda k: [i for i in block.items if i["kind"] == k]  # noqa: E731
    invoice = next(i for i in by_kind("text") if i["text"] == "Invoice")
    assert abs(invoice["x"] - 170 * per_px) < 0.5 and abs(invoice["y"] - 200 * per_px) < 3
    assert [f["value"] for f in by_kind("field")] == ["Ana"] and len(by_kind("line")) >= 1
    # the label ends before its line starts and sits above it, not on it
    from formwork.importer.exact import BASELINE, advance

    line = by_kind("line")[0]
    for item in [i for i in by_kind("text") if i["text"] == "Name"] + by_kind("field"):
        size_mm = item["size"] * 25.4 / 72
        assert item["y"] + BASELINE * size_mm < line["y"] - 0.2
        if item["kind"] == "text":
            assert item["x"] + advance(item["text"]) * size_mm <= line["x"] + 0.2
    picture = by_kind("image")[0]
    assert picture["x"] <= 1000 * per_px + 1 and picture["x"] + picture["w"] >= 1260 * per_px - 1
    assert len(render_html(resolve(doc, "filled"))) > 500


def test_the_chosen_reading_language_is_respected():
    from formwork.ocr.pipeline import ocr_document

    assert language.plan("auto", "ron+eng+deu") == ("ron+eng+deu", True)
    assert language.plan("mixed", "ron+eng+deu") == ("ron+eng+deu", False)
    assert language.plan("fra", "ron+eng") == ("fra", False)

    used = []

    class Backend:
        def available(self): return True
        def pick_languages(self, langs): return langs
        def recognize(self, image, langs):
            used.append(langs)
            return "Vă facem cunoscut că în urma citirii de apă în apartament"

    out = ocr_document(b"x", "image/png", Backend(), "ron+eng+deu", narrow=True)
    assert used == ["ron+eng+deu", "ron+eng"] and out.languages == "ron+eng"
    used.clear()
    ocr_document(b"x", "image/png", Backend(), "ron+eng+deu", narrow=False)
    assert used == ["ron+eng+deu"]


def test_exact_sheet_prints_edge_to_edge_and_other_blocks_keep_margins():
    from formwork.core.blocks import TextBlock
    from formwork.render.css import effective_margins

    doc = Document(title="x", pages=[Page([_block(), TextBlock(text="after the form")])])
    doc.layout.margins_mm = (0.0, 0.0, 0.0, 0.0)  # how earlier imports were saved
    html = render_html(resolve(doc, "filled"))
    assert html.count('<section class="sheet full">') == 1 and html.count('<section class="sheet">') == 1
    assert effective_margins(doc.layout, None) == (15.0, 15.0, 15.0, 15.0)


def test_dates_and_times_are_recognised():
    from formwork.core.exact import guess_format

    assert guess_format("03.12.2026") == "date" and guess_format("2026-12-03") == "date"
    assert guess_format("14:30") == "time" and guess_format("", "Data citirii") == "date"
    assert guess_format("", "Ora") == "time"
    assert guess_format("02.171815") == "text" and guess_format("12.50") == "text" and guess_format("1211") == "text"


def test_large_language_files_are_preferred_when_chosen(tmp_path, monkeypatch):
    import hashlib
    import io

    from formwork.ocr import tessdata
    from formwork.ocr.backend import TesseractCli

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    payload = b"large model"
    monkeypatch.setitem(tessdata.BEST_FILES, "ron", (len(payload), hashlib.sha256(payload).hexdigest()))
    seen = []

    def opener(url, timeout=0):
        seen.append(url)
        return io.BytesIO(payload)

    path = tessdata.download("ron", opener=opener, quality=tessdata.BEST)
    assert "tessdata_best/" in seen[0] and path.parent.name == "tessdata-best"
    tessdata.user_dir().mkdir(parents=True, exist_ok=True)
    (tessdata.user_dir() / "ron.traineddata").write_bytes(b"small")

    backend = TesseractCli()
    backend._langs, backend._system, backend._system_dir = {"ron"}, set(), None
    for best, expect in ((True, payload), (False, b"small")):
        backend.best = best
        folder = backend._dir_args("ron")[1]
        assert (Path(folder) / "ron.traineddata").read_bytes() == expect
    tessdata.remove("ron")
    assert not tessdata.user_languages() and not tessdata.user_languages(tessdata.BEST)


def test_margin_lines_carry_what_is_inside_and_leave_what_is_outside():
    from formwork.core.exact import ExactBlock
    from formwork.ui.page.sheet import moved_margin

    def text(y, t):
        return {"kind": "text", "x": 20, "y": y, "w": 60, "size": 10, "text": t, "bold": False}

    block = ExactBlock(items=[text(20, "a"), text(60, "b")])
    block.sanitize()
    tall = block.extent(block.items[1])[3] - 60
    top, right, bottom, left = block.content_margins()
    block.box = [top, right, bottom, left]
    block.items.append(text(250, "outside"))
    ys = lambda: [i["y"] for i in block.items]  # noqa: E731

    block.set_box((50, right, bottom, left))                     # top down: the content goes with it
    assert ys() == [50, 90, 250] and abs(block.box[2] - (block.height_mm - 90 - tall)) < 0.1
    block.set_box((20, *block.box[1:]))                          # and back up
    assert ys() == [20, 60, 250]
    block.set_box((20, right, 100, left))                        # bottom line far below the content: nothing moves
    assert ys() == [20, 60, 250] and block.box[2] == 100
    block.set_box((20, right, block.height_mm - 40, left))       # pushed into content that can't go higher
    assert ys() == [20, 60, 250] and abs(block.box[2] - (block.height_mm - 60 - tall)) < 0.1
    # on an imported page a line may go as far as the content lets it, not just 100 mm
    assert moved_margin((20, 15, 20, 15), 2, 0, -180, 210, 297, 1000)[2] == 200
