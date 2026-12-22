"""Picture -> ExactBlock: everything goes where it is on the picture.

Positions come from the OCR word boxes and the detected rules; font sizes are fitted so each line is as wide
as on the picture; ink that is neither text nor rule (a signature, a stamp, a logo) is cut out as an image.
"""

from __future__ import annotations

import base64
import io
import re
import unicodedata
from statistics import median, median_low

from ..core.exact import DATE, ExactBlock, guess_format
from ..ocr.backend import OcrWord
from . import lines
from .image import Bitmap, _pil
from .layout import assign_words, build_table, split_segments, words_to_rows
from .tables import Grid
from ..i18n import _

PT_PER_MM = 72 / 25.4
BASELINE = 0.86        # where the baseline sits in a line of line-height 1, as a share of the font size
CELL = 4               # px: resolution of the search for pictures
_DESCENDERS = set("gjpqyQ,;()[]_{}|șțşţ/")


# Letter widths of Noto Sans, the print font's usual face, in hundredths of an em.
_WIDTHS = dict(zip("abcdefghijklmnopqrstuvwxyz", (56, 62, 48, 62, 56, 34, 62, 62, 26, 26, 53, 26, 94, 62, 60, 62, 62, 41,
                                                    48, 36, 62, 51, 79, 53, 51, 47)))
_WIDTHS.update(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (64, 65, 63, 73, 56, 52, 73, 74, 34, 27, 62, 52, 91, 76, 78, 60, 78, 62,
                                                  55, 56, 73, 60, 93, 59, 57, 57)))
_WIDTHS.update({" ": 26, ".": 27, ",": 27, ":": 27, ";": 27, "!": 27, "'": 22, '"': 41, "-": 32, "/": 37, "(": 30,
                ")": 30, "[": 33, "]": 33, "_": 44, "%": 83, "@": 90})


def advance(text: str) -> float:
    """Width of `text` in the print font, in em. Accented letters count as their plain letter."""
    total = 0
    for ch in unicodedata.normalize("NFD", text):
        if not unicodedata.combining(ch):
            total += _WIDTHS.get(ch, 57)  # digits and everything else
    return total / 100 or 0.5


def _baseline(words: list[OcrWord]) -> float:
    flat = [w.y + w.h for w in words if not _DESCENDERS & set(w.text)]
    # the lower middle one: a box stretched by a cedilla or a bit of underline must not pull the line down
    return median_low(flat) if flat else median(w.y + w.h * 0.8 for w in words)


def _font_px(words: list[OcrWord]) -> float:
    """Font size in picture pixels: from the width of the words, kept near what their height allows."""
    by_width = median(w.w / advance(w.text) for w in words if w.text)
    height = median(w.h for w in words)
    return min(max(by_width, 0.8 * height), 1.45 * height)


def _stroke(w: OcrWord, bitmap: Bitmap) -> float:
    """Average thickness of the ink in a word, relative to its height (bold text is thicker)."""
    runs: list[int] = []
    x1, x2 = max(0, w.x), min(bitmap.width, w.x + w.w)
    for y in range(max(0, w.y), min(bitmap.height, w.y + w.h)):
        row = bitmap.ink[y * bitmap.width + x1: y * bitmap.width + x2]
        runs += [len(m) for m in re.findall(rb"\x00+", row)]
    return (median(runs) / w.h) if runs and w.h else 0.0


def _snap(sizes: list[float]) -> dict[float, float]:
    """Nearly equal sizes become one size, so lines of the same paragraph look the same."""
    out: dict[float, float] = {}
    group: list[float] = []
    for s in sorted(sizes) + [float("inf")]:
        if group and s > group[0] * 1.1:
            size = median(group)
            out.update({g: size for g in group})
            group = []
        group.append(s)
    return out


def _inside(w: OcrWord, box: tuple[int, int, int, int], pad: int = 3) -> bool:
    return box[0] - pad <= w.cx <= box[2] + pad and box[1] - pad <= w.cy <= box[3] + pad


