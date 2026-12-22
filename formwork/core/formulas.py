"""Excel-style formula engine. Pure Python, no eval, no dependencies.

Canonical formula form: English function names, ',' argument separator, '.' decimals.
Named columns: ``[Index nou]`` is the same-row cell of that column; as a direct
function argument (``SUM([Consum])``) it is the whole data column.
Addresses: columns A, B, ...; rows are 1-based *data* rows (header row not addressable).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, DivisionByZero, InvalidOperation
from functools import lru_cache
from typing import Any, Callable, Protocol

from .localization import EN, Locale, format_number

# ---------------------------------------------------------------- values


@dataclass(frozen=True)
class ErrorValue:
    code: str  # e.g. "#DIV/0!"

    def __str__(self) -> str:
        return self.code


Value = Decimal | str | bool | None | ErrorValue


class FormulaError(Exception):
    """Raised internally; becomes an ErrorValue in results. Syntax errors use '#ERR!'."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


MAX_POWER = Decimal(1_000_000)

DIV0, VALUE, REF, NAME, NUM, CYCLE, SYNTAX = (
    "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#CYCLE!", "#ERR!",
)

# ---------------------------------------------------------------- tokenizer

NUM_T, STR_T, CELL_T, COL_T, FUNC_T, BOOL_T, NAME_T, OP_T, COMMA_T, LP_T, RP_T = (
    "num", "str", "cell", "col", "func", "bool", "name", "op", "comma", "lp", "rp",
)

_CELL_RE = re.compile(r"^([A-Za-z]{1,3})(\d+)$")
_OPS2 = ("<=", ">=", "<>")
_OPS1 = "+-*/^&=<>:%"


@dataclass(frozen=True)
class Token:
    kind: str
    value: str  # canonical text


def tokenize(text: str, loc: Locale = EN) -> list[Token]:
    out: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while True:
                if j >= n:
                    raise FormulaError(SYNTAX, "unterminated string")
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            out.append(Token(STR_T, "".join(buf)))
            i = j + 1
        elif c == "[":
            j = text.find("]", i)
            if j < 0:
                raise FormulaError(SYNTAX, "unterminated [column]")
            out.append(Token(COL_T, text[i + 1 : j].strip()))
            i = j + 1
        elif c.isdigit() or (c == loc.decimal and i + 1 < n and text[i + 1].isdigit()):
            j = i
            while j < n and text[j].isdigit():
                j += 1
            if j < n and text[j] == loc.decimal:
                j += 1
                while j < n and text[j].isdigit():
                    j += 1
            if j < n and text[j] in "eE":
                k = j + 1
                if k < n and text[k] in "+-":
                    k += 1
                if k < n and text[k].isdigit():
                    while k < n and text[k].isdigit():
                        k += 1
                    j = k
            out.append(Token(NUM_T, text[i:j].replace(loc.decimal, ".")))
            i = j
        elif c.isalpha() or c in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_.$"):
                j += 1
            word = text[i:j].replace("$", "")
            k = j
            while k < n and text[k].isspace():
                k += 1
            if k < n and text[k] == "(":
                out.append(Token(FUNC_T, loc.canonical_function(word)))
            elif _CELL_RE.match(word):
                out.append(Token(CELL_T, word.upper()))
            elif word.upper() in ("TRUE", loc.true_word.upper()):
                out.append(Token(BOOL_T, "TRUE"))
            elif word.upper() in ("FALSE", loc.false_word.upper()):
                out.append(Token(BOOL_T, "FALSE"))
            else:
                out.append(Token(NAME_T, word))
            i = j
        elif c == "(":
            out.append(Token(LP_T, c)); i += 1
        elif c == ")":
            out.append(Token(RP_T, c)); i += 1
        elif c == loc.arg_sep:
            out.append(Token(COMMA_T, ",")); i += 1
        elif text[i : i + 2] in _OPS2:
            out.append(Token(OP_T, text[i : i + 2])); i += 2
        elif c in _OPS1:
            out.append(Token(OP_T, c)); i += 1
        else:
            raise FormulaError(SYNTAX, f"unexpected character {c!r}")
    return out


