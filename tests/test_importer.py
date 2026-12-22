import io

import pytest

pytest.importorskip("PIL")

from formwork.core.blocks import FieldBlock, HeaderBlock, SignatureBlock, SpacerBlock, TableBlock, TextBlock  # noqa: E402
from formwork.importer import import_form  # noqa: E402
from formwork.importer import lines, tables  # noqa: E402
from formwork.importer.image import load_bitmap, otsu  # noqa: E402
from formwork.ocr import OcrError, parse_tsv  # noqa: E402
from tests.formgen import FakeWordsBackend, draw_form  # noqa: E402


@pytest.fixture(scope="module")
def drawn():
    return draw_form()


def test_rules_are_found_with_their_positions(drawn):
    bm = load_bitmap(drawn.png, "image/png")
    assert (bm.width, abs(bm.skew_deg) < 0.3) == (1700, True)
    h, v = lines.horizontal(bm), lines.vertical(bm)
    ys = sorted(round(s.pos) for s in h if s.length > 1000)
    assert any(abs(y - 650) <= 3 for y in ys) and any(abs(y - 1100) <= 3 for y in ys)
    sig = [s for s in h if abs(s.pos - 1850) <= 3]
    assert len(sig) == 2 and {round(s.a, -1) for s in sig} == {100, 1000}
    assert len([s for s in v if abs(s.a - 650) <= 6 and abs(s.b - 1100) <= 6]) == 5   # table 1: five vertical rules


def test_tables_and_merged_cells_are_recognised(drawn):
    bm = load_bitmap(drawn.png, "image/png")
    grids = tables.find_tables(lines.horizontal(bm), lines.vertical(bm))
    assert len(grids) == 2
    t1, t2 = grids
    assert (t1.nrows, t1.ncols) == (5, 4) and len(t1.cells) == 20 and all(c.rows == c.cols == 1 for c in t1.cells)
    assert (t2.nrows, t2.ncols) == (3, 3)
    spans = {(c.r1, c.c1, c.rows, c.cols) for c in t2.cells if c.rows > 1 or c.cols > 1}
    assert spans == {(0, 0, 1, 2), (1, 0, 2, 1)}            # the header pair and the tall first body cell


def test_import_builds_headings_fields_tables_totals_and_signatures(drawn):
    backend = FakeWordsBackend(drawn.words)
    res = import_form(drawn.png, "image/png", backend, "eng", locale="ro", name="scan.png", style="flow")
    doc = res.document
    assert doc.title == "FACTURA APA" and doc.locale == "ro" and doc.layout.page_size == "A4" and doc.layout.orientation == "portrait"
    all_blocks = doc.pages[0].blocks
    assert any(isinstance(b, SpacerBlock) for b in all_blocks)          # the big gaps are kept as space
    blocks = [b for b in all_blocks if not isinstance(b, SpacerBlock)]
    assert isinstance(blocks[0], HeaderBlock) and blocks[0].text == "FACTURA APA" and blocks[0].align == "center" and blocks[0].level == 1
    para = blocks[1]
    assert isinstance(para, TextBlock) and "ACME SRL" in para.text and "CUI RO123456" in para.text
    fields = [b for b in blocks if isinstance(b, FieldBlock)]
    assert [(f.label, f.kind) for f in fields] == [("Nume", "text"), ("Data", "date")]
    t1, t2 = [b for b in blocks if isinstance(b, TableBlock)]
    assert [c.name for c in t1.columns] == ["Luna", "Index vechi", "Index nou", "Consum"]
    assert [c.kind for c in t1.columns] == ["text", "number", "number", "number"]
    assert t1.rows[0] == ["Ian", "100", "130", "30"] and t1.rows[1] == ["Feb", "130", "151.5", "21.5"]   # canonical numbers
    assert t1.totals == {"3": "=SUM([Consum])"}                                                          # the Total row became formulas
    assert len(t1.rows) == 3 and t1.rows[2] == [None] * 4                                                # the blank row is kept
    assert t2.spans == [{"r": -1, "c": 0, "rows": 1, "cols": 2}, {"r": 0, "c": 0, "rows": 2, "cols": 1}]
    assert t2.rows[0][0] == "Alpha" and t2.rows[0][2] == "7"
    sig = next(b for b in blocks if isinstance(b, SignatureBlock))
    assert sig.labels == ["Semnatura furnizor", "Semnatura client"]
    assert res.tables == 2 and any("2 tables" in n for n in res.notes)
    # OCR was run on a copy with the ruled lines painted out
    from PIL import Image
    masked = Image.open(io.BytesIO(backend.last_image)).convert("L")
    assert masked.getpixel((700, 650)) > 200 and masked.getpixel((500, 800)) > 200


def test_the_imported_form_is_a_working_document_and_prints_as_text(drawn):
    from pypdf import PdfReader
    from formwork.core.modes import resolve
    from formwork.render import render_pdf
    doc = import_form(drawn.png, "image/png", FakeWordsBackend(drawn.words), "eng", locale="ro", style="flow").document
    t1 = next(b for b in doc.pages[0].blocks if isinstance(b, TableBlock))
    t1.rows[2] = ["Mar", "151.5", "160", None]                       # type into the blank row; the Consum formula column is ours to add
    t1.columns[3].formula = "[Index nou]-[Index vechi]"
    t1.rows = [[r[0], r[1], r[2], "=[Index nou]-[Index vechi]"] for r in t1.rows]
    filled = resolve(doc, "filled").pages[0].blocks
    table_data = next(b.data for b in filled if b.block is t1)
    assert [r[3] for r in table_data["cells"]] == ["30", "21,5", "8,5"] and table_data["totals"][3] == "60"
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(render_pdf(doc, "filled"))).pages)
    assert "FACTURA APA" in text and "Index vechi" in text and "Semnatura client" in text   # real, selectable text


