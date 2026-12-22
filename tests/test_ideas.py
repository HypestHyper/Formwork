"""Spreadsheet files, batch filling, next month's copy, find and replace, versions and backups, tick boxes,
choices, document numbers and fillable PDFs."""

import io
import zipfile
from datetime import date

import pytest

from formwork.core.backup import back_up, back_up_if_due, documents_in, list_backups, recover
from formwork.core.batch import fill, label_of, matches, records, slots
from formwork.core.blocks import Column, FieldBlock, TableBlock, TextBlock
from formwork.core.find import find, replace_all
from formwork.core.library import Library
from formwork.core.localization import EN, RO
from formwork.core.model import Document, Page
from formwork.core.pages import circle, new_frame
from formwork.core.paste import Grid, to_table
from formwork.core.rollover import Plan, add_months, roll_over, suggest
from formwork.core.sheets import SheetError, read_table, write_csv, write_xlsx

pypdf = pytest.importorskip("pypdf")


def _table() -> TableBlock:
    t = TableBlock(columns=[Column("Item"), Column("Qty", "number"), Column("Cost", "number", "=[Qty]*2")])
    for item, qty in (("Pens", "3"), ("+1 trick", "4.5")):
        t.add_row()
        t.rows[-1][0], t.rows[-1][1] = item, qty
    t.totals = {"1": "=SUM([Qty])"}
    return t


def test_tables_go_to_csv_and_excel_and_back():
    t = _table()
    csv_text = write_csv(t, EN).decode("utf-8-sig")
    assert csv_text.splitlines()[0] == "Item,Qty,Cost" and "TOTAL,7.5," in csv_text
    assert "'+1 trick" in csv_text and not csv_text.rstrip().endswith("'")   # never runs in a spreadsheet; empty stays empty
    assert write_csv(t, RO).decode("utf-8-sig").splitlines()[2].count(";") == 2
    data = write_xlsx(t)
    assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    grid = read_table("x.xlsx", data)
    assert grid.rows[0] == ["Item", "Qty", "Cost"] and grid.rows[1] == ["Pens", "3", "6"] and grid.rows[-1][1] == "7.5"
    again = to_table(grid, EN)
    assert [c.kind for c in again.columns] == ["text", "number", "number"] and again.totals == {"1": "=SUM([Qty])"}
    assert read_table("l.csv", "Nume;Suma\nȘtefan;1,5\n".encode()).rows == [["Nume", "Suma"], ["Ștefan", "1,5"]]
    assert read_table("old.csv", "Nume,x\nBraşov,1\n".encode("cp1250")).rows[1][0] == "Braşov"
    for name, junk in (("a.xlsx", b"PK\x03\x04junk"), ("a.xls", b"\xd0\xcf"), ("a.csv", b""), ("a.xlsx", write_xlsx(TableBlock()))):
        with pytest.raises(SheetError):
            read_table(name, junk)


def _form() -> Document:
    return Document(title="Notice", pages=[Page([
        TextBlock(text="Dear {{Name}}, flat {{ flat }} owes {{Missing}}.", runs=[[0, 4, "b"], [38, 42, "i"]]),
        FieldBlock(label="Name"), FieldBlock(label="Amount", kind="number"), FieldBlock(label="Paid", kind="check"),
        FieldBlock(label="Due", kind="date")])])


def test_one_form_many_copies_from_a_list():
    doc = _form()
    grid = Grid([["name", "FLAT", "Amount", "Paid", "Due", "ignored"], ["Ana", "4", "1,250.5", "yes", "05.03.2027", "z"],
                 ["Ion", "7", "", "", "", ""], ["", "", "", "", "", ""]])
    assert slots(doc) == ["Name", "Amount", "Paid", "Due", "flat", "Missing"]
    assert matches(doc, grid) == ["Name", "Amount", "Paid", "Due", "flat"]
    rows = records(grid)
    assert len(rows) == 2 and label_of(rows[0], 1) == "Ana"
    copy = fill(doc, rows[0])
    blocks = copy.pages[0].blocks
    assert blocks[0].text == "Dear Ana, flat 4 owes {{Missing}}."
    assert [b.value for b in blocks[1:]] == ["Ana", "1250.5", "1", "2027-03-05"]
    assert copy.id != doc.id and doc.pages[0].blocks[1].value is None


def test_next_months_copy_carries_readings_over():
    table = TableBlock(columns=[Column("Flat"), Column("Index vechi", "number"), Column("Index nou", "number"),
                                Column("Consum", "number", "=[Index nou]-[Index vechi]"), Column("Citit", "date")])
    table.add_row()
    table.rows[0][0], table.rows[0][1], table.rows[0][2], table.rows[0][4] = "1", "100", "130", "2027-01-31"
    doc = Document(title="Water", pages=[Page([FieldBlock(label="Month", kind="date", value="2027-01-31"),
                                               FieldBlock(label="No", kind="serial", value="7"), table])])
    plan = suggest(doc)
    assert plan.tables[table.id].carry == {2: 1} and plan.tables[table.id].clear == {2}
    new = roll_over(doc, plan, "Water February")
    month, serial, t = new.pages[0].blocks
    assert t.rows[0][:3] == ["1", "130", None] and t.rows[0][4] == "2027-02-28" and month.value == "2027-02-28"
    assert serial.value is None and new.title == "Water February" and table.rows[0][2] == "130"
    assert add_months(date(2026, 12, 15), 2) == date(2027, 2, 15) and add_months(date(2027, 2, 28), 1) == date(2027, 3, 31)
    assert roll_over(doc, Plan(months=0)).pages[0].blocks[0].value == "2027-01-31"