def _render(tokens: list[Token], loc: Locale, pretty: bool = True) -> str:
    parts: list[str] = []
    for t in tokens:
        if t.kind == NUM_T:
            parts.append(t.value.replace(".", loc.decimal))
        elif t.kind == STR_T:
            parts.append('"' + t.value.replace('"', '""') + '"')
        elif t.kind == COL_T:
            parts.append(f"[{t.value}]")
        elif t.kind == FUNC_T:
            parts.append(loc.local_function(t.value))
        elif t.kind == BOOL_T:
            parts.append(loc.true_word if t.value == "TRUE" else loc.false_word)
        elif t.kind == COMMA_T:
            parts.append(loc.arg_sep + (" " if pretty else ""))
        else:
            parts.append(t.value)
    return "".join(parts)


def localize(formula: str, loc: Locale) -> str:
    """Canonical formula (with leading '=') -> text as the user sees it in `loc`."""
    if not formula.startswith("="):
        return formula
    return "=" + _render(tokenize(formula[1:], EN), loc)


def canonicalize(text: str, loc: Locale) -> str:
    """User-typed formula in `loc` -> canonical stored form. Raises FormulaError on bad syntax."""
    if not text.startswith("="):
        return text
    return "=" + _render(tokenize(text[1:], loc), EN, pretty=False)


def rename_column_refs(formula: str, old: str, new: str) -> str:
    """Rewrite ``[old]`` to ``[new]`` in a canonical formula (case-insensitive). Other text is kept."""
    if not formula.startswith("="):
        return formula
    try:
        toks = tokenize(formula[1:], EN)
    except FormulaError:
        return formula
    key = old.strip().casefold()
    hit = False
    out = []
    for t in toks:
        if t.kind == COL_T and t.value.casefold() == key:
            t, hit = Token(COL_T, new), True
        out.append(t)
    return "=" + _render(out, EN, pretty=False) if hit else formula


def shift_cell_refs(formula: str, axis: str, at: int, delta: int) -> str:
    """Keep A1-style references on the same cells after a row ("r") or column ("c") is inserted (delta 1)
    or deleted (delta -1) at 0-based index `at`. A reference to a deleted cell becomes an error."""
    if not formula.startswith("="):
        return formula
    try:
        toks = tokenize(formula[1:], EN)
    except FormulaError:
        return formula

    def parts(value: str) -> tuple[int, int]:
        m = _CELL_RE.match(value)
        col = 0
        for ch in m.group(1).upper():
            col = col * 26 + ord(ch) - 64
        return col - 1, int(m.group(2)) - 1

    def name(col: int, row: int) -> str:
        letters, col = "", col + 1
        while col:
            col, rest = divmod(col - 1, 26)
            letters = chr(65 + rest) + letters
        return f"{letters}{row + 1}"

    out, changed = list(toks), False
    for i, tok in enumerate(toks):
        if tok.kind != CELL_T:
            continue
        col, row = parts(tok.value)
        pos = row if axis == "r" else col
        starts = i + 2 < len(toks) and toks[i + 1].value == ":"
        ends = i >= 2 and toks[i - 1].value == ":"
        if delta > 0:
            pos += delta if pos >= at else 0
        elif pos > at:
            pos += delta
        elif pos == at:
            if ends:
                pos -= 1  # the range loses its last cell
            elif not starts:
                pos = -1  # the cell is gone
        col, row = (col, pos) if axis == "r" else (pos, row)
        new = name(col, row) if col >= 0 and row >= 0 else "ZZZ0"
        if new != tok.value:
            out[i], changed = Token(CELL_T, new), True
    return "=" + _render(out, EN, pretty=False) if changed else formula


# ---------------------------------------------------------------- AST + parser


@dataclass(frozen=True)
class Num:
    v: Decimal

@dataclass(frozen=True)
class Str:
    v: str

