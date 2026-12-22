"""The PDF editor's data (core/pdfedits.py) and saving (render/pdfout.py), without GTK windows."""

import io

import cairo
import pypdf
import pytest

from formwork.core.blocks import FieldBlock
from formwork.core.model import Document, Page
from formwork.core.pdfedits import PdfEdits
from formwork.render.pdfout import SaveOptions, build_pdf, form_fields, normalize


def _pdf(texts, size=(595, 842)) -> bytes:
    buf = io.BytesIO()
    s = cairo.PDFSurface(buf, *size)
    cr = cairo.Context(s)
    for t in texts:
        cr.select_font_face("sans")
        cr.set_font_size(20)
        cr.move_to(72, 100)
        cr.show_text(t)
        cr.show_page()
    s.finish()
    return buf.getvalue()


def _text(data: bytes, i: int = 0) -> str:
    return pypdf.PdfReader(io.BytesIO(data)).pages[i].extract_text()


def test_pages_reorder_rotate_delete_merge_and_blank():
    a, sizes = normalize(_pdf(["Alpha", "Beta", "Gamma"]))
    b, b_sizes = normalize(_pdf(["Delta"]))
    store = {"a": a, "b": b}
    e = PdfEdits.for_source("a", sizes)
    assert e.move([2], 0) == [0]                     # Gamma first
    e.rotate([1], 90)
    e.delete([2])                                    # Beta goes
    e.insert_source(len(e.pages), "b", b_sizes)      # merge another file at the end
    e.insert_blank(1, like=0)
    e = PdfEdits.from_json(e.to_json())              # survives saving
    out = build_pdf(e, store.__getitem__)
    r = pypdf.PdfReader(io.BytesIO(out))
    assert len(r.pages) == 4
    assert "Gamma" in _text(out, 0) and _text(out, 1).strip() == "" and "Alpha" in _text(out, 2) and "Delta" in _text(out, 3)
    assert r.pages[2].rotation == 90 and e.size(2) == (842, 595)
    with pytest.raises(ValueError):
        e.delete(list(range(4)))
    only = build_pdf(e, store.__getitem__, options=SaveOptions(pages=[3]))  # extracting a page
    assert len(pypdf.PdfReader(io.BytesIO(only)).pages) == 1 and "Delta" in _text(only)


def test_marks_text_numbers_note_and_redaction():
    a, sizes = normalize(_pdf(["Secret number 1234", "Second page"]))
    e = PdfEdits.for_source("a", sizes)
    e.add_mark(0, {"kind": "redact", "x": 60, "y": 70, "w": 400, "h": 50})
    e.add_mark(1, {"kind": "text", "x": 72, "y": 200, "w": 300, "text": "Added by hand", "size": 14})
    e.add_mark(1, {"kind": "highlight", "rects": [[70, 80, 150, 25]]})
    e.add_mark(1, {"kind": "note", "x": 400, "y": 50, "text": "Check this"})
    with pytest.raises(ValueError):
        e.add_mark(1, {"kind": "bogus"})
    e.numbers = {"on": True, "where": "bottom-center", "start": 1, "format": "Page {n} of {total}"}
    out = build_pdf(e, {"a": a}.__getitem__)
    assert "Secret" not in _text(out, 0) and "1234" not in _text(out, 0)  # burnt in, not just covered
    second = _text(out, 1)
    assert "Second page" in second and "Added by hand" in second and "Page 2 of 2" in second
    annots = [a.get_object() for a in pypdf.PdfReader(io.BytesIO(out)).pages[1]["/Annots"]]
    assert any(a["/Subtype"] == "/Text" and a["/Contents"] == "Check this" for a in annots)


def test_password_and_compress():
    a, sizes = normalize(_pdf(["Locked"]))
    out = build_pdf(PdfEdits.for_source("a", sizes), {"a": a}.__getitem__,
                    options=SaveOptions(password="pw", compress=True, title="T"))
    r = pypdf.PdfReader(io.BytesIO(out))
    assert r.is_encrypted and r.decrypt("pw") and "Locked" in r.pages[0].extract_text()
    with pytest.raises(ValueError):
        normalize(out)


