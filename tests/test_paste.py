"""Spreadsheet cells on the clipboard become tables."""

from formwork.core.localization import EN, RO
from formwork.core.paste import read_grid, to_table

SHEETS = """<meta charset="utf-8"><google-sheets-html-origin><style type="text/css">td {border:1px}</style>
<table xmlns="http://www.w3.org/1999/xhtml"><colgroup><col width="100"/></colgroup><tbody>
<tr><td>Item</td><td>Qty</td><td>Price</td><td>Bought</td></tr>
<tr><td>Paper</td><td data-sheets-value="x">4</td><td>12.50</td><td>2026-03-01</td></tr>
<tr><td>Toner</td><td>1</td><td>1,210.00</td><td>2026-03-02</td></tr>
<tr><td>Total</td><td>5</td><td>1,222.50</td><td></td></tr></tbody></table>"""

EXCEL = """<html xmlns:x="urn:schemas-microsoft-com:office:excel"><head><style>.xl65{mso-number-format:0}</style></head>
<body><table><tr><th colspan=2>Contact<br>details</th><th>Code</th></tr>
<tr><td rowspan="2">Front desk</td><td>0268 000</td><td>007</td></tr>
<tr><td>0268 111</td><td>010</td></tr>
<tr><td colspan="3">Closed on holidays</td></tr></table></body></html>"""


def test_google_sheets_numbers_dates_and_a_sum_row():
    table = to_table(read_grid(SHEETS, "ignored"), RO)          # the numbers use a point even in a Romanian document
    assert [c.name for c in table.columns] == ["Item", "Qty", "Price", "Bought"]
    assert [c.kind for c in table.columns] == ["text", "number", "number", "date"]
    assert table.rows == [["Paper", "4", "12.50", "2026-03-01"], ["Toner", "1", "1210.00", "2026-03-02"]]
    assert table.totals == {"1": "=SUM([Qty])", "2": "=SUM([Price])"}


def test_excel_merged_cells_and_codes_stay_text():
    table = to_table(read_grid(EXCEL, None), EN)
    assert [c.name for c in table.columns] == ["Contact details", "Column 2", "Code"]
    assert table.columns[2].kind == "text" and table.rows[0][2] == "007"        # leading zeros are kept
    spans = sorted((s["r"], s["c"], s["rows"], s["cols"]) for s in table.spans)
    assert spans == [(-1, 0, 1, 2), (0, 0, 2, 1), (2, 0, 1, 3)]


def test_tab_separated_text_from_calc():
    text = 'Name\tAmount\tNote\nAna\t1.250,5\t"two\nlines"\nIon\t3\t"say ""hi"""\n'
    table = to_table(read_grid(None, text), EN)
    assert table.rows == [["Ana", "1250.5", "two lines"], ["Ion", "3", 'say "hi"']]      # comma decimals recognised
    numbers = to_table(read_grid(None, "1\t2\r\n3\t4\r\n"), EN)
    assert [c.name for c in numbers.columns] == ["Column 1", "Column 2"] and len(numbers.rows) == 2   # no headings


def test_ordinary_text_is_not_mistaken_for_a_table():
    for text in ("just words", "one\ntwo\nthree", "a paragraph with a\ttab\nand more\nand more\nlines", "cell", ""):
        assert read_grid(None, text) is None, text
    assert read_grid("<p>no table here</p>", "plain") is None
    assert read_grid("<table><tr><td>one cell</td></tr></table>", None) is None
    assert read_grid("<table><tr><td colspan=999999999>x</td><td rowspan=999999999>y</td></tr></table>", None).width <= 40


def test_a_total_that_is_not_a_sum_is_kept_as_typed():
    table = to_table(read_grid(None, "A\tB\nx\t1\ny\t2\nTotal\t10\n"), EN)
    assert table.totals == {} and table.rows[-1] == ["Total", "10"]