@dataclass(frozen=True)
class Bool:
    v: bool

@dataclass(frozen=True)
class Cell:
    col: int
    row: int

@dataclass(frozen=True)
class Range:
    c1: int
    r1: int
    c2: int
    r2: int

@dataclass(frozen=True)
class ColRef:
    name: str

@dataclass(frozen=True)
class Unary:
    op: str
    a: Any

@dataclass(frozen=True)
class Percent:
    a: Any

@dataclass(frozen=True)
class Bin:
    op: str
    a: Any
    b: Any

@dataclass(frozen=True)
class Call:
    name: str
    args: tuple


def col_to_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def index_to_col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(tok: Token) -> Cell:
    m = _CELL_RE.match(tok.value)
    assert m
    return Cell(col_to_index(m.group(1)), int(m.group(2)))


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.t = tokens
        self.i = 0

    def peek(self) -> Token | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> Token:
        tok = self.peek()
        if tok is None:
            raise FormulaError(SYNTAX, "unexpected end of formula")
        self.i += 1
        return tok

    def is_op(self, *ops: str) -> bool:
        tok = self.peek()
        return tok is not None and tok.kind == OP_T and tok.value in ops

    def parse(self):
        node = self.comparison()
        if self.peek() is not None:
            raise FormulaError(SYNTAX, f"unexpected {self.peek().value!r}")
        return node

    def _left_assoc(self, sub: Callable, ops: tuple[str, ...]):
        node = sub()
        while self.is_op(*ops):
            op = self.take().value
            node = Bin(op, node, sub())
        return node

    def comparison(self):
        return self._left_assoc(self.concat, ("=", "<>", "<=", ">=", "<", ">"))

    def concat(self):
        return self._left_assoc(self.additive, ("&",))

    def additive(self):
        return self._left_assoc(self.term, ("+", "-"))

    def term(self):
        return self._left_assoc(self.power, ("*", "/"))

    def power(self):
        return self._left_assoc(self.unary, ("^",))

    def unary(self):
        if self.is_op("-", "+"):
            op = self.take().value
            return Unary(op, self.unary())
        return self.postfix()

    def postfix(self):
        node = self.primary()
        while self.is_op("%"):
            self.take()
            node = Percent(node)
        return node

    def primary(self):
        tok = self.take()
        k = tok.kind
        if k == NUM_T:
            try:
                return Num(Decimal(tok.value))
            except InvalidOperation:  # e.g. 1e99999999999: exponent out of range
                raise FormulaError(NUM, f"number out of range: {tok.value}") from None
        if k == STR_T:
            return Str(tok.value)
        if k == BOOL_T:
            return Bool(tok.value == "TRUE")
        if k == COL_T:
            return ColRef(tok.value)
        if k == NAME_T:
            raise FormulaError(NAME, f"unknown name {tok.value!r}")
        if k == CELL_T:
            a = _cell(tok)
            if self.is_op(":"):
                self.take()
                nxt = self.take()
                if nxt.kind != CELL_T:
                    raise FormulaError(SYNTAX, "range needs a cell after ':'")
                b = _cell(nxt)
                return Range(min(a.col, b.col), min(a.row, b.row), max(a.col, b.col), max(a.row, b.row))
            return a
        if k == LP_T:
            node = self.comparison()
            if self.take().kind != RP_T:
                raise FormulaError(SYNTAX, "expected ')'")
            return node
        if k == FUNC_T:
            if self.take().kind != LP_T:
                raise FormulaError(SYNTAX, "expected '('")
            args = []
            if self.peek() is not None and self.peek().kind == RP_T:
                self.take()
                return Call(tok.value, ())
            while True:
                args.append(self.comparison())
                nxt = self.take()
                if nxt.kind == RP_T:
                    return Call(tok.value, tuple(args))
                if nxt.kind != COMMA_T:
                    raise FormulaError(SYNTAX, "expected ',' or ')'")
        raise FormulaError(SYNTAX, f"unexpected {tok.value!r}")


