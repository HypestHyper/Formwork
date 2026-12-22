import io
import struct
import zlib

from pypdf import PdfReader

from formwork.core.blocks import Column, TableBlock, TextBlock
from formwork.core.library import Library
from formwork.core.model import Document, Letterhead, Page
from formwork.render import render_html, render_pdf
from formwork.core.modes import resolve
from tests.test_model import sample_doc


def pdf_pages(data: bytes) -> list[str]:
    return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]


def tiny_png() -> bytes:
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d))
    raw = b"\x00\xff\x00\x00"
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_html_escapes_and_structure():
    doc = Document(title="<b>x</b>", pages=[Page([TextBlock(text="a < b & <script>alert(1)</script>")])])
    html = render_html(resolve(doc, "filled"))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<title>&lt;b&gt;x&lt;/b&gt;</title>" in html


def test_filled_pdf_contains_values_and_totals():
    pages = pdf_pages(render_pdf(sample_doc(), "filled"))
    assert len(pages) == 1
    text = pages[0]
    assert "51,5" in text and "TOTAL" in text and "01.01.2026" in text and "Consum lunar" in text


def test_blank_pdf_has_no_values():
    text = pdf_pages(render_pdf(sample_doc(), "blank"))[0]
    assert "Consum lunar" in text and "Index vechi" in text
    assert "51,5" not in text and "01.01.2026" not in text and "130" not in text


def test_copies_two_up_on_one_page():
    doc = sample_doc()
    doc.layout.copies_per_page = 2
    pages = pdf_pages(render_pdf(doc, "filled"))
    assert len(pages) == 1
    assert pages[0].count("Consum lunar") == 2


def test_long_table_paginates_and_repeats_header():
    t = TableBlock(columns=[Column("Alpha"), Column("Beta", "number")])
    for i in range(120):
        t.add_row([f"r{i}", str(i)])
    doc = Document(pages=[Page([t])])
    pages = pdf_pages(render_pdf(doc, "filled"))
    assert len(pages) >= 2
    assert all("Alpha" in p for p in pages)


def test_each_document_page_starts_new_sheet():
    doc = Document(pages=[Page([TextBlock(text="first")]), Page([TextBlock(text="second")])])
    pages = pdf_pages(render_pdf(doc, "filled"))
    assert len(pages) == 2 and "first" in pages[0] and "second" in pages[1]


def test_letterhead_with_logo_from_library():
    lib = Library(":memory:")
    aid = lib.add_asset("logo.png", "image/png", tiny_png())
    lh = Letterhead(name="L", org_name="ACME SRL", org_lines=["Str. Mare 1"], logo_asset=aid, footer="Reg. J40/1/2020")
    lib.save_letterhead(lh)
    doc = sample_doc()
    doc.letterhead_id = lh.id
    data = render_pdf(doc, "filled", library=lib)
    assert len(PdfReader(io.BytesIO(data)).pages[0].images) >= 1  # the logo
    text = pdf_pages(data)[0]
    assert "ACME SRL" in text and "Reg. J40/1/2020" in text


def test_page_setup_landscape_letter():
    doc = Document(pages=[Page([TextBlock(text="x")])])
    doc.layout.page_size, doc.layout.orientation = "Letter", "landscape"
    r = PdfReader(io.BytesIO(render_pdf(doc)))
    w, h = (float(v) for v in r.pages[0].mediabox[2:])
    assert w > h and abs(w - 279.4 / 25.4 * 72) < 2


def test_unknown_block_does_not_break_rendering():
    from formwork.core.model import UnknownBlock
    doc = Document(pages=[Page([UnknownBlock.from_dict({"type": "chart3d", "id": "z"}), TextBlock(text="still here")])])
    assert "still here" in pdf_pages(render_pdf(doc))[0]


def test_writes_file(tmp_path):
    out = tmp_path / "a.pdf"
    data = render_pdf(sample_doc(), out=out)
    assert out.read_bytes() == data and data.startswith(b"%PDF")


def test_page_background_and_paragraph_spacing():
    from formwork.core.decor import clean_decor

    doc = Document(title="D", pages=[Page(blocks=[TextBlock(text="Hello", line_spacing=1.5, space_after_mm=4.2)])])
    doc.layout.decor = clean_decor({"color": "#fff3e0", "border": {"width": 1, "style": "double", "color": "#333"},
                                    "watermark": {"text": "DRAFT", "opacity": 9}, "junk": 1})
    assert doc.layout.decor["watermark"]["opacity"] == 1 and "junk" not in doc.layout.decor
    again = Document.from_dict(doc.to_dict())
    assert again.layout.decor == doc.layout.decor
    assert clean_decor({"color": "#ffffff"}) is None and clean_decor("nonsense") is None
    html = render_html(resolve(doc, "filled"))
    assert "line-height:2.025" in html and "padding-bottom:4.2mm" in html
    text = pdf_pages(render_pdf(doc, "filled"))[0]
    assert "DRAFT" in text and "Hello" in text