def test_noise_and_a_tilted_photo_still_find_the_tables(drawn):
    from PIL import Image
    noisy = draw_form(noise=True)
    bm = load_bitmap(noisy.png, "image/png")
    assert len(tables.find_tables(lines.horizontal(bm), lines.vertical(bm))) == 2
    img = Image.open(io.BytesIO(drawn.png)).rotate(1.5, fillcolor=(255, 255, 255), resample=Image.BICUBIC)
    out = io.BytesIO(); img.save(out, "JPEG", quality=70)
    bm = load_bitmap(out.getvalue(), "image/jpeg")
    assert abs(bm.skew_deg + 1.5) <= 0.5                              # it measured the tilt and undid it
    assert len(tables.find_tables(lines.horizontal(bm), lines.vertical(bm))) == 2


def test_blank_page_and_bad_input_fail_with_clear_messages(drawn):
    from PIL import Image
    white = io.BytesIO(); Image.new("RGB", (800, 1100), "white").save(white, "PNG")
    res = import_form(white.getvalue(), "image/png", FakeWordsBackend([]), "eng", style="flow")
    assert res.document.pages[0].blocks == [] and any("No text" in n for n in res.notes)
    with pytest.raises(OcrError, match="read that picture"):
        import_form(b"not an image", "image/png", FakeWordsBackend([]), "eng")

    class NoTesseract(FakeWordsBackend):
        def available(self): return False
    with pytest.raises(OcrError, match="Tesseract"):
        import_form(drawn.png, "image/png", NoTesseract([]), "eng", style="flow")


def test_tsv_parser_and_otsu():
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t91.5\tHello\n5\t1\t1\t1\t1\t2\t50\t20\t30\t12\t-1\t \n"
           "5\t1\t1\t1\t2\t1\t10\t40\t30\t12\tx\tbad\n")
    ws = parse_tsv(tsv)
    assert [(w.text, w.x, w.y, w.conf, w.block, w.par, w.line) for w in ws] == [("Hello", 10, 20, 91.5, 1, 1, 1)]
    hist = [0] * 256; hist[20] = 500; hist[230] = 500
    assert 20 <= otsu(hist) < 230


def test_a_pdf_scan_goes_through_the_same_pipeline(drawn):
    import cairo
    out = io.BytesIO()
    pdf = cairo.PDFSurface(out, 595, 842)
    cr = cairo.Context(pdf)
    img = cairo.ImageSurface.create_from_png(io.BytesIO(drawn.png))
    cr.scale(595 / 1700, 842 / 2404)
    cr.set_source_surface(img, 0, 0)
    cr.paint()
    pdf.finish()
    res = import_form(out.getvalue(), "application/pdf", FakeWordsBackend(drawn.words), "eng", style="flow")
    assert res.tables == 2


def test_real_tesseract_returns_word_boxes_with_whatever_language_is_installed():
    from formwork.ocr import TesseractCli
    t = TesseractCli()
    if not t.available() or not t.languages():
        pytest.skip("no tesseract language data")
    import cairo
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, 900, 200)
    cr = cairo.Context(s); cr.set_source_rgb(1, 1, 1); cr.paint(); cr.set_source_rgb(0, 0, 0)
    cr.select_font_face("sans-serif"); cr.set_font_size(70); cr.move_to(30, 120); cr.show_text("2026 1234")
    b = io.BytesIO(); s.write_to_png(b)
    words = t.recognize_words(b.getvalue(), sorted(t.languages())[0])
    assert words and all(w.w > 0 and w.h > 0 for w in words) and any("2026" in w.text or "1234" in w.text for w in words)


def test_filled_in_header_lines_become_fields_with_their_values():
    from tests.formgen import draw_header_form
    d = draw_header_form()
    res = import_form(d.png, "image/png", FakeWordsBackend(d.words), "eng", locale="ro", style="flow")
    blocks = res.document.pages[0].blocks
    fields = [(b.label, b.value) for b in blocks if isinstance(b, FieldBlock)]
    assert ("Proprietar", "Ion Popescu") in fields and ("Blocul", "323A") in fields and ("scara", "B") in fields
    assert ("Nume si prenume", "Ana Pop") in fields
    sigs = [b for b in blocks if isinstance(b, SignatureBlock)]
    assert len(sigs) == 1 and sigs[0].labels == ["Semnatura"]
    texts = [b.text for b in blocks if isinstance(b, TextBlock)]
    assert any("Decembrie" in t for t in texts) and any("2026" in t for t in texts)
    assert any("paragraf lung" in t for t in texts)                       # a sentence is not mistaken for a field
    # the left block is read before the right block, not interleaved line by line
    order = [("L" if isinstance(b, TextBlock) else "R") for b in blocks[:6] if isinstance(b, (TextBlock, FieldBlock))]
    assert order.index("R") > max(i for i, c in enumerate(order[:4]) if c == "L") - 1 or order[:2] == ["L", "L"]


def test_serial_numbers_dates_and_units_are_not_turned_into_numbers():
    from formwork.importer.layout import _numeric
    from formwork.core.localization import EN, RO
    assert _numeric("02.171815", RO) is None and _numeric("007", EN) is None and _numeric("03.12.2026", RO) is None
    assert _numeric("1.234,50", RO) == "1234.50" and _numeric("151,5", RO) == "151.5" and _numeric("12", EN) == "12"
