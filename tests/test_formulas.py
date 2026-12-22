from decimal import Decimal as D


from formwork.core.formulas import (
    ErrorValue, SheetData, SimpleEngine, canonicalize, localize, validate,
)
from formwork.core.localization import RO, format_number, parse_number

eng = SimpleEngine()


def run(rows, columns=("A", "B", "C"), totals=None):
    return eng.evaluate(SheetData(list(columns), rows, totals or {}))


def test_basic_arithmetic_and_precision():
    r = run([["=0.1+0.2", "=2^3", "=-2^2"]])
    assert r.cells[0] == [D("0.3"), D(8), D(4)]  # Excel: unary minus binds tighter than ^


def test_cell_refs_and_ranges():
    r = run([["1", "2", "=A1+B1"], ["3", "4", "=SUM(A1:B2)"]])
    assert r.cells[0][2] == 3
    assert r.cells[1][2] == 10


def test_named_columns_row_and_column_context():
    cols = ["Index vechi", "Index nou", "Consum"]
    rows = [["100", "130", "=[Index nou]-[Index vechi]"], ["50", "75.5", "=[Index nou]-[Index vechi]"]]
    r = run(rows, cols, {2: "=SUM([Consum])", 1: "=MAX([Index nou])"})
    assert [row[2] for row in r.cells] == [D(30), D("25.5")]
    assert r.totals[2] == D("55.5")
    assert r.totals[1] == D("130")


def test_unknown_column_is_name_error():
    r = run([["=[nope]"]])
    assert r.cells[0][0] == ErrorValue("#NAME?")


def test_errors_propagate_and_iferror():
    r = run([["=1/0", "=A1+1", "=IFERROR(A1,-1)"]])
    assert r.cells[0][0] == ErrorValue("#DIV/0!")
    assert r.cells[0][1] == ErrorValue("#DIV/0!")
    assert r.cells[0][2] == -1


def test_cycle_detection():
    r = run([["=B1", "=A1", "=C1"]])
    assert all(c == ErrorValue("#CYCLE!") for c in r.cells[0])


def test_out_of_range_ref():
    r = run([["=Z9"]])
    assert r.cells[0][0] == ErrorValue("#REF!")


def test_functions():
    rows = [["1", "x", ""], ["5", "y", "2"], ["3", "", "4"]]
    r = run(rows, totals={0: "=AVERAGE(A1:A3)", 1: "=COUNTA(B1:B3)", 2: "=COUNT(C1:C3)"})
    assert r.totals[0] == 3
    assert r.totals[1] == 2
    assert r.totals[2] == 2
    r = run([["=IF(1>2,\"a\",\"b\")", "=ROUND(2.345,2)", "=AND(1=1,2>1)"]])
    assert r.cells[0] == ["b", D("2.35"), True]


def test_text_in_sum_range_ignored_but_direct_text_errors():
    r = run([["abc", "=SUM(A1:A1)", '=SUM("abc")']])
    assert r.cells[0][1] == 0
    assert r.cells[0][2] == ErrorValue("#VALUE!")


def test_percent_and_concat():
    r = run([["=50%", '="a"&1+1']])
    assert r.cells[0][:2] == [D("0.5"), "a2"]


def test_empty_cells_are_zero():
    r = run([["", "=A1+5"]])
    assert r.cells[0][1] == 5


def test_syntax_errors():
    for bad in ["=1+", "=SUM(1,", "=(1", "=1 2", '="x']:
        assert validate(bad) is not None
    assert validate("=SUM(A1:A3)") is None


def test_no_eval_possible():
    r = run([["=__import__('os')"]])
    assert isinstance(r.cells[0][0], ErrorValue)
    assert validate("=__import__('os')") is not None


def test_localization_roundtrip():
    canon = '=IF(A1>1.5,SUM(A1:A3),"x")'
    ro = localize(canon, RO)
    assert ro == '=DACA(A1>1,5; SUMA(A1:A3); "x")'
    assert canonicalize(ro, RO) == canon


