"""Text flowing around pictures: the outline of transparent PNGs, the room kept free, and the printed result."""

import io

import pytest

Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")
gi = pytest.importorskip("gi")
gi.require_version("Poppler", "0.18")

from formwork.core.blocks import FieldBlock, HeaderBlock, TableBlock, TextBlock, Column  # noqa: E402
from formwork.core.elements import new_picture  # noqa: E402
from formwork.core.model import Document, Page  # noqa: E402
from formwork.core.wrap import GAP, insets, staircases  # noqa: E402
from formwork.render.pdf import render_pdf  # noqa: E402
from formwork.ui import pagepaint  # noqa: E402
from formwork.ui.pdfview import open_pdf  # noqa: E402


def _png(draw, mode="RGBA", size=(200, 200), save=None) -> bytes:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw(ImageDraw.Draw(img))
    out = io.BytesIO()
    (img if mode == "RGBA" else img.convert(mode)).save(out, "PNG", **(save or {}))
    return out.getvalue()


INK = (200, 0, 0, 255)


def _palette_png() -> bytes:
    img = Image.new("P", (200, 200), 0)
    img.putpalette([255, 255, 255, 200, 0, 0] + [0] * 762)
    ImageDraw.Draw(img).ellipse((20, 20, 180, 180), fill=1)
    out = io.BytesIO()
    img.save(out, "PNG", transparency=0)
    return out.getvalue()


PNGS = {
    "circle": _png(lambda d: d.ellipse((0, 0, 199, 199), fill=INK)),
    "triangle": _png(lambda d: d.polygon([(0, 199), (199, 199), (0, 0)], fill=INK)),
    "padded": _png(lambda d: d.rectangle((60, 60, 139, 139), fill=INK)),          # wide transparent border
    "two parts": _png(lambda d: (d.rectangle((0, 0, 199, 40), fill=INK), d.rectangle((0, 160, 199, 199), fill=INK))),
    "grey alpha": _png(lambda d: d.ellipse((30, 0, 170, 199), fill=INK), mode="LA"),
    "palette": _palette_png(),
    "wide": _png(lambda d: d.ellipse((0, 0, 399, 99), fill=INK), size=(400, 100)),
    "opaque": _png(lambda d: d.rectangle((0, 0, 199, 199), fill=INK), mode="RGB"),
}


