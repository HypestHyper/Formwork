import io
import sqlite3

import pytest

from formwork.core.library import Library, Scan
from formwork.index import attach
from formwork.ocr import OcrError, TesseractCli, ocr_document
from formwork.ocr.backend import TesseractCli as Tess


class FakeBackend:
    """Stands in for Tesseract so the logic is tested without language data."""
    def __init__(self, installed=("ron", "eng"), text="Factura {n}"):
        self.installed, self.text, self.calls = set(installed), text, []
    def available(self): return True
    def pick_languages(self, wanted):
        use = [l for l in wanted.split("+") if l in self.installed]
        if not use:
            raise OcrError("no language data")
        return "+".join(use)
    def recognize(self, image, langs):
        self.calls.append((len(image), langs))
        return self.text.format(n=len(self.calls)) + "\n"


def drawn_png(text="FACTURA 2026", w=900, h=200) -> bytes:
    import cairo
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    c = cairo.Context(s)
    c.set_source_rgb(1, 1, 1); c.paint(); c.set_source_rgb(0, 0, 0)
    c.select_font_face("sans-serif"); c.set_font_size(70); c.move_to(30, 120); c.show_text(text)
    b = io.BytesIO(); s.write_to_png(b)
    return b.getvalue()


def image_only_pdf(pages=2) -> bytes:
    """A PDF with no text layer, like a scanner produces."""
    import cairo
    out = io.BytesIO()
    pdf = cairo.PDFSurface(out, 595, 842)
    cr = cairo.Context(pdf)
    for i in range(pages):
        img = cairo.ImageSurface.create_from_png(io.BytesIO(drawn_png(f"PAGE {i + 1}", 595, 200)))
        cr.set_source_surface(img, 0, 100); cr.paint(); cr.show_page()
    pdf.finish()
    return out.getvalue()


def test_image_goes_to_backend_with_available_languages_only():
    b = FakeBackend(installed=("eng",))
    r = ocr_document(drawn_png(), "image/png", b, "ron+eng")
    assert r.languages == "eng" and r.pages == 1 and r.ocr_pages == 1 and r.text == "Factura 1"


def test_missing_language_data_is_a_clear_error():
    with pytest.raises(OcrError, match="language data"):
        ocr_document(drawn_png(), "image/png", FakeBackend(installed=()), "ron+eng")


def test_rejects_unsupported_types():
    with pytest.raises(OcrError, match="image"):
        ocr_document(b"x", "text/plain", FakeBackend())


def test_pdf_with_text_layer_skips_ocr():
    from formwork.render import render_pdf
    from tests.test_model import sample_doc
    b = FakeBackend()
    r = ocr_document(render_pdf(sample_doc(), "filled"), "application/pdf", b)
    assert b.calls == [] and r.ocr_pages == 0 and "Consum lunar" in r.text


def test_image_only_pdf_is_recognized_page_by_page_with_progress():
    b, seen = FakeBackend(), []
    r = ocr_document(image_only_pdf(3), "application/pdf", b, progress=lambda d, t: seen.append((d, t)))
    assert r.pages == 3 and r.ocr_pages == 3 and len(b.calls) == 3
    assert seen == [(1, 3), (2, 3), (3, 3)]
    assert r.text.count("Factura") == 3


def test_corrupt_pdf_is_a_clean_error():
    with pytest.raises(OcrError):
        ocr_document(b"%PDF-1.4 not really", "application/pdf", FakeBackend())


@pytest.mark.skipif(not Tess().available(), reason="tesseract not installed")
def test_real_tesseract_reads_digits_with_whatever_language_is_installed():
    t = TesseractCli()
    have = sorted(t.languages())
    if not have:
        pytest.skip("no tesseract language data installed")
    r = ocr_document(drawn_png("FACTURA 2026"), "image/png", t, have[0])
    assert "2026" in r.text
    with pytest.raises(OcrError, match="language data"):
        t.pick_languages("zzz")
    # and the image-only PDF path end to end
    r = ocr_document(image_only_pdf(1), "application/pdf", t, have[0])
    assert r.ocr_pages == 1 and "1" in r.text


def test_tesseract_failure_message(monkeypatch):
    t = TesseractCli(binary="tesseract")
    r = t.recognize if False else None
    with pytest.raises(OcrError):
        TesseractCli(binary="definitely-not-installed").languages()


# ------------------------------------------------------------ library + index

def test_scan_crud_search_and_asset_cleanup():
    lib = Library(":memory:")
    ix = attach(lib)
    aid = lib.add_asset("scan.png", "image/png", b"\x89PNG")
    s = Scan("Contract 2026", aid, "Părțile contractante: ACME SRL", "ron", 1)
    lib.save_scan(s)
    assert lib.load_scan(s.id).text.startswith("Părțile")
    assert [h.kind for h in ix.search("partile acme")] == ["scan"]  # diacritics-insensitive
    s.text = "Corrected text about Zeta"
    lib.save_scan(s)
    assert not ix.search("acme") and ix.search("zeta")
    assert lib.list_scans()[0].id == s.id
    lib.delete_scan(s.id)
    assert not ix.search("zeta")
    with pytest.raises(KeyError):
        lib.get_asset(aid)
    with pytest.raises(KeyError):
        lib.load_scan(s.id)


def test_migration_from_v1_database_keeps_data(tmp_path):
    p = tmp_path / "old.db"
    from formwork.core import library as L
    c = sqlite3.connect(p)
    L._migrations[0](c)
    c.execute("PRAGMA user_version = 1")
    c.execute("INSERT INTO documents VALUES('d1','Old','{\"title\":\"Old\"}',1.0)")
    c.commit(); c.close()
    lib = Library(p)
    assert lib.conn.execute("PRAGMA user_version").fetchone()[0] == 7
    assert [d.title for d in lib.list_documents()] == ["Old"] and lib.list_scans() == []


def test_rebuild_if_stale_only_when_counts_differ():
    lib = Library(":memory:")
    lib.save_document(__import__("formwork.core.model", fromlist=["Document"]).Document(title="a"))  # before the index exists
    ix = attach(lib)
    assert ix.rebuild_if_stale(lib) is True
    assert ix.search("a")
    assert ix.rebuild_if_stale(lib) is False
