"""Big pictures cut into printable sheets at real size."""

import io

import pytest

Image = pytest.importorskip("PIL.Image")
gi = pytest.importorskip("gi")
gi.require_version("Poppler", "0.18")
pypdf = pytest.importorskip("pypdf")

from formwork.core.poster import PosterError, describe, plan, scale_from, to_mm  # noqa: E402
from formwork.render.poster import Source, poster_pdf  # noqa: E402
from formwork.ui.pdfview import rasterize  # noqa: E402

A4 = (210.0, 297.0)


def _quarters() -> bytes:
    img = Image.new("RGB", (400, 200))
    for x, y, colour in ((0, 0, (255, 0, 0)), (200, 0, (0, 255, 0)), (0, 100, (0, 0, 255)), (200, 100, (255, 255, 0))):
        img.paste(colour, (x, y, x + 200, y + 100))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def test_two_points_and_a_length_give_the_scale():
    assert scale_from((0, 0), (300, 400), to_mm(1, "m")) == 2.0
    assert to_mm(2, "in") == 50.8 and to_mm(3, "cm") == 30
    for bad in (((0, 0), (0, 0), 10), ((0, 0), (5, 5), 0)):
        with pytest.raises(PosterError):
            scale_from(*bad)


def test_sheets_cover_the_poster_with_overlap():
    p = plan(800, 400, A4, margin=7, overlap=10, orientation="portrait")
    assert (p.cols, p.rows) == (5, 2) and len(p.tiles) == 10
    assert p.tiles[1].x == p.tiles[0].w - 10                         # each repeats a strip of its neighbour
    assert p.tiles[-1].x + p.tiles[-1].w == pytest.approx(800) and p.tiles[-1].y + p.tiles[-1].h == pytest.approx(400)
    assert len(plan(800, 400, A4).tiles) <= 10 and plan(100, 150, A4).cols * plan(100, 150, A4).rows == 1
    assert plan(280, 190, A4).landscape
    with pytest.raises(PosterError):
        plan(1_000_000, 1_000_000, A4)
    with pytest.raises(PosterError):
        plan(500, 500, A4, margin=100)
    assert describe(1200, 800) == "1.20 × 0.80 m" and describe(450, 300) == "45.0 × 30.0 cm"


def test_the_printed_sheets_are_at_real_size_with_a_guide():
    source = Source(_quarters())
    p = plan(800, 400, A4, margin=10, overlap=10, orientation="landscape")
    data = poster_pdf(source, p, "My banner")
    reader = pypdf.PdfReader(io.BytesIO(data))
    assert len(reader.pages) == len(p.tiles) + 1
    guide = reader.pages[0].extract_text()
    assert "My banner" in guide and "80.0 × 40.0 cm" in guide and "10 cm" in guide
    assert "row 1, column 2" in reader.pages[2].extract_text()
    pages = rasterize(data, 297)                                      # one pixel per mm of A4 landscape

    def colour(page, x, y):
        b, g, r, _a = pages[page].data[y * pages[page].stride + x * 4: y * pages[page].stride + x * 4 + 4]
        return r, g, b

    assert colour(1, 20, 20) == (255, 0, 0)                           # top left sheet: the red quarter
    assert colour(1, 4, 4) == (255, 255, 255)                         # inside the printer's margin: nothing
    last = len(p.tiles)
    tile = p.tiles[-1]
    assert colour(last, int(10 + tile.w) - 8, int(10 + tile.h) - 8) == (255, 255, 0)
    assert colour(last, min(295, int(10 + tile.w) + 6), 20) == (255, 255, 255)   # nothing past the poster's edge


def test_svg_keeps_its_shape_and_bad_files_are_refused():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="200" height="100" fill="red"/></svg>'
    source = Source(svg)
    assert (source.width, source.height) == (200, 100)
    assert len(pypdf.PdfReader(io.BytesIO(poster_pdf(source, plan(500, 250, A4)))).pages) > 1
    for junk in (b"", b"not a picture", b"<svg", ):
        with pytest.raises(PosterError):
            Source(junk)