def test_find_and_replace_everywhere_keeping_formatting():
    doc = _form()
    doc.pages[0].blocks.append(_table())
    doc.layout.pages = {"1": {"frames": [new_frame(circle(0, 0, 50, 50), text="Pens and pens")]}}
    assert sum(n for _b, n in find(doc, "pens")) == 3 and sum(n for _b, n in find(doc, "pens", match_case=True)) == 1
    assert replace_all(doc, "pens", "Pencils") == 3
    assert doc.pages[0].blocks[-1].rows[0][0] == "Pencils" and doc.layout.pages["1"]["frames"][0]["text"] == "Pencils and Pencils"
    text = doc.pages[0].blocks[0]
    assert replace_all(doc, "Dear", "Hello there", whole_word=True) == 1
    assert text.text.startswith("Hello there {{Name}}")
    marked = [text.text[a:b] for a, b, _s in text.runs]
    assert marked[0].startswith("Hello") and marked[1] in "{{Missing}}."          # still on the same words
    assert replace_all(doc, "", "x") == 0


def test_versions_are_kept_as_you_work(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("formwork.core.library.time.time", lambda: clock[0])
    lib = Library(tmp_path / "l.db")
    doc = Document(title="v1")
    lib.save_document(doc)
    for title, later in (("v2", 10), ("v3", 400), ("v4", 20), ("v5", 600)):
        clock[0] += later
        doc.title = title
        lib.save_document(doc)
    kept = [lib.load_version(v).title for v, _when in lib.list_versions(doc.id)]
    assert kept == ["v3", "v1"]                                      # at most one every five minutes
    lib.delete_document(doc.id)
    assert lib.list_versions(doc.id) == []
    assert [lib.next_number("inv"), lib.next_number("inv"), lib.next_number("other")] == [1, 2, 1]
    assert lib.list_documents() == []


def test_backups_rotate_and_documents_come_back_as_copies(tmp_path):
    lib = Library(tmp_path / "l.db")
    folder = tmp_path / "backups"
    assert back_up_if_due(lib, folder) is None                       # nothing to keep yet
    doc = Document(title="Precious", meta={"tags": ["bills", "Bills", " ", "2027"]})
    lib.save_document(doc)
    assert back_up_if_due(lib, folder) is not None and back_up_if_due(lib, folder) is None
    for i in range(5):
        back_up(lib, folder, keep=3, now=2_000_000_000 + i)
    assert len(list_backups(folder)) == 4                           # three of one day, plus today's
    assert lib.list_documents()[0].tags == ("bills", "2027")
    newest = list_backups(folder)[0]
    lib.delete_document(doc.id)
    assert [t for _i, t, _u in documents_in(newest)] == ["Precious"]
    new_id = recover(lib, newest, doc.id)
    assert new_id != doc.id and lib.load_document(new_id).title == "Precious (recovered)"


def test_tick_boxes_choices_numbers_and_a_fillable_pdf():
    from formwork.render.options import ExportOptions
    from formwork.render.pdf import render_many, render_pdf

    table = _table()
    doc = Document(title="f", pages=[Page([
        FieldBlock(label="Agree", kind="check", value="1"), FieldBlock(label="Meter", kind="choice", options=["Water", "Gas", " "], value="Gas"),
        FieldBlock(label="No", kind="serial", value="INV-7"), FieldBlock(label="Name", value="Ana"), table])])

    def text(mode):
        return pypdf.PdfReader(io.BytesIO(render_pdf(doc, mode))).pages[0].extract_text()

    assert "☒" in text("filled") and "Gas" in text("filled") and "Water" not in text("filled")
    blank = text("blank")
    assert "☐" in blank and "Water" in blank and "Gas" in blank and "INV-7" in blank and "Ana" not in blank
    reader = pypdf.PdfReader(io.BytesIO(render_pdf(doc, "filled", options=ExportOptions(fillable=True))))
    values = {k: v.get("/V") for k, v in (reader.get_fields() or {}).items()}
    assert len(values) >= 6 and "Ana" in values.values() and "Pens" in values.values()
    assert "Ana" not in [v.get("/V") for v in pypdf.PdfReader(io.BytesIO(
        render_pdf(doc, "blank", options=ExportOptions(fillable=True)))).get_fields().values()]
    many = pypdf.PdfReader(io.BytesIO(render_many([fill(_form(), {"name": n}) for n in ("Ana", "Ion", "Dan")])))
    assert len(many.pages) == 3 and "Dan" in many.pages[2].extract_text()
    assert Document.from_dict(doc.to_dict()).pages[0].blocks[1].options == ["Water", "Gas", " "]
