"""Regression tests for problems found by the code review."""
import json
from decimal import Decimal as D

import pytest

from formwork.core.blocks import Column, FieldBlock, TableBlock
from formwork.core.formulas import ErrorValue, SheetData, SimpleEngine, parse_raw
from formwork.core.library import Library, Scan
from formwork.core.localization import RO, format_number
from formwork.core.model import Document, Letterhead, Page, UnknownBlock, safe_font_family
from formwork.core.modes import resolve
from formwork.core.session import EditSession
from formwork.render import render_html

eng = SimpleEngine()


def table_doc(table):
    return Document(pages=[Page([table])], locale="ro")


def test_text_column_prints_exactly_what_was_typed_but_still_sums():
    t = TableBlock(columns=[Column("Phone", "text"), Column("Qty", "number")])
    t.add_row(["0722123456", "2"])
    t.add_row(["007", "3"])
    t.add_row(["1e3", "4"])
    t.set_total(1, "=SUM([Qty])")
    t.set_total(0, "=SUM([Phone])")  # numbers typed in a text column still add up
    data = resolve(table_doc(t), "filled").pages[0].blocks[0].data
    assert [r[0] for r in data["cells"]] == ["0722123456", "007", "1e3"]
    assert data["totals"][1] == "9" and data["totals"][0] == "722124463"  # 722123456 + 7 + 1000
    # the unfocused editor cell uses the same text
    from formwork.core.modes import FILLED, ResolveContext
    assert t.cell_text(0, 0, D(722123456), ResolveContext(FILLED)) == "0722123456"


def test_only_plain_numbers_are_numbers():
    assert parse_raw("1_000") == "1_000" and parse_raw("nan") == "nan" and parse_raw("Infinity") == "Infinity"
    assert parse_raw(" 12.5 ") == D("12.5") and parse_raw("1e3") == D("1E+3")
    r = eng.evaluate(SheetData(["a"], [["nan", "x"], ["=A1+1"]]))
    assert r.cells[1][0] == ErrorValue("#VALUE!")


def test_number_field_uses_document_locale_and_legacy_values_still_print():
    doc = Document(locale="ro", pages=[Page([FieldBlock(label="i", kind="number", value="1234.5", unit="mc")])])
    assert resolve(doc, "filled").pages[0].blocks[0].data["text"] == "1234,5 mc"
    doc.pages[0].blocks[0].value = "1234,5"  # typed in Romanian by an older version
    assert resolve(doc, "filled").pages[0].blocks[0].data["text"] == "1234,5 mc"
    doc.pages[0].blocks[0].kind, doc.pages[0].blocks[0].value, doc.pages[0].blocks[0].value_end = "period", "2026-01-01", "2026-01-31"
    assert resolve(doc, "filled").pages[0].blocks[0].data["text"] == "01.01.2026 – 31.01.2026"


def test_letterhead_font_cannot_inject_css():
    evil = "x; } .lh-footer::after { content: url(http://attacker/p) } body { a:"
    assert "}" not in safe_font_family(evil) and "url" not in safe_font_family(evil) and ";" not in safe_font_family(evil)
    assert safe_font_family("Noto Sans, serif") == '"Noto Sans", serif'
    assert safe_font_family("") == "sans-serif" and safe_font_family("{}") == "sans-serif"
    lh = Letterhead(font_family=evil, footer="f")
    html = render_html(resolve(Document(), "filled"), letterhead=lh)
    assert "attacker" not in html and ".lh-footer::after" not in html
    assert "attacker" not in Letterhead.from_dict({"font_family": evil}).font_family


def test_duplicated_unknown_block_gets_its_own_saved_id():
    s = EditSession(Document(title="d"))
    s.add_block(UnknownBlock.from_dict({"type": "future", "id": "abc", "x": 1}))
    dup = s.duplicate_block(s.doc.pages[0].blocks[0])
    ids = [b["id"] for b in s.doc.to_dict()["pages"][0]["blocks"]]
    assert len(set(ids)) == 2 and dup.id in ids
    again = Document.from_dict(s.doc.to_dict())
    assert [b.id for b in again.pages[0].blocks] == ids


def test_hostile_totals_keys_and_names_do_not_crash():
    d = {"pages": [{"blocks": [{"type": "table", "columns": [{"name": "a]b"}, {"name": "ok"}],
                                "rows": [["1", True, "x"]], "totals": {"²": "=1", "9" * 30: "=2", "1": "=SUM([ok])"}}]}]}
    doc = Document.from_dict(d)
    t = doc.pages[0].blocks[0]
    assert [c.name for c in t.columns] == ["ab", "ok"] and t.totals == {"1": "=SUM([ok])"}
    assert t.rows == [["1", None, "x"]]  # a bad cell becomes empty, later cells keep their column
    render_html(resolve(doc))


def test_ranges_past_the_last_row_use_existing_rows_and_iferror_catches_overflow():
    r = eng.evaluate(SheetData(["a"], [["1"], ["2"]], {0: "=SUM(A1:A10)"}))
    assert r.totals[0] == 3
    r = eng.evaluate(SheetData(["a"], [["=IFERROR(ROUND(12345678901234567890123456789,2),7)"]]))
    assert r.cells[0][0] == 7
    assert eng.evaluate(SheetData(["a"], [["=A9"]])).cells[0][0] == ErrorValue("#REF!")  # a single missing cell still is


def test_number_formatting_never_raises_and_has_no_negative_zero():
    assert format_number(D("12345678901234567890"), RO, 10).endswith("E+19")
    assert format_number(D("-0.001"), RO, 2) == "0,00" and format_number(D("-0.4"), RO, 0) == "0" and format_number(D("1.125"), RO, 2) == "1,13"
    assert format_number(D("-1.5"), RO, 1) == "-1,5"


