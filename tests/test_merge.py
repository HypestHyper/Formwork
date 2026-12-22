
from formwork.core.blocks import Column, TableBlock
from formwork.core.model import Document, Page
from formwork.core.modes import resolve
from formwork.render import render_html


def grid(rows=4, cols=4) -> TableBlock:
    t = TableBlock(columns=[Column(f"C{i + 1}") for i in range(cols)])
    for r in range(rows):
        t.add_row([f"{r}{c}" for c in range(cols)])
    return t


def test_merge_keeps_only_the_top_left_content_and_split_restores_cells():
    t = grid()
    assert t.merge(1, 1, 2, 2)
    assert t.spans == [{"r": 1, "c": 1, "rows": 2, "cols": 2}]
    assert t.rows[1][1] == "11" and t.rows[1][2] is None and t.rows[2][1] is None and t.rows[2][2] is None
    assert t.rows[0][1] == "01" and t.rows[3][3] == "33"           # neighbours untouched
    assert t.covering(2, 2) is t.spans[0] and t.is_covered(2, 2) and not t.is_covered(1, 1)
    assert t.unmerge(2, 1) and t.spans == [] and not t.unmerge(0, 0)


def test_merge_corners_in_any_order_and_growth_over_touched_merges():
    t = grid()
    assert t.merge(2, 2, 1, 1)                                     # drawn bottom-right to top-left
    assert t.merge(0, 0, 1, 1)                                     # touches the existing area: grows to include it
    assert t.spans == [{"r": 0, "c": 0, "rows": 3, "cols": 3}]
    assert not t.merge(0, 0, 0, 0)                                 # one cell is not a merge
    assert not t.merge(0, 0, 9, 9) and not t.merge(-3, 0, 1, 1)


def test_header_merges_sideways_only():
    t = grid()
    assert t.merge(-1, 0, -1, 2) and t.spans == [{"r": -1, "c": 0, "rows": 1, "cols": 3}]
    assert not t.merge(-1, 0, 1, 0)                                # header + body can't join
    assert not t.merge(-1, 1, -1, 1)
    assert t.rows[0][0] == "00"                                    # header merges never clear body cells


def test_inserting_and_deleting_rows_and_columns_keeps_merges_consistent():
    t = grid()
    t.merge(1, 1, 2, 2)
    t.insert_row(0)                                                # above: the area moves down
    assert t.spans[0]["r"] == 2 and len(t.rows) == 5
    t.insert_row(3)                                                # inside it: the area grows
    assert (t.spans[0]["r"], t.spans[0]["rows"]) == (2, 3)
    t.delete_row(3)
    assert t.spans[0]["rows"] == 2
    t.insert_column(0, Column("new"))
    assert t.spans[0]["c"] == 2 and all(len(r) == 5 for r in t.rows)
    t.delete_column(3)                                             # a column inside it
    assert t.spans[0]["cols"] == 1 and t.spans[0]["rows"] == 2
    t.delete_row(2)
    t.delete_row(2)
    assert t.spans == []                                           # nothing left that is merged


def test_totals_shift_with_column_edits():
    t = grid()
    t.set_total(2, "=SUM([C3])")
    t.insert_column(1, Column("x"))
    assert t.totals == {"3": "=SUM([C3])"}
    t.delete_column(0)
    assert t.totals == {"2": "=SUM([C3])"}
    t.delete_column(2)
    assert t.totals == {}


def test_header_merge_follows_column_edits_and_clearing_for_reordering():
    t = grid()
    t.merge(-1, 1, -1, 2)
    t.insert_row(0)
    assert t.spans[0]["r"] == -1                                   # body-row edits don't touch the header
    t.insert_column(0, Column("n"))
    assert t.spans[0]["c"] == 2
    t.clear_spans_in_columns(2, 3)
    assert t.spans == []


def test_valid_spans_drops_what_cannot_be_drawn():
    t = grid(2, 3)
    t.spans = [{"r": 0, "c": 0, "rows": 2, "cols": 2}, {"r": 1, "c": 1, "rows": 1, "cols": 2},   # overlaps the first
               {"r": 0, "c": 2, "rows": 5, "cols": 1}, {"r": 0, "c": 0, "rows": 1, "cols": 1},
               {"r": -1, "c": 0, "rows": 2, "cols": 2}, {"r": 0, "c": 2, "rows": 2, "cols": 1}]
    assert t.valid_spans(2) == [{"r": 0, "c": 0, "rows": 2, "cols": 2}, {"r": 0, "c": 2, "rows": 2, "cols": 1}]


def test_html_uses_colspan_and_rowspan_and_skips_covered_cells():
    t = grid(3, 3)
    t.merge(-1, 0, -1, 1)
    t.merge(0, 0, 1, 0)
    t.merge(1, 1, 1, 2)
    doc = Document(pages=[Page([t])])
    for mode in ("filled", "blank"):
        html = render_html(resolve(doc, mode))
        assert 'colspan="2" style="text-align:center"' in html
        assert 'rowspan="2"' in html and html.count('colspan="2"') == 2
    filled = render_html(resolve(doc, "filled"))
    body = filled.split("<tbody>")[1].split("</tbody>")[0]
    assert body.count("<td") == 9 - 1 - 1             # 3x3 minus one covered by the column merge and one by the row merge


def test_merged_table_survives_save_load_and_hostile_spans():
    t = grid()
    t.merge(0, 0, 1, 1)
    again = Document.from_dict(Document(pages=[Page([t])]).to_dict()).pages[0].blocks[0]
    assert again.spans == t.spans
    d = Document(pages=[Page([t])]).to_dict()
    d["pages"][0]["blocks"][0]["spans"] = [{"r": "x"}, {"r": 0, "c": 0, "rows": -1, "cols": 2}, "junk", None,
                                           {"r": 0, "c": 0, "rows": 10**12, "cols": 1}, {"r": 0, "c": 0, "rows": 2, "cols": 2}]
    hostile = Document.from_dict(d).pages[0].blocks[0]
    assert hostile.spans == [{"r": 0, "c": 0, "rows": 2, "cols": 2}]
    render_html(resolve(Document(pages=[Page([hostile])])))


def test_merge_pdf_page_count_and_text(tmp_path):
    import io
    from pypdf import PdfReader
    from formwork.render import render_pdf
    t = grid(3, 3)
    t.merge(-1, 0, -1, 2)
    pages = PdfReader(io.BytesIO(render_pdf(Document(pages=[Page([t])]), "filled"))).pages
    assert len(pages) == 1 and "C1" in pages[0].extract_text()
