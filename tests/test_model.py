import json
from decimal import Decimal as D

from formwork.core import blocks  # noqa: F401
from formwork.core.blocks import Column, FieldBlock, HeaderBlock, SignatureBlock, TableBlock, TextBlock
from formwork.core.model import Block, Document, UnknownBlock, block_from_dict, register_block
from formwork.core.modes import resolve


def utility_table() -> TableBlock:
    t = TableBlock(title="Consum apa", columns=[
        Column("Luna", "text"), Column("Index vechi", "number"), Column("Index nou", "number"),
        Column("Consum", "number", formula="[Index nou]-[Index vechi]"),
    ])
    t.add_row(["Ian", "100", "130"])
    t.add_row(["Feb", "130", "151.5"])
    t.set_total(3, "=SUM([Consum])")
    return t


def sample_doc() -> Document:
    doc = Document(title="Factura apa")
    doc.pages[0].blocks += [
        HeaderBlock(text="Consum lunar"), TextBlock(text="Citire contor"),
        FieldBlock(label="Perioada", kind="period", value="2026-01-01", value_end="2026-01-31"),
        FieldBlock(label="Index", kind="number", value="12.5", unit="mc"),
        utility_table(), SignatureBlock(labels=["Furnizor", "Client"]),
    ]
    doc.locale = "ro"
    return doc


def test_roundtrip_json():
    doc = sample_doc()
    d = json.loads(json.dumps(doc.to_dict()))
    doc2 = Document.from_dict(d)
    assert doc2.to_dict() == doc.to_dict()
    assert isinstance(doc2.pages[0].blocks[4], TableBlock)


def test_default_formula_fills_down():
    t = utility_table()
    assert t.rows[0][3] == "=[Index nou]-[Index vechi]"


def test_unknown_block_and_fields_preserved():
    d = sample_doc().to_dict()
    d["pages"][0]["blocks"].append({"type": "chart3d", "id": "x1", "data": [1, 2, 3]})
    d["pages"][0]["blocks"][0]["future_prop"] = {"a": 1}
    d["future_doc_key"] = "keep me"
    doc = Document.from_dict(d)
    assert isinstance(doc.pages[0].blocks[-1], UnknownBlock)
    out = doc.to_dict()
    assert out["pages"][0]["blocks"][-1] == {"type": "chart3d", "id": "x1", "data": [1, 2, 3]}
    assert out["pages"][0]["blocks"][0]["future_prop"] == {"a": 1}
    assert out["future_doc_key"] == "keep me"


def test_third_party_block_registration():
    from dataclasses import dataclass

    @register_block
    @dataclass
    class StampBlock(Block):
        type = "stamp-test"
        text: str = ""

    b = block_from_dict({"type": "stamp-test", "text": "PAID"})
    assert isinstance(b, StampBlock) and b.text == "PAID"


def test_blank_vs_filled_table():
    doc = sample_doc()
    tbl = doc.pages[0].blocks[4]
    filled = resolve(doc, "filled").pages[0].blocks[4].data
    assert filled["cells"][0][3] == "30"
    assert filled["cells"][1][3] == "21,5"  # Romanian decimal comma
    assert filled["totals"][3] == "51,5"
    blank = resolve(doc, "blank").pages[0].blocks[4].data
    assert len(blank["cells"]) == tbl.blank_rows
    assert all(c == "" for r in blank["cells"] for c in r)
    assert blank["totals"] == {3: ""}


def test_blank_vs_filled_fields():
    doc = sample_doc()
    f = resolve(doc, "filled").pages[0].blocks
    assert f[2].data["text"] == "01.01.2026 – 31.01.2026"
    assert f[3].data["text"] == "12,5 mc"
    b = resolve(doc, "blank").pages[0].blocks
    assert b[2].data["text"] == "" and b[3].data["text"] == ""


def test_cleared_for_empty_insert():
    t = utility_table().cleared()
    assert t.rows == [] and t.totals and len(t.columns) == 4
    assert FieldBlock(label="x", value="1").cleared().value is None


def test_formula_error_displayed():
    t = TableBlock(columns=[Column("a"), Column("b")])
    t.add_row(["1", "=A1/0"])
    doc = Document(pages=[__import__("formwork.core.model", fromlist=["Page"]).Page([t])])
    assert resolve(doc, "filled").pages[0].blocks[0].data["cells"][0][1] == "#DIV/0!"


def test_decimal_precision_in_totals():
    t = TableBlock(columns=[Column("a", decimals=2)])
    for v in ("0.1", "0.2"):
        t.add_row([v])
    t.set_total(0, "=SUM(A1:A2)")
    r = t.evaluate(__import__("formwork.core.modes", fromlist=["SimpleEngine"]).SimpleEngine())
    assert r.totals[0] == D("0.3")


def test_column_default_formula_is_always_a_formula():
    from formwork.core.blocks import Column
    assert Column("x", formula="A1+1").formula == "=A1+1"
    assert Column("x", formula="=A1+1").formula == "=A1+1"
    assert Column("x").formula is None