def test_fill_a_pdf_form_and_flatten():
    from formwork.render.options import ExportOptions
    from formwork.render.pdf import render_pdf

    doc = Document(title="f", pages=[Page([FieldBlock(label="Name", value=""), FieldBlock(label="Agree", kind="check", value="")])])
    data, sizes = normalize(render_pdf(doc, "filled", options=ExportOptions(fillable=True)))
    fields = form_fields(data)
    text = next(f for f in fields if f["kind"] == "text")
    check = next(f for f in fields if f["kind"] == "check")
    assert text["spots"] and text["spots"][0][0] == 0 and check["on"]
    e = PdfEdits.for_source("a", sizes)
    e.fields = {text["name"]: "Ana Pop", check["name"]: check["on"][0]}
    out = build_pdf(e, {"a": data}.__getitem__)
    got = pypdf.PdfReader(io.BytesIO(out)).get_fields()
    assert got[text["name"]]["/V"] == "Ana Pop" and got[check["name"]]["/V"] == check["on"][0]
    e.flatten = True
    flat = build_pdf(e, {"a": data}.__getitem__)
    r = pypdf.PdfReader(io.BytesIO(flat))
    assert not r.get_fields() and "Ana Pop" in r.pages[0].extract_text()
    # a redacted page becomes a picture: what was typed into its fields is burnt in, not lost
    e.flatten = False
    e.add_mark(0, {"kind": "redact", "x": 0, "y": 0, "w": 10, "h": 10})
    burnt = build_pdf(e, {"a": data}.__getitem__)
    import gi
    gi.require_version("Poppler", "0.18")
    from gi.repository import GLib, Poppler
    page = Poppler.Document.new_from_bytes(GLib.Bytes.new(burnt), None).get_page(0)
    assert page.get_text().strip() == ""                          # no text layer left on that page
    img = cairo.ImageSurface(cairo.FORMAT_RGB24, 300, 300)
    cr = cairo.Context(img)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    x, y, w, h = text["spots"][0][1]
    cr.scale(300 / w, 300 / w)
    cr.translate(-x, -y)
    page.render(cr)
    img.flush()
    assert any(b < 100 for b in bytes(img.get_data())[::4])       # dark ink where "Ana Pop" was typed


def test_damaged_edits_load_safely():
    e = PdfEdits.from_json('{"pages": [{"src": 5, "rotate": 45, "w": "x", "marks": [{"kind": "ink", "points": [[1, "a"]]}, 7]}], "fields": []}')
    assert e.pages[0]["rotate"] == 0 and e.pages[0]["w"] > 0 and len(e.pages[0]["marks"]) == 1 and e.fields == {}
    assert PdfEdits.from_json("not json").pages == []


def test_crop_bookmarks_and_new_form_fields_are_saved():
    src = _pdf(["one", "two"])
    e = PdfEdits.for_source("a", [(595, 842)] * 2)
    e.set_crop([1], [50, 60, 300, 400])
    e.set_crop([0], [0, 0, 5, 5])  # too small: ignored
    e.add_bookmark(1, "Second")
    e.add_bookmark(0, "First")
    e.add_mark(0, {"kind": "field", "ftype": "text", "x": 72, "y": 200, "w": 200, "h": 20, "text": "Name"})
    e.add_mark(0, {"kind": "field", "ftype": "check", "x": 72, "y": 240, "w": 14, "h": 14, "text": "Agree"})
    e.fields["Name"] = "Ana"
    e = PdfEdits.from_json(e.to_json())
    assert "crop" not in e.pages[0] and e.new_field_name("text") == "Text1"
    out = build_pdf(e, lambda s: src)
    r = pypdf.PdfReader(io.BytesIO(out))
    assert [float(v) for v in r.pages[1].mediabox] == [50, 382, 350, 782]
    assert [(o.title, r.get_destination_page_number(o)) for o in r.outline] == [("First", 0), ("Second", 1)]
    fields = r.get_fields()
    assert fields["Name"]["/V"] == "Ana" and fields["Agree"]["/FT"] == "/Btn"
    found = {f["name"]: f for f in form_fields(out)}
    assert found["Name"]["spots"] == [(0, (72.0, 200.0, 200.0, 20.0))]
    e.flatten = True
    flat = build_pdf(e, lambda s: src)
    assert not pypdf.PdfReader(io.BytesIO(flat)).get_fields() and "Ana" in _text(flat)


def test_outline_of_a_pdf_and_comparing_pages():
    from formwork.core.compare import compare_pages
    from formwork.render.pdfout import outline_of

    w = pypdf.PdfWriter(clone_from=io.BytesIO(_pdf(["a", "b"])))
    w.add_outline_item(title="Start", page_number=0)
    w.add_outline_item(title="End", page_number=1)
    buf = io.BytesIO()
    w.write(buf)
    assert outline_of(buf.getvalue()) == [(0, "Start"), (1, "End")]
    assert outline_of(b"junk") == []
    diff = compare_pages(["Total 10\nSame", "x"], ["Total  12\nSame"])
    assert diff[0]["lines"] == [("-", "Total 10"), ("+", "Total 12"), (" ", "Same")]
    assert diff[1]["lines"] == [("-", "x")] and not diff[1]["same"]
    assert compare_pages(["a  b"], ["a b"])[0]["same"]