@lru_cache(maxsize=4096)
def parse(formula: str):
    """Parse canonical formula text (with or without leading '=') into an AST."""
    body = formula[1:] if formula.startswith("=") else formula
    try:
        return _Parser(tokenize(body, EN)).parse()
    except RecursionError:
        raise FormulaError(SYNTAX, "formula is nested too deeply") from None


def validate(formula: str) -> str | None:
    """Return None if the canonical formula parses, else an error message."""
    try:
        parse(formula)
    except FormulaError as e:
        return str(e)
    return None


# ---------------------------------------------------------------- sheet + evaluator


@dataclass
class SheetData:
    """Engine input: what a table looks like, independent of the document model."""

    columns: list[str]
    rows: list[list[str | None]]
    totals: dict[int, str] = field(default_factory=dict)  # column index -> formula


@dataclass
class SheetResult:
    cells: list[list[Value]]
    totals: dict[int, Value]


class FormulaEngine(Protocol):
    def evaluate(self, sheet: SheetData) -> SheetResult: ...


_PLAIN_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


def parse_raw(raw: str | None) -> Value | tuple[str, str]:
    """Interpret raw cell text: ('f', formula) | Decimal | str | None.

    Numbers are recognised everywhere so SUM works however the column is typed; what is
    *displayed* for a text column comes from the raw text (see TableBlock.cell_text).
    """
    if raw is None or raw == "":
        return None
    if raw.startswith("="):
        return ("f", raw)
    text = raw.strip()
    if _PLAIN_NUMBER.fullmatch(text):  # not Decimal()'s looser forms: 1_000, nan, infinity
        try:
            d = Decimal(text)
            if d.is_finite():
                return d
        except InvalidOperation:
            pass
    return raw


def _num(v: Value) -> Decimal:
    if isinstance(v, ErrorValue):
        raise FormulaError(v.code)
    if v is None:
        return Decimal(0)
    if isinstance(v, bool):
        return Decimal(int(v))
    if isinstance(v, Decimal):
        return v
    text = str(v).strip()
    if _PLAIN_NUMBER.fullmatch(text):
        try:
            return Decimal(text)
        except InvalidOperation:
            pass
    raise FormulaError(VALUE, f"not a number: {v!r}")


def _text(v: Value) -> str:
    if isinstance(v, ErrorValue):
        raise FormulaError(v.code)
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, Decimal):
        return format_number(v)
    return v


def _truthy(v: Value) -> bool:
    if isinstance(v, ErrorValue):
        raise FormulaError(v.code)
    if isinstance(v, str):
        if v.upper() in ("TRUE", "FALSE"):
            return v.upper() == "TRUE"
        raise FormulaError(VALUE)
    return bool(_num(v))


def _compare(op: str, a: Value, b: Value) -> bool:
    for x in (a, b):
        if isinstance(x, ErrorValue):
            raise FormulaError(x.code)
    if isinstance(a, str) and isinstance(b, str):
        x, y = a.casefold(), b.casefold()
    elif isinstance(a, str) or isinstance(b, str):
        # text vs number: text is "greater", as in Excel (except None counts as empty)
        x, y = (1, 0) if isinstance(a, str) and not isinstance(b, str) else (0, 1)
        if a is None or b is None:
            x, y = (a or ""), (b or "")
            x, y = str(x), str(y)
    else:
        x, y = _num(a), _num(b)
    return {"=": x == y, "<>": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]


