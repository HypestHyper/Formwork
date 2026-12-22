"""Shared templates can be damaged or hostile: loading never crashes, rendering never hangs."""
import copy
import random
import time

import pytest

from formwork.core.library import Library
from formwork.core.model import Document, Letterhead, UnknownBlock
from formwork.core.modes import resolve
from formwork.render import render_html, render_pdf
from tests.test_model import sample_doc

JUNK = [None, 0, -1, 1.5, "", "x", "=1+", [], {}, [1], {"a": 1}, True, 10**30, "2026-13-99", "\x00", ["a", None], "ro", "A9", float("inf")]


def _paths(o, p=()):
    yield p
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _paths(v, p + (k,))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _paths(v, p + (i,))


def _set(o, p, v):
    for k in p[:-1]:
        o = o[k]
    o[p[-1]] = v


def test_random_damage_never_crashes_loading_or_html_rendering():
    rnd = random.Random(2026)
    base = sample_doc().to_dict()
    t0 = time.monotonic()
    for _ in range(600):
        d = copy.deepcopy(base)
        for _ in range(rnd.randint(1, 4)):
            p = rnd.choice([q for q in _paths(d) if q])
            _set(d, p, rnd.choice(JUNK))
        doc = Document.from_dict(d)
        assert Document.from_dict(doc.to_dict()).to_dict() == doc.to_dict()  # stable after cleaning
        render_html(resolve(doc, rnd.choice(["blank", "filled"])))
    assert time.monotonic() - t0 < 60


def test_absurd_sizes_are_clamped_so_nothing_hangs():
    d = sample_doc().to_dict()
    tbl = d["pages"][0]["blocks"][4]
    tbl["blank_rows"] = 10**30
    d["layout"]["copies_per_page"] = 10**9
    d["layout"]["margins_mm"] = [1e9, -5, 0, 0]
    d["pages"][0]["blocks"][-1]["labels"] = ["x"] * 100000
    doc = Document.from_dict(d)
    t = doc.pages[0].blocks[4]
    assert t.blank_rows == 200 and doc.layout.copies_per_page == 8
    assert doc.layout.margins_mm == (100.0, 0.0, 0.0, 0.0)
    assert len(doc.pages[0].blocks[-1].labels) == 12
    t0 = time.monotonic()
    pdf = render_pdf(doc, "blank")
    assert pdf.startswith(b"%PDF") and time.monotonic() - t0 < 60


def test_wrong_types_are_coerced_not_fatal():
    d = {"title": ["not", "a", "string"], "locale": 5, "layout": "oops", "meta": [], "schema_version": "two",
         "pages": [None, "x", {"blocks": "no"}, {"blocks": [5, None, {"type": ["t"]}, {"type": "text", "text": 42, "align": "diagonal"},
                                                             {"type": "table", "columns": [{"name": 7, "kind": "weird"}, "bad"],
                                                              "rows": [["1", 2, None, 3.5], "bad", 7], "totals": {"0": 5, "x": "y"}}]}]}
    doc = Document.from_dict(d)
    assert doc.title == "Untitled" and doc.locale == "5" and doc.layout.page_size == "A4"  # unknown locales are kept; rendering falls back to English
    blocks = [b for p in doc.pages for b in p.blocks]
    assert isinstance(blocks[0], UnknownBlock)
    assert blocks[1].text == "42" and blocks[1].align == "left"
    t = blocks[2]
    assert [c.name for c in t.columns] == ["7"] and t.columns[0].kind == "text"
    assert t.rows == [["1", "2", None, "3.5"]]
    assert t.totals == {"0": "5"}
    render_html(resolve(doc))


def test_bad_bundle_items_are_skipped_not_fatal():
    lib = Library(":memory:")
    good = sample_doc().to_dict()
    n = lib.import_bundle({"formwork_bundle": 1, "documents": [good, None, "x", {"pages": 5}, 7],
                           "blocks": [{"name": 3, "block": {"type": "text", "text": "ok"}}, {"block": None}, "x", {"name": "n"}],
                           "letterheads": [{"name": "L"}, None, [], "x"]})
    assert n >= 3
    assert any(d.title == "Factura apa" for d in lib.list_documents())
    for bad in (None, [], {"documents": []}, {"formwork_bundle": "1"}, {"formwork_bundle": 99}):
        with pytest.raises(ValueError):
            lib.import_bundle(bad)


def test_letterhead_values_are_clamped():
    lh = Letterhead.from_dict({"font_size_pt": 1e6, "margins_mm": [1, 2, "x", 4], "org_lines": ["a"] * 500, "name": None})
    address = next(e for e in lh.elements if e["kind"] == "text")["text"]
    assert lh.font_size_pt == 72.0 and len(address.splitlines()) == 20 and max(lh.margins_mm) <= 100
    with pytest.raises(ValueError):
        Letterhead.from_dict("nope")


def test_corrupt_stored_document_json_does_not_take_the_library_down():
    lib = Library(":memory:")
    lib.save_document(sample_doc())
    lib.conn.execute("INSERT INTO documents VALUES('bad','Broken','{not json',1.0)")
    lib.conn.commit()
    titles = [i.title for i in lib.list_documents()]  # listing doesn't parse bodies
    assert "Broken" in titles
    with pytest.raises(ValueError):  # json.JSONDecodeError is a ValueError
        lib.load_document("bad")