def test_settings_survive_garbage_and_save_atomically(tmp_path):
    from formwork.settings import Settings
    p = tmp_path / "s.json"
    p.write_text("[]")
    assert Settings.load(p) == Settings()
    Settings(seed="7aa7ff").save(p)
    assert json.loads(p.read_text())["seed"] == "7aa7ff" and not list(tmp_path.glob("*.tmp"))


def test_migrations_can_be_rerun_after_a_crash():
    from formwork.core import library as L
    lib = Library(":memory:")
    for m in L._migrations:
        m(lib.conn)  # tables already exist: must not raise


def test_bundle_carries_letterhead_logos_and_ignores_bad_assets():
    a = Library(":memory:")
    aid = a.add_asset("logo.png", "image/png", b"\x89PNGdata")
    a.save_letterhead(Letterhead(name="L", logo_asset=aid))
    bundle = json.loads(json.dumps(a.export_bundle()))
    assert bundle["assets"][0]["id"] == aid
    b = Library(":memory:")
    bundle["assets"] += [{"id": 5}, {"id": "x", "mime": "text/html", "data": "AAAA"}, {"id": "y", "mime": "image/png", "data": "!!notbase64"}, "junk"]
    b.import_bundle(bundle)
    assert b.get_asset(aid) == ("logo.png", "image/png", b"\x89PNGdata")
    with pytest.raises(KeyError):
        b.get_asset("x")


def test_scan_list_can_skip_the_text():
    lib = Library(":memory:")
    aid = lib.add_asset("s.png", "image/png", b"x")
    lib.save_scan(Scan("t", aid, "long recognized text " * 100))
    assert lib.list_scans(with_text=False)[0].text == "" and lib.list_scans()[0].text.startswith("long")


def test_motion_rules_hold_for_every_transition_in_the_stylesheet():
    """ui/motion.py promises: spatial springs for transform/radius, effects for colour/opacity, never sizes."""
    import re
    from formwork.ui.motion import EFFECT_PROPS, SPATIAL_PROPS
    from formwork.ui.style import CSS
    for m in re.finditer(r"transition:([^;]+);", CSS.replace("\n", " ")):
        for part in (p.strip() for p in m.group(1).split(",")):
            prop, token = part.split()[0], part.split()[1]
            if prop in SPATIAL_PROPS:
                assert token.startswith("{SP_"), part
            elif prop in EFFECT_PROPS:
                assert token.startswith("{FX_"), part
            else:
                raise AssertionError(f"transition on {prop!r} is not allowed (sizes must not animate): {part}")


def test_second_review_wrong_values():

    from formwork.core.batch import convention_of, fill, records
    from formwork.core.blocks import Column, FieldBlock, TableBlock, TextBlock
    from formwork.core.find import replace_all
    from formwork.core.formulas import SimpleEngine
    from formwork.core.localization import EN
    from formwork.core.model import Document, Page
    from formwork.core.paste import read_grid, to_table
    from formwork.core.rollover import roll_over, suggest
    from formwork.core.sheets import read_table, write_xlsx

    # Excel numbers stay what they are in a Romanian document
    table = TableBlock(columns=[Column("R", "number")])
    for v in ("125.375", "0.125", "12.5"):
        table.add_row()
        table.rows[-1][0] = v
    grid = read_table("a.xlsx", write_xlsx(table))
    assert to_table(grid, RO).rows == [["125.375"], ["0.125"], ["12.5"]]
    doc = Document(locale="ro", pages=[Page([FieldBlock(label="R", kind="number"), FieldBlock(label="No", kind="serial", value="X1")])])
    copy = fill(doc, records(grid)[0], convention_of(grid, doc))
    assert copy.pages[0].blocks[0].value == "125.375" and copy.pages[0].blocks[1].value is None
    assert [r[0] for r in to_table(read_grid(None, '"Alfa" SRL\t1\nBeta\t2\n'), EN).rows] == ['"Alfa" SRL', "Beta"]
    # sums see comma decimals typed into text columns
    t = TableBlock(columns=[Column("a")], totals={"0": "=SUM(A1:A2)"})
    t.rows = [["12,5"], ["7,5"]]
    assert t.evaluate(SimpleEngine(), RO).totals[0] == D("20.0")
    # A1 references stay on their cells
    t = TableBlock(columns=[Column("a", "number"), Column("b", "number")])
    t.rows = [["5", "=A1*2"]]
    t.insert_column(0, Column("n"))
    t.insert_row(0)
    assert t.rows[1][2] == "=B2*2" and t.evaluate(SimpleEngine()).cells[1][2] == D(10)
    t.delete_column(1)
    assert str(t.evaluate(SimpleEngine()).cells[1][1]) != "0" and t.rows[1][1] != "=B2*2"
    # replacing in two places keeps bold on its word only
    p = TextBlock(text="foo and bold word and foo", runs=[[8, 12, "b"]])
    d = Document(pages=[Page([p])])
    assert replace_all(d, "foo", "barbar") == 2 and [p.text[a:b] for a, b, _ in p.runs] == ["bold"]
    # next copy keeps an old value when there is no new one, and moves a carried date once
    t = TableBlock(columns=[Column("Old reading", "number"), Column("New reading", "number"),
                            Column("Old date", "date"), Column("New date", "date")])
    t.rows = [["50", None, "2026-10-31", "2026-11-30"]]
    d = Document(pages=[Page([t])])
    new = roll_over(d, suggest(d)).pages[0].blocks[0]
    assert new.rows[0] == ["50", None, "2026-11-30", None]