def test_the_outline_follows_the_transparent_background():
    circle = pagepaint.outline(PNGS["circle"])
    assert circle[len(circle) // 2] == pytest.approx([0, 1], abs=0.03)
    assert circle[0][0] > 0.3 and circle[0][1] < 0.7
    triangle = pagepaint.outline(PNGS["triangle"])
    assert triangle[0][1] < 0.1 and triangle[-1][1] > 0.97 and all(b[0] < 0.02 for b in triangle)
    padded = pagepaint.outline(PNGS["padded"])
    assert padded[0] is None and padded[-1] is None
    assert padded[len(padded) // 2] == pytest.approx([0.3, 0.7], abs=0.02)
    parts = pagepaint.outline(PNGS["two parts"])
    assert parts[len(parts) // 2] is None and parts[0] and parts[-1]
    for name in ("grey alpha", "palette", "wide"):
        shape = pagepaint.outline(PNGS[name])
        assert shape and shape[0] != pytest.approx([0, 1], abs=0.05), name
    assert pagepaint.outline(PNGS["opaque"]) == []


def test_text_goes_on_the_wider_side():
    def p(x, wrap="box"):
        return {"x": x, "y": 50.0, "w": 40.0, "h": 20.0, "wrap": wrap, "shape": []}

    left, right = staircases([p(20)], 20, 20, 170, 250)
    assert left and not right and insets(left, right, 35, 40) == (40 + GAP, 0)
    assert insets(left, right, 0, 20) == (0, 0)
    left, right = staircases([p(150)], 20, 20, 170, 250)
    assert right and not left and right[0][2] == 190 - 150 + GAP
    assert staircases([p(20, "front")], 20, 20, 170, 250) == ([], [])


def _characters(pdf: bytes):
    """(page, x0, y0, x1, y1) in mm of every visible printed character."""
    doc = open_pdf(pdf)
    mm = 25.4 / 72
    for n in range(doc.get_n_pages()):
        page = doc.get_page(n)
        text = page.get_text()
        ok, boxes = page.get_text_layout()
        for ch, r in zip(text, boxes if ok else []):
            if not ch.isspace():
                yield n, r.x1 * mm, r.y1 * mm, r.x2 * mm, r.y2 * mm


def _over(png: bytes, picture: dict, box) -> bool:
    """Whether a character box touches an opaque pixel of the picture."""
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    sx, sy = img.width / picture["w"], img.height / picture["h"]
    _n, x0, y0, x1, y1 = box
    inset = 0.4  # glyph boxes include the line's spare space
    left, right = (x0 - picture["x"]) * sx, (x1 - picture["x"]) * sx
    top, bottom = (y0 + inset - picture["y"]) * sy, (y1 - inset - picture["y"]) * sy
    if right <= 0 or bottom <= 0 or left >= img.width or top >= img.height:
        return False
    region = img.crop((max(0, int(left)), max(0, int(top)), min(img.width, int(right) + 1), min(img.height, int(bottom) + 1)))
    return region.getchannel("A").getextrema()[1] > 24


WORDS = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore. "


def _doc(png: bytes, x: float, y: float, w: float, ratio: float, wrap: str, sheet: int = 1, text: int = 25):
    picture = new_picture(png, "image/png", sheet, x, y, w, ratio, filled_only=False, wrap=wrap,
                          shape=pagepaint.outline(png))
    doc = Document(title="w", pages=[Page([HeaderBlock(text="A heading"), TextBlock(text=WORDS * text, align="justify"),
                                           TextBlock(text=WORDS * 8)])], pictures=[picture])
    return doc, picture


@pytest.mark.parametrize("name", list(PNGS))
@pytest.mark.parametrize("x", [15.0, 75.0, 135.0])
def test_printed_text_never_runs_over_a_picture(name, x):
    ratio = 0.25 if name == "wide" else 1.0
    doc, picture = _doc(PNGS[name], x, 40.0, 60.0, ratio, "shape")
    chars = list(_characters(render_pdf(doc)))
    assert len(chars) > 1500
    assert [c for c in chars if _over(PNGS[name], picture, c)] == []
    beside = [c for c in chars if picture["y"] < c[2] < picture["y"] + picture["h"] - 3]
    assert beside, "text should flow next to the picture, not only above and below it"


def test_wrapping_around_the_shape_comes_closer_than_around_the_box():
    def nearest(wrap):
        doc, picture = _doc(PNGS["triangle"], 15.0, 40.0, 70.0, 1.0, wrap)
        rows = [c for c in _characters(render_pdf(doc)) if 45 < c[2] < 60]      # beside the narrow top
        return min(c[1] for c in rows)

    assert nearest("shape") < nearest("box") - 30
    doc, picture = _doc(PNGS["circle"], 15.0, 40.0, 60.0, 1.0, "front")
    assert [c for c in _characters(render_pdf(doc)) if _over(PNGS["circle"], picture, c)]   # in front: no wrapping


def test_wrapping_on_a_later_sheet_and_with_tables_and_fields():
    doc, picture = _doc(PNGS["circle"], 15.0, 30.0, 60.0, 1.0, "shape", sheet=2, text=60)
    doc.pages[0].blocks += [TextBlock(text=WORDS * 20) for _ in range(4)]
    chars = list(_characters(render_pdf(doc)))
    assert max(c[0] for c in chars) >= 1
    assert [c for c in chars if c[0] == 1 and _over(PNGS["circle"], picture, c)] == []
    assert any(c[0] == 1 and c[1] > 70 and 45 < c[2] < 80 for c in chars)

    table = TableBlock(columns=[Column("Alpha"), Column("Beta")])
    table.add_row()
    picture = new_picture(PNGS["opaque"], "image/png", 1, 135.0, 15.0, 55.0, 1.0, filled_only=False, wrap="box")
    doc = Document(title="t", pages=[Page([FieldBlock(label="Name of the person", value="Ana"), table,
                                           TextBlock(text=WORDS * 20)])], pictures=[picture])
    chars = list(_characters(render_pdf(doc)))
    assert len(chars) > 1000 and [c for c in chars if _over(PNGS["opaque"], picture, c)] == []
    assert len({c[0] for c in chars}) == 1                                       # nothing spills onto a new sheet


def test_text_runs_on_both_sides_of_a_picture_in_the_middle():
    doc, picture = _doc(PNGS["opaque"], 75.0, 45.0, 50.0, 1.0, "box")
    chars = list(_characters(render_pdf(doc)))
    assert [c for c in chars if _over(PNGS["opaque"], picture, c)] == []
    beside = [c for c in chars if picture["y"] + 3 < c[2] < picture["y"] + picture["h"] - 6]
    assert any(c[3] < picture["x"] for c in beside) and any(c[1] > picture["x"] + picture["w"] for c in beside)


def test_a_shape_on_every_page_pushes_text_on_late_sheets_too():
    from formwork.core.pages import new_frame, obstacles, rectangle
    from formwork.render.html import sheet_blocked

    doc = Document(title="w")
    doc.layout.pages = {"all": {"frames": [new_frame(rectangle(60, 60, 120, 100), wrap=True)]}, "90": {"free": True}}
    holes = obstacles(doc.layout.pages, [])
    assert sheet_blocked(doc.layout, None, holes, 80) and not sheet_blocked(doc.layout, None, holes, 90)