class _Eval:
    def __init__(self, sheet: SheetData) -> None:
        self.s = sheet
        self.memo: dict[tuple[int, int], Value] = {}
        self.active: set[tuple[int, int]] = set()
        self.names = {c.strip().casefold(): i for i, c in enumerate(sheet.columns)}

    # --- cells
    def cell(self, col: int, row: int) -> Value:
        """col 0-based, row 1-based data row."""
        if not (0 <= col < len(self.s.columns)) or not (1 <= row <= len(self.s.rows)):
            raise FormulaError(REF)
        key = (col, row)
        if key in self.memo:
            return self.memo[key]
        if key in self.active:
            raise FormulaError(CYCLE)
        raw = self.s.rows[row - 1][col] if col < len(self.s.rows[row - 1]) else None
        parsed = parse_raw(raw)
        if isinstance(parsed, tuple):
            self.active.add(key)
            try:
                val = self.run(parsed[1], row)
            finally:
                self.active.discard(key)
        else:
            val = parsed
        self.memo[key] = val
        return val

    def run(self, formula: str, row: int | None) -> Value:
        try:
            return self.ev(parse(formula), row)
        except FormulaError as e:
            return ErrorValue(e.code)
        except ArithmeticError:  # decimal overflow / invalid operation
            return ErrorValue(NUM)
        except RecursionError:  # absurdly long or nested expression
            return ErrorValue(SYNTAX)

    # --- AST
    def col_index(self, name: str) -> int:
        try:
            return self.names[name.strip().casefold()]
        except KeyError:
            raise FormulaError(NAME, f"unknown column {name!r}") from None

    def range_values(self, node, row: int | None) -> list[Value]:
        if isinstance(node, Range):
            c1, r1, c2, r2 = node.c1, node.r1, node.c2, node.r2
        else:  # ColRef as a range = whole data column
            c1 = c2 = self.col_index(node.name)
            r1, r2 = 1, len(self.s.rows)
        r2 = min(r2, len(self.s.rows))  # rows that don't exist (yet) are empty, not an error
        out: list[Value] = []
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                out.append(self.cell(c, r))
        return out

    def ev(self, node, row: int | None) -> Value:
        if isinstance(node, Num):
            return node.v
        if isinstance(node, Str):
            return node.v
        if isinstance(node, Bool):
            return node.v
        if isinstance(node, Cell):
            v = self.cell(node.col, node.row)
            if isinstance(v, ErrorValue):
                raise FormulaError(v.code)
            return v
        if isinstance(node, ColRef):
            if row is None:
                raise FormulaError(VALUE, "column reference needs a row context")
            v = self.cell(self.col_index(node.name), row)
            if isinstance(v, ErrorValue):
                raise FormulaError(v.code)
            return v
        if isinstance(node, Range):
            raise FormulaError(VALUE, "range used as a single value")
        if isinstance(node, Unary):
            n = _num(self.ev(node.a, row))
            return -n if node.op == "-" else n
        if isinstance(node, Percent):
            return _num(self.ev(node.a, row)) / 100
        if isinstance(node, Bin):
            return self.binop(node, row)
        if isinstance(node, Call):
            return self.call(node, row)
        raise FormulaError(SYNTAX)

    def binop(self, node: Bin, row: int | None) -> Value:
        a, b = self.ev(node.a, row), self.ev(node.b, row)
        op = node.op
        try:
            if op == "+":
                return _num(a) + _num(b)
            if op == "-":
                return _num(a) - _num(b)
            if op == "*":
                return _num(a) * _num(b)
            if op == "/":
                d = _num(b)
                if d == 0:
                    raise FormulaError(DIV0)
                return _num(a) / d
            if op == "^":
                x, y = _num(a), _num(b)
                if abs(y) > MAX_POWER:  # keeps a typo like ^1e999999 from freezing the editor
                    raise FormulaError(NUM, "exponent too large")
                if y == y.to_integral_value():
                    if x == 0 and y < 0:
                        raise FormulaError(DIV0)
                    return x ** int(y)
                if x < 0:
                    raise FormulaError(NUM)
                return x ** y
        except (InvalidOperation, DivisionByZero, OverflowError):
            raise FormulaError(NUM) from None
        if op == "&":
            return _text(a) + _text(b)
        return _compare(op, a, b)

    # --- functions
    def flat(self, args, row: int | None) -> list[Value]:
        """Evaluate args to a flat list; ranges ignore text/blank, direct args are coerced."""
        out: list[Value] = []
        for a in args:
            if isinstance(a, (Range, ColRef)):
                for v in self.range_values(a, row):
                    if isinstance(v, ErrorValue):
                        raise FormulaError(v.code)
                    if isinstance(v, Decimal):
                        out.append(v)
            else:
                out.append(_num(self.ev(a, row)))
        return out  # type: ignore[return-value]

    def call(self, node: Call, row: int | None) -> Value:
        name, args = node.name, node.args
        fn = _FUNCS.get(name)
        if fn is None:
            raise FormulaError(NAME, f"unknown function {name}")
        return fn(self, args, row)


