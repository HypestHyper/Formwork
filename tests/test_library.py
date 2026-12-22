
import pytest

from formwork.core import events
from formwork.core.library import Library, SavedBlock
from formwork.core.model import Document, Letterhead
from formwork.index import SqliteFtsIndex, attach
from tests.test_model import sample_doc, utility_table


@pytest.fixture
def lib():
    lib = Library(":memory:")
    attach(lib)
    return lib


def idx(lib):
    return SqliteFtsIndex(lib.conn)


def test_document_crud(lib):
    doc = sample_doc()
    lib.save_document(doc)
    assert lib.load_document(doc.id).to_dict() == doc.to_dict()
    doc.title = "Renamed"
    lib.save_document(doc)
    assert [i.title for i in lib.list_documents()] == ["Renamed"]
    lib.delete_document(doc.id)
    assert lib.list_documents() == []
    with pytest.raises(KeyError):
        lib.load_document(doc.id)


def test_search_finds_documents_with_diacritics_and_prefix(lib):
    d = Document(title="Țară și lege")
    lib.save_document(d)
    lib.save_document(sample_doc())
    ix = idx(lib)
    assert [h.ref for h in ix.search("tara")] == [d.id]
    assert [h.ref for h in ix.search("lege")] == [d.id]
    hits = ix.search("consu")  # prefix on table header/title text
    assert hits and hits[0].kind == "document"
    assert ix.search("") == [] and ix.search('"') == []  # hostile input is safe
    assert ix.search("AND OR NOT (") is not None


def test_search_updates_on_edit_and_delete(lib):
    doc = sample_doc()
    lib.save_document(doc)
    ix = idx(lib)
    assert ix.search("Citire")
    doc.pages[0].blocks[1].text = "Altceva"
    lib.save_document(doc)
    assert not ix.search("Citire") and ix.search("Altceva")
    lib.delete_document(doc.id)
    assert not ix.search("Altceva")


def test_saved_blocks_empty_and_prefilled(lib):
    saved = SavedBlock("Contor apa", utility_table(), ["utilitati"])
    lib.save_block(saved)
    got = lib.load_block(saved.id)
    full = got.instantiate()
    empty = got.instantiate(empty=True)
    assert len(full.rows) == 2 and empty.rows == []
    assert full.id != saved.block.id != empty.id
    ix = idx(lib)
    assert [h.kind for h in ix.search("utilitati")] == ["block"]
    assert [b.name for b in lib.list_blocks("table")] == ["Contor apa"]
    assert lib.list_blocks("text") == []


def test_letterhead_and_assets(lib):
    aid = lib.add_asset("logo.png", "image/png", b"\x89PNG")
    lh = Letterhead(name="Firma", org_name="ACME SRL", org_lines=["Str. X 1"], logo_asset=aid, footer="Reg. J40/1")
    lib.save_letterhead(lh)
    assert lib.load_letterhead(lh.id) == lh
    assert lib.get_asset(aid) == ("logo.png", "image/png", b"\x89PNG")
    assert idx(lib).search("ACME")[0].kind == "letterhead"


def test_json_bundle_roundtrip(lib, tmp_path):
    lib.save_document(sample_doc())
    lib.save_block(SavedBlock("t", utility_table()))
    lib.save_letterhead(Letterhead(name="L"))
    path = tmp_path / "export.json"
    lib.export_json(path)
    other = Library(":memory:")
    attach(other)
    assert other.import_json(path) == 3
    assert other.export_bundle() == lib.export_bundle()
    assert SqliteFtsIndex(other.conn).search("Citire")


def test_rebuild_index(lib):
    lib.save_document(sample_doc())
    ix = idx(lib)
    ix.clear()
    assert not ix.search("Citire")
    ix.rebuild(lib)
    assert ix.search("Citire")


def test_events_and_unsubscribe():
    lib = Library(":memory:")
    seen = []
    off = lib.bus.subscribe(events.DOCUMENT_SAVED, lambda document: seen.append(document.title))
    lib.save_document(Document(title="a"))
    off()
    lib.save_document(Document(title="b"))
    assert seen == ["a"]


def test_persistent_file_and_migration_version(tmp_path):
    p = tmp_path / "sub" / "lib.db"
    lib = Library(p)
    lib.save_document(Document(title="x"))
    lib.close()
    lib2 = Library(p)
    assert [i.title for i in lib2.list_documents()] == ["x"]
    assert lib2.conn.execute("PRAGMA user_version").fetchone()[0] == 7


def test_newer_schema_document_loads_best_effort():
    d = Document(title="n").to_dict()
    d["schema_version"] = 99
    assert Document.from_dict(d).title == "n"