def find_pictures(bitmap: Bitmap, words: list[OcrWord], rules: list, body_h: float,
                  exclude: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Boxes of large ink shapes (signature, stamp, logo): taller than text, and not rules or tables.

    Words are not removed first: OCR "reads" scribbles as words, which would punch holes in a signature.
    """
    W, H = bitmap.width, bitmap.height
    ink = bytearray(bitmap.ink)

    def wipe(x1: float, y1: float, x2: float, y2: float) -> None:
        x1, x2 = max(0, int(x1)), min(W, int(x2) + 1)
        for y in range(max(0, int(y1)), min(H, int(y2) + 1)):
            if x2 > x1:
                ink[y * W + x1: y * W + x2] = b"\xff" * (x2 - x1)

    for x1, y1, x2, y2 in rules:
        wipe(x1 - 1, y1 - 1, x2 + 1, y2 + 1)
    for box in exclude:
        wipe(box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4)

    used: set[tuple[int, int]] = set()
    for y in range(H):
        row = bytes(ink[y * W:(y + 1) * W])
        for m in re.finditer(rb"\x00+", row):
            for cx in range(m.start() // CELL, (m.end() - 1) // CELL + 1):
                used.add((cx, y // CELL))
    parts = []
    while used:
        stack = [used.pop()]
        cells = []
        while stack:
            cx, cy = stack.pop()
            cells.append((cx, cy))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    n = (cx + dx, cy + dy)
                    if n in used:
                        used.remove(n)
                        stack.append(n)
        box = [min(c[0] for c in cells) * CELL, min(c[1] for c in cells) * CELL,
               min(W, (max(c[0] for c in cells) + 1) * CELL), min(H, (max(c[1] for c in cells) + 1) * CELL)]
        parts.append(box)

    big = [b for b in parts if b[3] - b[1] >= 2.2 * body_h and b[2] - b[0] >= 1.2 * body_h]
    # strokes cut apart by a rule, or the loose end of a letter, belong to the same shape
    changed = True
    while changed:
        changed = False
        for b in big:
            for o in parts:
                near = o is not b and o[0] < b[2] + 3 and b[0] < o[2] + 3 and o[1] < b[3] + 0.5 * body_h and b[1] < o[3] + 0.5 * body_h
                grows = near and (o[0] < b[0] or o[1] < b[1] or o[2] > b[2] or o[3] > b[3])
                # only small bits or other tall shapes join, never a line of text
                if grows and (o[2] - o[0] <= 2.5 * body_h or o in big):
                    b[:] = [min(b[0], o[0]), min(b[1], o[1]), max(b[2], o[2]), max(b[3], o[3])]
                    changed = True

    boxes: list[tuple[int, int, int, int]] = []
    for b in big:
        x1, y1, x2, y2 = b
        # how much of the shape is covered by confidently read words (a big heading is words, one letter at a time)
        sure = sum(max(0, min(x2, w.x + w.w) - max(x1, w.x)) * max(0, min(y2, w.y + w.h) - max(y1, w.y))
                   for w in words if w.conf >= 80 and len(w.text) > 2)
        at_edge = x1 <= CELL or y1 <= CELL or x2 >= W - CELL or y2 >= H - CELL
        if sure < 0.4 * (x2 - x1) * (y2 - y1) and not at_edge and x2 - x1 < 0.9 * W and tuple(b) not in boxes:
            boxes.append((x1, y1, x2, y2))
    return boxes


def merge_rules(rules: list[lines.Seg], gap: float) -> list[lines.Seg]:
    """Pieces of one underline (broken by a faint patch or by writing across it) become one."""
    out: list[lines.Seg] = []
    for s in sorted(rules, key=lambda s: (s.pos, s.a)):
        for o in out:
            if abs(o.pos - s.pos) <= 4 and s.a - o.b <= gap and o.a - s.b <= gap:
                o.a, o.b, o.thick = min(o.a, s.a), max(o.b, s.b), max(o.thick, s.thick)
                break
        else:
            out.append(lines.Seg(s.pos, s.a, s.b, s.thick))
    return out


def _cut_out(bitmap: Bitmap, box: tuple[int, int, int, int]) -> str:
    """The ink of a box as a base64 PNG on a transparent background."""
    Image, ImageOps = _pil()
    grey = Image.open(io.BytesIO(bitmap.png)).crop(box)
    alpha = ImageOps.invert(grey).point(lambda p: 0 if p < 60 else min(255, int(p * 1.25)))
    out = Image.merge("LA", (Image.new("L", grey.size, 0), alpha))
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def build_exact(bitmap: Bitmap, words: list[OcrWord], grids: list[Grid], page_mm: tuple[float, float],
                notes: list[str]) -> ExactBlock:
    W, H = bitmap.width, bitmap.height
    scale = min(page_mm[0] / W, page_mm[1] / H)  # mm per pixel; the picture keeps its proportions

    def mm(px: float) -> float:
        return round(px * scale, 2)

    heights = [w.h for w in words if w.conf >= 60 and w.h > 6]
    body_h = median(heights) if heights else 20.0
    words = [w for w in words if w.conf >= 25 or any(ch.isalnum() for ch in w.text)]


    def in_grid(a: float, b: float, c: float, d: float) -> bool:
        return any(g.xs[0] - 10 <= a and b <= g.xs[-1] + 10 and g.ys[0] - 10 <= c and d <= g.ys[-1] + 10 for g in grids)

    def through_words(s) -> bool:
        covered = sum(max(0, min(s.b, w.x + w.w) - max(s.a, w.x)) for w in words
                      if w.y + 0.15 * w.h <= s.pos <= w.y + 0.8 * w.h and w.conf >= 50)
        return covered >= 0.35 * s.length

    def under_letters(s) -> bool:
        """A short run with ink right on top of it is the bottom of some letters, not an underline."""
        if s.length >= 6 * body_h:
            return False
        top = int(s.pos - s.thick / 2)
        share = [bitmap.ink[y * W + s.a: y * W + s.b].count(0) / s.length for y in (top - 2, top - 4) if 0 <= y < H]
        return max(share, default=0) > 0.08

    # (shorter minimums pick up the bottoms of letters as underlines)
    h_rules = [s for s in merge_rules(lines.horizontal(bitmap), 1.5 * body_h)
               if s.length >= max(45, 2.4 * body_h) and not through_words(s) and not under_letters(s)
               and not in_grid(s.a, s.b, s.pos, s.pos)]
    v_rules = [s for s in lines.vertical(bitmap, min_len=int(3 * body_h))
               if not in_grid(s.pos, s.pos, s.a, s.b)]
    rects = list(lines.line_rects(h_rules, v_rules))

    pictures = find_pictures(bitmap, words, rects, body_h, [g.box for g in grids])
    # a stroke of a signature is not a ruled line
    v_rules = [s for s in v_rules if not any(p[0] <= s.pos <= p[2] + 4 and s.a < p[3] and p[1] < s.b for p in pictures)]
    # what OCR "read" inside a signature or logo is noise
    words = [w for w in words if not (w.conf < 88 and any(_inside(w, p) for p in pictures))]
    in_table = {id(w) for w in words for g in grids if _inside(w, g.box, 4)}
    free = [w for w in words if id(w) not in in_table]

    items: list[dict] = []
    taken: set[int] = set()

    # fill-in spots: a rule with something written on it, or a label in front of it
    for s in sorted(h_rules, key=lambda s: (s.pos, s.a)):
        on = [w for w in free if id(w) not in taken and s.a - 8 <= w.cx <= s.b + 8
              and s.pos - 1.5 * body_h <= w.y + w.h <= s.pos + 0.45 * body_h]
        label = any(s.a - 3.5 * body_h <= w.x + w.w <= s.a + 8 and abs(w.y + w.h - s.pos) <= body_h
                    for w in free if w not in on)
        covered = sum(w.w for w in on) / max(1, s.length)
        if not (label or (on and covered < 0.8)):
            continue
        on.sort(key=lambda w: w.x)
        called = " ".join(w.text for w in sorted(free, key=lambda w: w.x)
                          if w not in on and w.x + w.w <= s.a + 8 and s.a - (w.x + w.w) <= 8 * body_h
                          and abs(w.y + w.h - s.pos) <= body_h)
        size = _font_px(on) if on else 1.15 * body_h
        if on and sum(len(w.text) for w in on) <= 2:
            size = min(size, 1.1 * body_h)  # one or two characters say little about their size
        base = min(_baseline(on), s.pos - 0.18 * size) if on else s.pos - 0.2 * size
        left = max(s.a, min((w.x for w in on), default=s.a))
        items.append({"kind": "field", "x": mm(left), "y": mm(base - BASELINE * size), "w": mm(s.b - left),
                      "size": size, "value": " ".join(w.text for w in on),
                      "format": guess_format(" ".join(w.text for w in on), called)})
        taken |= {id(w) for w in on}

    # a date standing on its own was filled in, line or no line
    for w in free:
        if id(w) not in taken and DATE.fullmatch(w.text):
            size = _font_px([w])
            items.append({"kind": "field", "x": mm(w.x), "y": mm(w.y + w.h - BASELINE * size), "w": mm(w.w * 1.15),
                          "size": size, "value": w.text, "format": "date"})
            taken.add(id(w))

    # printed text, one box per run of words on a line
    strokes = {id(w): _stroke(w, bitmap) for w in free if id(w) not in taken}
    typical = median(v for v in strokes.values() if v) if any(strokes.values()) else 0
    for row in words_to_rows([w for w in free if id(w) not in taken]):
        for piece in split_segments(row, 1.2 * max(body_h, row.height)):
            ws = piece.words
            if not any(ch.isalnum() for w in ws for ch in w.text):
                continue
            text = " ".join(w.text for w in ws)
            text = text.strip("„“”‘’`|") or text  # specks next to a line read as stray quotes
            widest = (piece.x2 - piece.x1) / advance(text)  # never wider than on the picture
            base = _baseline(ws)
            size = min(_font_px(ws), widest)
            for s in h_rules:  # a line that starts where these words end (or runs under them) stays clear of them
                beside = s.a <= piece.x2 + 2 * body_h and s.b >= piece.x1 - 2 * body_h
                if beside and base - 0.5 * body_h <= s.pos <= base + 0.6 * body_h:
                    base = min(base, s.pos - 0.2 * size)
                    if piece.x1 < s.a <= piece.x2 + 0.5 * size:
                        widest = min(widest, (s.a - piece.x1 - 0.15 * size) / advance(text))
                        size = min(size, widest)
            thick = median(strokes.get(id(w), 0) for w in ws)
            items.append({"kind": "text", "x": mm(piece.x1), "y": mm(base - BASELINE * size),
                          "w": mm(piece.x2 - piece.x1), "size": size, "text": text, "widest": widest,
                          "bold": bool(typical and thick > 1.35 * typical)})

    snapped = _snap([i["size"] for i in items])
    for it in items:
        base = it["y"] + mm(BASELINE * it["size"])
        px = min(snapped[it["size"]], it.pop("widest", float("inf")))  # evening out must not widen a line
        it["size"] = round(max(5.0, mm(px) * PT_PER_MM), 1)
        it["y"] = round(base - BASELINE * mm(px), 2)

    for s in h_rules:
        items.append({"kind": "line", "x": mm(s.a), "y": mm(s.pos - max(1, s.thick) / 2), "w": mm(s.length),
                      "h": round(max(0.18, min(0.8, mm(s.thick))), 2)})
    for s in v_rules:
        items.append({"kind": "line", "x": mm(s.pos - max(1, s.thick) / 2), "y": mm(s.a),
                      "w": round(max(0.18, min(0.8, mm(s.thick))), 2), "h": mm(s.length)})
    for box in pictures:
        on_a_line = any(box[0] - 5 <= s.b and s.a <= box[2] + 5 and box[1] <= s.pos <= box[3] for s in h_rules)
        items.append({"kind": "image", "x": mm(box[0]), "y": mm(box[1]), "w": mm(box[2] - box[0]),
                      "h": mm(box[3] - box[1]), "png": _cut_out(bitmap, box), "filled_only": on_a_line})

    for grid in grids:
        items.append(_table_item(grid, words, body_h, mm, notes))

    counts = {k: sum(i["kind"] == k for i in items) for k in ("text", "field", "table", "image")}
    notes.insert(0, _("Placed everything where it is on the picture: {text} lines of text, {fields} fill-in spots, "
                      "tables: {tables}, pictures (signature, stamp or logo): {pictures}.").format(
        text=counts["text"], fields=counts["field"], tables=counts["table"], pictures=counts["image"]))
    block = ExactBlock(width_mm=page_mm[0], height_mm=round(page_mm[1] - 0.8, 2), items=items,
                       picture_mm=[mm(W), mm(H)])
    block.sanitize()
    return block


def _table_item(grid: Grid, words: list[OcrWord], body_h: float, mm, notes: list[str]) -> dict:
    table = build_table(grid, words, notes)
    per_cell = assign_words(grid, words)
    nc = grid.ncols
    for j, col in enumerate(table.columns):
        col.width = max(1.0, mm(grid.xs[j + 1] - grid.xs[j]))
    aligns = {True: [[] for _ in range(nc)], False: [[] for _ in range(nc)]}
    sizes = []
    for i, cell in enumerate(grid.cells):
        ws = per_cell[i]
        if not ws:
            continue
        sizes.append(_font_px(ws))
        x1, _, x2, _ = cell.box
        left, right = min(w.x for w in ws) - x1, x2 - max(w.x + w.w for w in ws)
        width = max(1, x2 - x1)
        if abs(left - right) <= 0.2 * width and left > 0.12 * width:
            side = "center"
        elif left > right and left > 0.25 * width:
            side = "right"
        else:
            side = "left"
        aligns[cell.r1 == 0][cell.c1].append(side)

    def common(values: list[str]) -> str:
        return max(("center", "left", "right"), key=values.count) if values else "left"  # a tie reads as centred

    size_px = median(sizes) if sizes else 1.1 * body_h
    # words are printed on the form; anything with digits was written in
    printed = [[r, c] for r, row in enumerate(table.rows) for c, v in enumerate(row) if v and not any(ch.isdigit() for ch in v)]
    return {"kind": "table", "x": mm(grid.xs[0]), "y": mm(grid.ys[0]), "w": mm(grid.xs[-1] - grid.xs[0]),
            "h": mm(grid.ys[-1] - grid.ys[0]), "size": round(max(5.0, mm(size_px) * PT_PER_MM), 1),
            "table": table.to_dict(), "rows_mm": [mm(b - a) for a, b in zip(grid.ys, grid.ys[1:])],
            "head_align": [common(a) for a in aligns[True]], "body_align": [common(a) for a in aligns[False]],
            "printed": printed}