def _f_sum(e: _Eval, args, row):
    return sum(e.flat(args, row), Decimal(0))

def _f_avg(e: _Eval, args, row):
    v = e.flat(args, row)
    if not v:
        raise FormulaError(DIV0)
    return sum(v, Decimal(0)) / len(v)

def _f_min(e: _Eval, args, row):
    v = e.flat(args, row)
    return min(v) if v else Decimal(0)

def _f_max(e: _Eval, args, row):
    v = e.flat(args, row)
    return max(v) if v else Decimal(0)

def _f_count(e: _Eval, args, row):
    return Decimal(len(e.flat(args, row)))

def _f_counta(e: _Eval, args, row):
    n = 0
    for a in args:
        if isinstance(a, (Range, ColRef)):
            n += sum(1 for v in e.range_values(a, row) if v not in (None, ""))
        else:
            n += 1
    return Decimal(n)

def _f_if(e: _Eval, args, row):
    if not 2 <= len(args) <= 3:
        raise FormulaError(VALUE, "IF takes 2 or 3 arguments")
    if _truthy(e.ev(args[0], row)):
        return e.ev(args[1], row)
    return e.ev(args[2], row) if len(args) == 3 else False

def _f_iferror(e: _Eval, args, row):
    if len(args) != 2:
        raise FormulaError(VALUE, "IFERROR takes 2 arguments")
    try:
        return e.ev(args[0], row)
    except (FormulaError, ArithmeticError, RecursionError):
        return e.ev(args[1], row)

def _f_round(e: _Eval, args, row):
    if not 1 <= len(args) <= 2:
        raise FormulaError(VALUE, "ROUND takes 1 or 2 arguments")
    x = _num(e.ev(args[0], row))
    d = int(_num(e.ev(args[1], row))) if len(args) == 2 else 0
    from decimal import ROUND_HALF_UP
    return x.quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)

def _f_abs(e: _Eval, args, row):
    if len(args) != 1:
        raise FormulaError(VALUE, "ABS takes 1 argument")
    return abs(_num(e.ev(args[0], row)))

def _f_and(e: _Eval, args, row):
    return all(_truthy(e.ev(a, row)) for a in args)

def _f_or(e: _Eval, args, row):
    return any(_truthy(e.ev(a, row)) for a in args)

def _f_not(e: _Eval, args, row):
    if len(args) != 1:
        raise FormulaError(VALUE, "NOT takes 1 argument")
    return not _truthy(e.ev(args[0], row))


_FUNCS: dict[str, Callable] = {
    "SUM": _f_sum, "AVERAGE": _f_avg, "MIN": _f_min, "MAX": _f_max,
    "COUNT": _f_count, "COUNTA": _f_counta, "IF": _f_if, "IFERROR": _f_iferror,
    "ROUND": _f_round, "ABS": _f_abs, "AND": _f_and, "OR": _f_or, "NOT": _f_not,
}


def function_names() -> list[str]:
    return sorted(_FUNCS)


def register_function(name: str, fn: Callable) -> None:
    """Extension point: fn(evaluator, args, row) -> Value. Use evaluator.ev/flat/range_values."""
    _FUNCS[name.upper()] = fn


