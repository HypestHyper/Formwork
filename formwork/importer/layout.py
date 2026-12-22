"""From words and grids to document blocks: headings, paragraphs, fields, signatures and tables."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from ..core.blocks import Column, FieldBlock, HeaderBlock, SignatureBlock, SpacerBlock, TableBlock, TextBlock
from ..core.localization import EN, RO, Locale, parse_number
from ..core.model import Block
from ..ocr.backend import OcrWord
from .lines import Seg
from .tables import Grid
from ..i18n import _, ngettext

BLANK_RUN = re.compile(r"(?:_{3,}|\.{4,}|…{2,}|-{5,})")
SIGN_WORDS = re.compile(r"\b(semn|sign|ștamp|stamp|stampil|parafa|initial)", re.I)
TOTAL_WORD = re.compile(r"^\s*(total|subtotal|sum[aă]|sum)\b", re.I)
NUMERIC_SHARE = 0.7


@dataclass
class TextLine:
    text: str
    x1: int
    y1: int
    x2: int
    y2: int
    height: int
    block: int
    par: int


@dataclass
class Layout:
    blocks: list[Block]
    notes: list[str]
    title: str


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def words_to_lines(words: list[OcrWord]) -> list[TextLine]:
    """Group words into lines by Tesseract's own line ids, then merge words that share a baseline band."""
    groups: dict[tuple[int, int, int], list[OcrWord]] = {}
    for w in words:
        groups.setdefault((w.block, w.par, w.line), []).append(w)
    lines = []
    for (blk, par, _), ws in groups.items():
        ws.sort(key=lambda w: w.x)
        lines.append(TextLine(" ".join(w.text for w in ws), min(w.x for w in ws), min(w.y for w in ws),
                              max(w.x + w.w for w in ws), max(w.y + w.h for w in ws),
                              round(median(w.h for w in ws)), blk, par))
    lines.sort(key=lambda ln: (ln.y1, ln.x1))
    return lines


def assign_words(grid: Grid, words: list[OcrWord]) -> dict[int, list[OcrWord]]:
    """Cell index -> words whose centre lies inside the cell."""
    out: dict[int, list[OcrWord]] = {}
    for i, cell in enumerate(grid.cells):
        x1, y1, x2, y2 = cell.box
        out[i] = [w for w in words if x1 <= w.cx <= x2 and y1 <= w.cy <= y2]
    return out


def cell_text(ws: list[OcrWord]) -> str:
    """Words of one cell, read top to bottom, left to right."""
    if not ws:
        return ""
    ws = sorted(ws, key=lambda w: (w.cy, w.x))
    rows: list[list[OcrWord]] = []
    for w in ws:
        if rows and abs(w.cy - median(x.cy for x in rows[-1])) <= max(6, 0.6 * w.h):
            rows[-1].append(w)
        else:
            rows.append([w])
    return _clean(" ".join(" ".join(x.text for x in sorted(r, key=lambda w: w.x)) for r in rows))


_PLAIN_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)")
_TOTALLED_HEADER = re.compile(r"cantit|suma|total|valoare|consum|qty|amount|pre[tț]", re.I)  # columns a Total row adds up
_NUMERIC_HEADER = re.compile(r"index|cantit|suma|total|pre[tț]|valoare|nr\b|num[aă]r|qty|amount|price|sold|consum", re.I)


def _numeric(text: str, loc: Locale) -> str | None:
    t = text.strip().replace("lei", "").replace("RON", "").replace("€", "").replace("$", "").strip()
    # not an id, a date or a serial number: no leading zeros ("02.171815", "007") and no "03.12.2026"
    if not t or not _PLAIN_NUMBER.fullmatch(t) or re.match(r"[+-]?0\d", t):
        return None
    n = parse_number(t, loc)
    return format(n, "f") if n is not None else None


def _decimal_style(texts: list[str]) -> Locale:
    comma = sum(bool(re.search(r"\d,\d{1,2}\b", t)) for t in texts)
    dot = sum(bool(re.search(r"\d\.\d{1,2}\b", t)) for t in texts)
    return RO if comma > dot else EN


