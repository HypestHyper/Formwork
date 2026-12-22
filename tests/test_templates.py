"""Page templates: binding geometry, margins that keep text clear, repeating header/footer, printed marks."""

import io

import pytest

from formwork.core import binding
from formwork.core.blocks import TextBlock
from formwork.core.model import Document, Layout, Letterhead, Page
from formwork.core.modes import resolve
from formwork.core.templates import BUILTIN, builtin
from formwork.core.binding import Binding
from formwork.core.elements import new_picture, sheet_numbers
from formwork.render.css import effective_margins
from formwork.render.pdf import render_pdf
from formwork.render.html import render_html


def test_hole_positions_follow_the_standards():
    two = binding.marks(Binding("holes2"), 210, 297).holes
    assert [h[0] for h in two] == [12, 12] and two[1][1] - two[0][1] == 80 and two[0][2] * 2 == 6
    four = binding.marks(Binding("holes4"), 210, 297).holes
    assert [round(b[1] - a[1]) for a, b in zip(four, four[1:])] == [80, 80, 80]
    three = binding.marks(Binding("holes3"), 215.9, 279.4).holes
    assert len(three) == 3 and three[1][1] - three[0][1] == 108
    assert len(binding.marks(Binding("holes4"), 105, 148).holes) == 2          # small paper: only what fits
    assert binding.marks(Binding(fold="din-b"), 210, 297).folds == [105, 210]


def test_text_is_kept_clear_of_holes_staples_and_the_printers_edge():
    layout = Layout()
    for holes in binding.BINDINGS:
        for staple in binding.STAPLES:
            lh = Letterhead(binding=holes, staple=staple, margins_mm=(2, 2, 2, 2))
            top, right, bottom, left = effective_margins(layout, lh)
            m = binding.marks(lh.binding_spec(), 210, 297)
            assert min(top, right, bottom, left) >= binding.MIN_MARGIN
            for x, y, r in m.holes:
                assert left >= x + r
            for x1, y1, x2, y2 in m.staples:
                assert left >= max(x1, x2) - 2 or top >= max(y1, y2)


def test_a_folded_corner_never_covers_text_and_distances_can_be_changed():
    for corner in (15, 25, 40):
        lh = Letterhead(staple="fold-corner", corner_mm=corner, margins_mm=(5, 5, 5, 5))
        top, _r, _b, left = effective_margins(Layout(), lh)
        assert top >= corner or left >= corner          # the folded square stays empty
    far = Letterhead(binding="holes2", hole_inset_mm=20, hole_gap_mm=8, margins_mm=(5, 5, 5, 5))
    assert effective_margins(Layout(), far)[3] == 20 + 3 + 8
    assert binding.marks(far.binding_spec(), 210, 297).holes[0][0] == 20
    own = Layout(own_margins=True, margins_mm=(40, 30, 20, 10))
    assert effective_margins(own, Letterhead(binding="holes2")) == (40, 30, 20, 10)   # margins set by hand win


def test_older_files_become_placed_elements_with_room_made_for_them():
    old = Letterhead.from_dict({"name": "x", "org_name": "ACME", "footer": "note", "binding": "fold-corner",
                                "page_numbers": "bottom-right", "margins_mm": [20, 15, 20, 15]})
    assert (old.binding, old.staple, old.org_name, old.footer) == ("", "fold-corner", "", "")
    assert [e["kind"] for e in old.elements] == ["text", "line", "line", "text", "number"]
    assert old.margins_mm[0] > 20 and old.margins_mm[2] > 20
    assert Letterhead.from_dict(old.to_dict()) == old                 # converting happens once


def test_numbering_can_skip_a_cover_and_start_anywhere():
    assert sheet_numbers(4, number_from=2) == [None, (1, 3), (2, 3), (3, 3)]
    assert sheet_numbers(4, unnumbered=[1, 3], start=2) == [None, (2, 3), None, (3, 3)]
    lh = builtin("cover")
    doc = Document(title="x", pages=[Page([TextBlock(text="COVER")]), Page([TextBlock(text="a")]), Page([TextBlock(text="b")])])
    doc.layout.number_start = 5
    pages = _pages(doc, lh)
    assert "/ " not in pages[0] and "5 / 6" in pages[1] and "6 / 6" in pages[2]
    doc.layout.unnumbered = [3]
    assert "5 / 5" in _pages(doc, lh)[1] and "/ " not in _pages(doc, lh)[2]