def _dependencies(node, row: int | None, names: dict[str, int], nrows: int, out: list[tuple[int, int]]) -> None:
    """Cells a formula AST reads, as (col, row). Unknown names are ignored (they evaluate to errors)."""
    if isinstance(node, Cell):
        out.append((node.col, node.row))
    elif isinstance(node, Range):
        out.extend((c, r) for c in range(node.c1, node.c2 + 1) for r in range(node.r1, min(node.r2, nrows) + 1))
    elif isinstance(node, ColRef):
        c = names.get(node.name.strip().casefold())
        if c is not None and row is not None:
            out.append((c, row))
    elif isinstance(node, (Unary, Percent)):
        _dependencies(node.a, row, names, nrows, out)
    elif isinstance(node, Bin):
        _dependencies(node.a, row, names, nrows, out)
        _dependencies(node.b, row, names, nrows, out)
    elif isinstance(node, Call):
        for a in node.args:
            if isinstance(a, ColRef):  # a column used as a function argument means the whole column
                c = names.get(a.name.strip().casefold())
                if c is not None:
                    out.extend((c, r) for r in range(1, nrows + 1))
            else:
                _dependencies(a, row, names, nrows, out)


def inputs(formula: str, row: int | None, columns: list[str], nrows: int) -> set[tuple[int, int]]:
    """(data row from 0, column) of the cells `formula`, written in data row `row` (from 0; None = the totals
    row), reads. Empty for text and for a formula that doesn't parse."""
    if not formula.startswith("="):
        return set()
    try:
        node = parse(formula)
    except FormulaError:
        try:  # still being typed: "=SUM(A1:A3" reads what it will once closed
            node = parse(formula + ")" * (formula.count("(") - formula.count(")")))
        except FormulaError:
            return set()
    out: list[tuple[int, int]] = []
    names = {n.strip().casefold(): i for i, n in enumerate(columns)}
    _dependencies(node, None if row is None else row + 1, names, nrows, out)
    return {(r - 1, c) for c, r in out if 1 <= r <= nrows and 0 <= c < len(columns)}


def _prime(ev: "_Eval") -> None:
    """Evaluate cells in dependency order with an explicit stack, so a long chain of formulas
    (row 1 depends on row 2 depends on row 3 ...) can't exhaust Python's recursion limit."""
    s = ev.s
    ncols, nrows = len(s.columns), len(s.rows)
    done: set[tuple[int, int]] = set()
    onstack: set[tuple[int, int]] = set()
    for r0 in range(1, nrows + 1):
        for c0 in range(ncols):
            if (c0, r0) in done:
                continue
            stack: list[tuple[tuple[int, int], Any]] = [((c0, r0), None)]
            while stack:
                key, it = stack[-1]
                if it is None:
                    c, r = key
                    raw = s.rows[r - 1][c] if c < len(s.rows[r - 1]) else None
                    parsed = parse_raw(raw)
                    if not isinstance(parsed, tuple):
                        done.add(key)
                        stack.pop()
                        continue
                    deps: list[tuple[int, int]] = []
                    try:
                        _dependencies(parse(parsed[1]), r, ev.names, nrows, deps)
                    except (FormulaError, RecursionError):
                        pass  # bad formula: the cell itself reports it
                    it = iter(deps)
                    stack[-1] = (key, it)
                    onstack.add(key)
                for d in it:
                    if d in done or d in onstack or not (0 <= d[0] < ncols and 1 <= d[1] <= nrows):
                        continue
                    stack.append((d, None))
                    break
                else:
                    stack.pop()
                    onstack.discard(key)
                    done.add(key)
                    ev.cell(*key)  # every dependency is already memoised: shallow


class SimpleEngine:
    """Default engine: lazy per-cell evaluation with memoisation and cycle detection."""

    def evaluate(self, sheet: SheetData) -> SheetResult:
        ev = _Eval(sheet)
        _prime(ev)
        cells = [
            [ev.cell(c, r + 1) for c in range(len(sheet.columns))]
            for r in range(len(sheet.rows))
        ]
        totals = {}
        for col, formula in sheet.totals.items():
            if not formula:
                continue
            totals[col] = ev.run(formula, None) if formula.startswith("=") else formula
        return SheetResult(cells, totals)