def build_table(grid: Grid, words: list[OcrWord], notes: list[str]) -> TableBlock:
    per_cell = assign_words(grid, words)
    texts = {i: cell_text(per_cell[i]) for i in per_cell}
    nr, nc = grid.nrows, grid.ncols
    # header row: cells starting in grid row 0 (a cell reaching below row 0 can't join the header)
    header_cells = [(i, c) for i, c in enumerate(grid.cells) if c.r1 == 0]
    names = [""] * nc
    for i, c in header_cells:
        names[c.c1] = texts[i]
    columns: list[Column] = []
    seen: set[str] = set()
    for j, n in enumerate(names):
        n = re.sub(r"[\[\]]", "", n).strip() or _("Column {value}").format(value=j + 1)
        base, k = n, 2
        while n.casefold() in seen:
            n, k = f"{base} {k}", k + 1
        seen.add(n.casefold())
        columns.append(Column(n))
    table = TableBlock(columns=columns)
    body_rows = max(0, nr - 1)
    raw: list[list[str]] = [[""] * nc for _i in range(body_rows)]
    for i, c in enumerate(grid.cells):
        if c.r1 >= 1:
            raw[c.r1 - 1][c.c1] = texts[i]
    spans = []
    for c in grid.cells:
        if c.cols > 1 and c.r1 == 0 and c.r2 == 0:
            spans.append({"r": -1, "c": c.c1, "rows": 1, "cols": c.cols})
        elif c.r1 >= 1 and (c.rows > 1 or c.cols > 1):
            spans.append({"r": c.r1 - 1, "c": c.c1, "rows": c.rows, "cols": c.cols})
    # numeric columns
    loc = _decimal_style([t for row in raw for t in row])
    for j, col in enumerate(columns):
        cells = [row[j] for row in raw if row[j]]
        nums = [_numeric(t, loc) for t in cells]
        keyword = bool(_NUMERIC_HEADER.search(col.name))
        enough = len(cells) >= 2 or (len(cells) == 1 and keyword)
        share = sum(n is not None for n in nums) / len(cells) if cells else 0
        # a "Cantitate" column holding "2" and a unit like "mc" is still a number column
        if cells and enough and share >= (0.5 if keyword else NUMERIC_SHARE):
            col.kind = "number"
            for row in raw:
                n = _numeric(row[j], loc) if row[j] else None
                row[j] = n if n is not None else row[j]
    # a column of dates written the way the page's language writes them gets a date picker
    for j, col in enumerate(columns):
        cells = [row[j] for row in raw if row[j]]
        if col.kind == "text" and cells and all(re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", t) for t in cells):
            try:
                iso = [datetime.strptime(t, "%d.%m.%Y").date().isoformat() for t in cells]
            except ValueError:
                continue
            col.kind = "date"
            fill = iter(iso)
            for row in raw:
                if row[j]:
                    row[j] = next(fill)
    # a closing "Total" row becomes the table's computed totals row
    total_row = None
    for k in range(len(raw) - 1, -1, -1):
        if any(raw[k]):
            if TOTAL_WORD.match(next((t for t in raw[k] if t), "")):
                total_row = k
            break
    if total_row is not None and not any(s["r"] <= total_row < s["r"] + s["rows"] and s["rows"] > 1 for s in spans if s["r"] >= 0):
        row = raw.pop(total_row)
        for j, col in enumerate(columns):
            if col.kind == "number" and (row[j] or _TOTALLED_HEADER.search(col.name)):
                table.totals[str(j)] = f"=SUM([{col.name}])"
        spans = [s for s in spans if s["r"] != total_row and s["r"] < len(raw)]
        notes.append(_("A “Total” row was turned into computed totals; the app recalculates them."))
    for row in raw:
        table.rows.append([t or None for t in row])
    if not table.rows:
        table.add_row()
    table.blank_rows = max(3, len(table.rows))
    table.spans = [s for s in spans if s["r"] == -1 or s["r"] < len(table.rows)]
    return table


def guess_kind(label: str) -> str:
    low = label.lower()
    if re.search(r"\b(perioad|period|interval)", low):
        return "period"
    if re.search(r"\b(data|date|zi|ziua)\b", low):
        return "date"
    return "text"


def fields_from_line(text: str) -> list[FieldBlock]:
    """"Name: ______  Date: ______" -> two fields. Only when the line is made of labels and blanks."""
    parts = BLANK_RUN.split(text)
    if len(parts) < 2:
        return []
    labels = [_clean(p).strip(" :-–—,;") for p in parts[:-1]]
    tail = _clean(parts[-1])
    if tail and len(tail) > 3 and not BLANK_RUN.search(tail):
        return []  # text after the last blank means this is a sentence with a blank in it, not a field row
    return [FieldBlock(label=lb or _("Field"), kind=guess_kind(lb)) for lb in labels]


@dataclass
class Row:
    words: list[OcrWord]

    @property
    def x1(self) -> int: return min(w.x for w in self.words)
    @property
    def x2(self) -> int: return max(w.x + w.w for w in self.words)
    @property
    def y1(self) -> int: return min(w.y for w in self.words)
    @property
    def y2(self) -> int: return max(w.y + w.h for w in self.words)
    @property
    def height(self) -> int: return round(median(w.h for w in self.words))


def words_to_rows(words: list[OcrWord]) -> list[Row]:
    """Words that sit on the same baseline band, left to right. Geometry only: Tesseract's own line ids
    glue a left and a right block of a form header into one line."""
    rows: list[list[OcrWord]] = []
    for w in sorted(words, key=lambda w: (w.cy, w.x)):
        for r in reversed(rows[-6:]):
            ref = median(x.cy for x in r)
            if abs(w.cy - ref) <= max(5.0, 0.45 * max(w.h, median(x.h for x in r))):
                r.append(w)
                break
        else:
            rows.append([w])
    return [Row(sorted(r, key=lambda w: w.x)) for r in rows]


def split_segments(row: Row, gap: float) -> list[Row]:
    """Cut a row where there is a wide empty stretch (two columns of a header, label and far-away value)."""
    out: list[list[OcrWord]] = [[row.words[0]]]
    for prev, w in zip(row.words, row.words[1:]):
        if w.x - (prev.x + prev.w) > gap:
            out.append([w])
        else:
            out[-1].append(w)
    return [Row(ws) for ws in out]


def rule_fields(row: Row, rules: list[Seg], body_h: float) -> tuple[list[Block], set[int], list[OcrWord]]:
    """Fields on a row that has rules under or after its words: "label ___value___" and "label ____".

    Returns (blocks, indexes of rules used, words used up)."""
    used_rules: set[int] = set()
    used_words: list[OcrWord] = []
    blocks: list[Block] = []
    mine = sorted((i for i, r in enumerate(rules) if row.y1 - 0.2 * body_h <= r.pos <= row.y2 + 0.9 * body_h
                   and r.b >= row.x1 - 10 and r.a <= row.x2 + 8 * body_h), key=lambda i: rules[i].a)
    if not mine:
        return blocks, used_rules, used_words
    left = row.x1 - 1
    for i in mine:
        r = rules[i]
        value_words = [w for w in row.words if r.a - 8 <= w.cx <= r.b + 8 and w not in used_words]
        label_words = [w for w in row.words if left <= w.x and w.cx < r.a - 8 and w not in used_words]
        label = _clean(" ".join(w.text for w in label_words)).strip(" :-–")
        if not label:
            continue  # an underline with nothing in front of it is just a line
        used_rules.add(i)
        used_words += label_words + value_words
        if SIGN_WORDS.search(label):
            blocks.append(SignatureBlock(labels=[label]))
        else:
            value = _clean(" ".join(w.text for w in value_words)) or None
            blocks.append(FieldBlock(label=label, kind=guess_kind(label), value=value))
        left = r.b + 1 - 8
        left = max(left, max((w.x + w.w for w in value_words), default=left))
    return blocks, used_rules, used_words


def build_layout(words: list[OcrWord], grids: list[Grid], h_segs: list[Seg], page_w: int, page_h: int,
                 page_mm: tuple[float, float], title_hint: str = "") -> Layout:
    notes: list[str] = []
    in_table: set[int] = set()
    for g in grids:
        x1, y1, x2, y2 = g.box
        for k, w in enumerate(words):
            if x1 - 4 <= w.cx <= x2 + 4 and y1 - 4 <= w.cy <= y2 + 4:
                in_table.add(k)
    free = [w for k, w in enumerate(words) if k not in in_table]
    rows = words_to_rows(free)
    heights = [r.height for r in rows if r.height > 4]
    body_h = median(heights) if heights else 14
    mm_per_px = page_mm[1] / page_h

    def is_text_artifact(s: Seg) -> bool:
        """Crossbars of letters ("tt") line up into a short fake rule that sits *inside* words; a real underline
        sits at the foot of its text or in empty space."""
        covered = 0
        for w in words:
            if w.y + 0.18 * w.h <= s.pos <= w.y + 0.82 * w.h:
                covered += max(0, min(s.b, w.x + w.w) - max(s.a, w.x))
        return covered >= 0.35 * s.length

    free_rules = [s for s in h_segs
                  if s.length >= max(45, 2.2 * body_h) and not is_text_artifact(s)
                  and not any(g.xs[0] - 10 <= s.a and s.b <= g.xs[-1] + 10 and g.ys[0] - 10 <= s.pos <= g.ys[-1] + 10 for g in grids)]
    consumed_rules: set[int] = set()
    drop: set[int] = set()  # ids of words that are really handwriting or labels already used

    # Signatures drawn over a rule: whatever OCR "read" in the scribble is noise, not text.
    sig_zones: list[tuple[int, int, int, int]] = []

    items: list[dict] = []   # {y, x1, x2, kind, payload}

    def add(kind: str, y: float, x1: float, x2: float, payload) -> None:
        items.append({"y": y, "x1": x1, "x2": x2, "kind": kind, "payload": payload})

    for g in grids:
        add("table", g.ys[0], g.xs[0], g.xs[-1], g)

    # "label ___value___" fields, inline signature rules
    segments: list[Row] = []
    pieces = [piece for row in rows for piece in split_segments(row, 5 * body_h)]  # left and right blocks of a header are separate
    for row in pieces:
        blocks, used, used_w = rule_fields(row, free_rules, body_h)
        if blocks:
            consumed_rules |= used
            for r in used:
                rule = free_rules[r]
                if any(isinstance(b, SignatureBlock) for b in blocks):
                    sig_zones.append((int(rule.a), int(rule.pos - 6 * body_h), int(rule.b), int(rule.pos + 7 * body_h)))
            fields_n = [b for b in blocks if isinstance(b, FieldBlock)]
            sigs = [b for b in blocks if isinstance(b, SignatureBlock)]
            if fields_n:
                add("fields", row.y1, row.x1, row.x2, fields_n)
            if sigs:
                add("signature", row.y1 + 1, row.x1, row.x2, sigs[0].labels if len(sigs) == 1 else [l for b in sigs for l in b.labels])
            rest = [w for w in row.words if w not in used_w]
            if rest:
                segments += split_segments(Row(rest), 5 * body_h)
            continue
        segments.append(row)

    segs = []
    for sg in segments:
        words_ok = [w for w in sg.words if not any(z[0] - 5 <= w.cx <= z[2] + 5 and z[1] <= w.cy <= z[3] for z in sig_zones)]
        if words_ok:
            segs.append(Row(words_ok) if len(words_ok) != len(sg.words) else sg)

    # signature rows: a rule just above a line that mentions signing (label under the rule)
    sig_rows: list[list[Row]] = []
    sig_used: set[int] = set()
    for idx, sg in enumerate(segs):
        text = " ".join(w.text for w in sg.words)
        if not SIGN_WORDS.search(text):
            continue
        rule = next((k for k, r in enumerate(free_rules) if k not in consumed_rules
                     and sg.y1 - 2.2 * body_h <= r.pos <= sg.y1 + 4 and r.a - 20 <= sg.x2 and sg.x1 <= r.b + 20), None)
        if rule is None:
            continue
        consumed_rules.add(rule)
        sig_used.add(idx)
        if sig_rows and abs(sig_rows[-1][0].y1 - sg.y1) <= body_h:
            sig_rows[-1].append(sg)
        else:
            sig_rows.append([sg])
    for row in sig_rows:
        row.sort(key=lambda sg: sg.x1)
        add("signature", row[0].y1, row[0].x1, row[-1].x2, [" ".join(w.text for w in sg.words) for sg in row])

    # the rest: text, headings, "label ____" blanks, labels followed by a rule
    pending: list[Row] = []

    def flush() -> None:
        if pending:
            add("para", pending[0].y1, min(p.x1 for p in pending), max(p.x2 for p in pending), list(pending))
            pending.clear()

    for idx, sg in enumerate(segs):
        if idx in sig_used:
            flush()
            continue
        text = " ".join(w.text for w in sg.words)
        fields = fields_from_line(text)
        if fields:
            flush()
            add("fields", sg.y1, sg.x1, sg.x2, fields)
            continue
        width = sg.x2 - sg.x1
        tall = sg.height >= 1.35 * body_h
        shouty = len(text) <= 60 and text.isupper() and text.count(" ") < 7 and abs((sg.x1 + sg.x2) / 2 - page_w / 2) < 0.12 * page_w
        if tall or shouty:
            flush()
            add("heading", sg.y1, sg.x1, sg.x2, sg)
            continue
        if pending:
            prev = pending[-1]
            same_column = abs(sg.x1 - prev.x1) <= 3 * body_h or (sg.x1 > prev.x1 and sg.x1 - prev.x1 < 2.5 * body_h)
            if sg.y1 - prev.y2 > 0.9 * body_h or not same_column or width < 0.12 * page_w and prev.x2 - prev.x1 > 0.4 * page_w:
                flush()
        pending.append(sg)
    flush()

    # reading order: full-width things top to bottom; a left and a right column side by side are read column by column
    items.sort(key=lambda it: (it["y"], it["x1"]))
    ordered: list[dict] = []
    i = 0
    half = page_w / 2
    while i < len(items):
        j = i
        while j < len(items) and items[j]["kind"] != "table" and (items[j]["x2"] < 0.58 * page_w or items[j]["x1"] > 0.42 * page_w) \
                and (j == i or items[j]["y"] - items[j - 1]["y"] < 4 * body_h):
            j += 1
        zone = items[i:j]
        if len(zone) > 1 and any(it["x2"] < half + 0.08 * page_w for it in zone) and any(it["x1"] > half - 0.08 * page_w for it in zone):
            ordered += [it for it in zone if (it["x1"] + it["x2"]) / 2 < half] + [it for it in zone if (it["x1"] + it["x2"]) / 2 >= half]
            i = j
        else:
            ordered.append(items[i])
            i += 1

    blocks: list[Block] = []
    title = ""
    last_bottom = None
    tables = fields_n = 0
    for it in ordered:
        y, kind, payload = it["y"], it["kind"], it["payload"]
        if last_bottom is not None and y - last_bottom > 3.0 * body_h and y > last_bottom:
            blocks.append(SpacerBlock(height_mm=round(min(40.0, (y - last_bottom - body_h) * mm_per_px), 1)))
        if kind == "table":
            g: Grid = payload
            blocks.append(build_table(g, words, notes))
            tables += 1
            last_bottom = g.ys[-1]
        elif kind == "fields":
            blocks.extend(payload)
            fields_n += len(payload)
            last_bottom = y + body_h
        elif kind == "signature":
            blocks.append(SignatureBlock(labels=list(payload)))
            last_bottom = y + body_h
        elif kind == "heading":
            sg: Row = payload
            ratio = sg.height / body_h
            level = 1 if ratio >= 1.7 else 2 if ratio >= 1.35 else 3
            cx = (sg.x1 + sg.x2) / 2
            align = "center" if abs(cx - page_w / 2) < 0.1 * page_w else "right" if cx > 0.75 * page_w else "left"
            text = _clean(" ".join(w.text for w in sg.words))
            blocks.append(HeaderBlock(text=text, level=level, align=align))
            title = title or text
            last_bottom = sg.y2
        else:
            para: list[Row] = payload
            widest = max(p.x2 - p.x1 for p in para)
            text = "".join(_clean(" ".join(w.text for w in p.words)) + ("\n" if (p.x2 - p.x1) < 0.75 * widest and k < len(para) - 1 else " ")
                           for k, p in enumerate(para)).strip()
            blocks.append(TextBlock(text=text))
            last_bottom = para[-1].y2
    texts = sum(isinstance(b, (TextBlock, HeaderBlock)) for b in blocks)
    notes.insert(0, " ".join((ngettext("Found {n} table,", "Found {n} tables,", tables).format(n=tables),
                              ngettext("{n} field", "{n} fields", fields_n).format(n=fields_n),
                              ngettext("and {n} text block.", "and {n} text blocks.", texts).format(n=texts))))
    low = sorted({w.text for w in words if w.conf < 55 and len(w.text) > 2})[:12]
    if low:
        notes.append(_("Unsure about: ") + ", ".join(low))
    return Layout(blocks, notes, title or title_hint)