def test_elements_print_where_put_and_pictures_only_on_filled_copies():
    pypdf = pytest.importorskip("pypdf")
    lh = Letterhead(elements=[{"kind": "text", "x": 100, "y": 150, "w": 60, "h": 6, "text": "WATERMARK", "size": 12},
                              {"kind": "text", "x": 20, "y": 5, "w": 60, "h": 6, "text": "COVERONLY", "size": 9, "pages": "first"}])
    drawing = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"><text y="9">INKED</text><image href="file:///etc/hostname" width="5" height="5"/></svg>'
    doc = Document(title="x", pages=[Page([TextBlock(text="a")]), Page([TextBlock(text="b")])],
                   pictures=[new_picture(drawing, "image/svg+xml", 2, 120, 200, 40, 0.25)])

    def text(mode):
        data = render_pdf(doc, mode, letterhead=lh)
        return [p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages]

    filled, blank = text("filled"), text("blank")
    assert all("WATERMARK" in p for p in filled) and "COVERONLY" in filled[0] and "COVERONLY" not in filled[1]
    assert "INKED" in filled[1] and "INKED" not in filled[0] and "INKED" not in blank[1]
    assert Document.from_dict(doc.to_dict()).pictures == doc.pictures
    assert Document.from_dict({**doc.to_dict(), "pictures": [{"mime": "image/png", "data": "////"}, "x"]}).pictures == []


def test_pictures_print_over_the_text_even_on_a_filled_table_header():
    poppler = pytest.importorskip("gi")
    poppler.require_version("Poppler", "0.18")
    from formwork.core.blocks import Column, TableBlock
    from formwork.core.exact import ExactBlock
    from formwork.ui.pdfview import rasterize

    blue = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="#0000ff"/></svg>'
    table = TableBlock(columns=[Column("A")])  # its header row is shaded grey
    exact = ExactBlock(items=[{"kind": "line", "x": 0, "y": 20, "w": 210, "h": 8}])
    exact.sanitize()
    doc = Document(title="x", pages=[Page([table]), Page([exact])],
                   pictures=[new_picture(blue, "image/svg+xml", 1, 10, 12, 60, 0.5),
                             new_picture(blue, "image/svg+xml", 2, 10, 12, 60, 0.5)])
    for page in rasterize(render_pdf(doc), 210):  # one pixel per millimetre
        for x, y in ((30, 18), (30, 24)):         # over the table header / over the black rule
            b, g, r, _a = page.data[y * page.stride + x * 4:y * page.stride + x * 4 + 4]
            assert (r, g, b) == (0, 0, 255)


def test_ready_made_templates_load_and_files_cannot_smuggle_values():
    assert all(Letterhead.from_dict(builtin(k).to_dict()) == builtin(k) for k in BUILTIN)
    bad = Letterhead.from_dict({"name": "x", "binding": "<script>", "fold": 7, "page_numbers": "everywhere",
                                "staple": "?", "corner_mm": 1e9, "elements": [{"kind": "script"}, 5]})
    assert (bad.binding, bad.fold, bad.page_numbers, bad.staple, bad.corner_mm, bad.elements) == ("", "", "", "", 80, [])


def _pages(doc, lh):
    pypdf = pytest.importorskip("pypdf")
    data = render_pdf(doc, letterhead=lh)
    return [p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages]


def test_header_footer_and_page_numbers_repeat_on_every_sheet():
    lh = Letterhead(name="t", org_name="ZETA CORP", footer="Legal note", page_numbers="bottom-right")
    doc = Document(title="x", pages=[Page([TextBlock(text=f"paragraph {i}") for i in range(120)])])
    pages = _pages(doc, lh)
    assert len(pages) >= 2
    for n, text in enumerate(pages, 1):
        assert "ZETA CORP" in text and "Legal note" in text and f"{n} / {len(pages)}" in text
    assert effective_margins(doc.layout, lh)[0] > Letterhead().margins_mm[0]       # room was made for the header


def test_marks_print_only_when_asked():
    doc = Document(title="x", pages=[Page([TextBlock(text="hi")])])
    lh = Letterhead(binding="holes2")
    assert "background: url" not in render_html(resolve(doc), letterhead=lh)
    lh.print_binding = True
    assert "background: url" in render_html(resolve(doc), letterhead=lh)