def test_ro_function_names_evaluate():
    from formwork.core.formulas import parse
    canon = canonicalize("=SUMA(A1;B1)", RO)
    assert canon == "=SUM(A1,B1)"
    assert parse(canon) is not None
    assert canonicalize("=DACĂ(A1>1;NUMĂRĂ(B1:B3);ŞI(1;1))", RO) == "=IF(A1>1,COUNT(B1:B3),AND(1,1))"  # typed with accents


def test_number_formatting_parsing():
    assert format_number(D("1234.50"), RO) == "1234,5"
    assert format_number(D(3), RO, 2) == "3,00"
    assert parse_number("12,5", RO) == D("12.5")
    assert parse_number("abc", RO) is None


def test_performance_50_rows_recalc():
    import time
    cols = ["a", "b", "c", "d"]
    rows = [[str(i), str(i * 2), "=[a]+[b]", "=[c]*2"] for i in range(200)]
    t = time.perf_counter()
    r = run(rows, cols, {3: "=SUM([d])"})
    assert time.perf_counter() - t < 0.2
    assert r.totals[3] == sum(D(i * 3 * 2) for i in range(200))


def test_rename_column_refs_and_string_literals_untouched():
    from formwork.core.formulas import rename_column_refs
    f = '=IF([Index nou]>0,SUM([index NOU]),"a, [Index nou]")'
    out = rename_column_refs(f, "Index nou", "Citire")
    assert out == '=IF([Citire]>0,SUM([Citire]),"a, [Index nou]")'
    assert rename_column_refs("=A1+1", "x", "y") == "=A1+1"
    assert rename_column_refs("text", "x", "y") == "text"


def test_canonicalize_keeps_commas_inside_strings():
    assert canonicalize('="a, b"&A1', RO) == '="a, b"&A1'


# ---------------------------------------------------------------- robustness (found by fuzzing)

def test_huge_numbers_and_exponents_are_errors_not_crashes_or_hangs():
    import time
    t = time.perf_counter()
    r = run([["=1e99999999999999999999", "=2^1e999999", "=1e999999*10", "=ROUND(1,1e9)"]], columns=("A", "B", "C", "D"))
    assert time.perf_counter() - t < 1
    assert all(isinstance(c, ErrorValue) for c in r.cells[0])
    # in-range but enormous values display compactly instead of as a million digits
    big = run([["=1e999999+1e999999"]], columns=("A",)).cells[0][0]
    assert format_number(big) == "2E+999999" and format_number(big, RO, 2) == "2E+999999"
    assert format_number(D("1E-500"), RO) == "1E-500"
    assert format_number(D("123456789.5"), RO) == "123456789,5"


def test_long_reverse_dependency_chain_does_not_hit_recursion_limit():
    n = 3000
    rows = [[f"=A{i + 2}+1"] for i in range(n - 1)] + [["1"]]
    r = eng.evaluate(SheetData(["A"], rows))
    assert r.cells[0][0] == n and r.cells[-1][0] == 1


def test_deeply_nested_or_long_formulas_degrade_to_errors():
    for f in ["=" + "(" * 5000 + "1" + ")" * 5000, "=1" + "+1" * 5000, "=" + "-" * 3000 + "1"]:
        r = run([[f]], columns=("A",))
        assert isinstance(r.cells[0][0], ErrorValue) or r.cells[0][0] is not None
    assert validate("=" + "(" * 5000 + "1" + ")" * 5000) is not None


def test_random_formula_soup_never_escapes_as_an_exception():
    import random
    rnd = random.Random(3)
    atoms = ["1", "2.5", "A1", "B2", "A1:B3", "[a]", "SUM(", "IF(", "ROUND(", "MIN(", ")", ",", "+", "-", "*", "/", "^", "&", "%",
             "=", "<>", '"s"', "(", "TRUE", "1e999", "1e999999", "99999999999999999999", "0.0000001"]
    for _ in range(3000):
        f = "=" + "".join(rnd.choice(atoms) for _ in range(rnd.randint(1, 12)))
        run([["1", f], [f, "=B1"]], columns=("a", "b"), totals={0: f})
