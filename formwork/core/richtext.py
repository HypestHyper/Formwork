"""Text formatting: a style for a whole box, plus bold/italic/underline on stretches of it.

A run is [start, end, style] with character offsets and style "b", "i" or "u".
"""

from __future__ import annotations

import re
from typing import Any

from .model import safe_font_family

RUN_STYLES = ("b", "i", "u")
MAX_RUNS = 2000
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
GENERIC_FONTS = {"sans": 'sans-serif', "serif": '"Noto Serif", serif', "mono": 'monospace'}


def safe_color(value: Any) -> str:
    return value.lower() if isinstance(value, str) and _COLOR.fullmatch(value) else ""


def css_family(font: str) -> str:
    """CSS font-family for a stored font name ("" = the document's own)."""
    if not font:
        return ""
    return GENERIC_FONTS.get(font) or safe_font_family(font)


def clean_runs(runs: Any, length: int) -> list[list]:
    """Runs from a file we don't trust: in range, merged per style, in order."""
    spans: dict[str, list[tuple[int, int]]] = {s: [] for s in RUN_STYLES}
    for run in (runs if isinstance(runs, list) else [])[:MAX_RUNS]:
        if (isinstance(run, (list, tuple)) and len(run) == 3 and run[2] in RUN_STYLES
                and all(isinstance(n, int) and not isinstance(n, bool) for n in run[:2])):
            start, end = max(0, run[0]), min(length, run[1])
            if start < end:
                spans[run[2]].append((start, end))
    out = []
    for style, found in spans.items():
        merged: list[list[int]] = []
        for start, end in sorted(found):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        out += [[start, end, style] for start, end in merged]
    return sorted(out)


def covered(runs: list[list], start: int, end: int, style: str) -> bool:
    return any(s <= start and end <= e and k == style for s, e, k in runs)


def toggle_run(runs: list[list], start: int, end: int, style: str, length: int) -> list[list]:
    """Word's rule: if the whole stretch already has the style take it off, otherwise put it on all of it."""
    if start >= end:
        return runs
    if not covered(runs, start, end, style):
        return clean_runs([*runs, [start, end, style]], length)
    out = []
    for s, e, k in runs:
        if k != style or e <= start or s >= end:
            out.append([s, e, k])
            continue
        if s < start:
            out.append([s, start, k])
        if end < e:
            out.append([end, e, k])
    return clean_runs(out, length)


def toggle_words(runs: list[list], whole: bool, start: int, end: int, style: str, length: int) -> tuple[list[list], bool]:
    """(runs, whole-box flag) after the style is toggled on a selection. A box-wide style is handed to the
    words first, so that some of them can lose it."""
    if whole:
        runs = clean_runs([*runs, [0, length, style]], length)
    return toggle_run(runs, start, end, style, length), False


def shift_runs(old: str, new: str, runs: list[list]) -> list[list]:
    """Keep formatting on the same words after the text changed in one place (a spelling fix, say)."""
    if old == new or not runs:
        return runs
    head = 0
    while head < min(len(old), len(new)) and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < min(len(old), len(new)) - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    old_end, delta = len(old) - tail, len(new) - len(old)

    def move(pos: int, is_end: bool) -> int:
        # at an insertion point, what is typed goes before a run that starts there and after one that ends there
        if is_end:
            return pos if pos <= head else pos + delta if pos >= old_end else old_end + delta
        return pos + delta if pos >= old_end else pos if pos <= head else head

    return clean_runs([[move(s, False), move(e, True), k] for s, e, k in runs], len(new))


def segments(text: str, runs: list[list]) -> list[tuple[str, tuple[str, ...]]]:
    """The text cut at every run boundary: [(piece, styles on it)]."""
    cuts = sorted({0, len(text), *(n for s, e, _ in runs for n in (s, e) if 0 <= n <= len(text))})
    return [(text[a:b], tuple(k for k in RUN_STYLES if covered(runs, a, b, k))) for a, b in zip(cuts, cuts[1:])]


INDENT = "\u2003\u2003"  # one list level (em spaces: printing keeps them, unlike plain spaces)
BULLETS = ("• ", "◦ ", "▪ ")
MAX_LEVEL = 5
_ITEM = re.compile(r"^((?:\u2003\u2003)*)(• |◦ |▪ |(?:\d+|[a-z]|[ivxlc]+)\. )?")


def _roman(n: int) -> str:
    out = ""
    for value, digits in ((100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out, n = out + digits, n - value
    return out


def _marker(kind: str, level: int, n: int) -> str:
    """Word's defaults: • ◦ ▪ for bullets; 1. a. i. for numbers, by level."""
    if kind == "bullet":
        return BULLETS[level % 3]
    style = level % 3
    return f"{n}. " if style == 0 else f"{chr(96 + n) if n <= 26 else n}. " if style == 1 else f"{_roman(n)}. "


def _parse(line: str) -> tuple[int, str, str]:
    """(level, kind "bullet"/"number"/"", the words)."""
    m = _ITEM.match(line)
    mark = m.group(2) or ""
    kind = "bullet" if mark in BULLETS else "number" if mark else ""
    return len(m.group(1)) // len(INDENT), kind, line[m.end():]


def _changes(text: str, items: list[tuple[int, str, str]]) -> list[tuple[int, int, str]]:
    """[(line, length of its old mark, new mark)] for the lines whose mark (indent + bullet/number) changes;
    the numbers are counted afresh, per level."""
    out, counters = [], {}
    for i, line in enumerate(text.split("\n")):
        level, kind, words = items[i]
        if kind:
            counters = {k: v for k, v in counters.items() if k <= level}
            counters[level] = counters.get(level, 0) + 1
            mark = INDENT * level + _marker(kind, level, counters[level])
        else:
            if words:
                counters = {}
            mark = INDENT * level
        old = len(line) - len(_parse(line)[2])
        if line[:old] != mark:
            out.append((i, old, mark))
    return out


def apply_changes(text: str, runs: list[list], changes: list[tuple[int, int, str]]) -> tuple[str, list[list]]:
    """The changes on the stored text; formatting stays on the same words."""
    lines = text.split("\n")
    for i, old, mark in changes:
        before = "\n".join(lines)
        lines[i] = mark + lines[i][old:]
        runs = shift_runs(before, "\n".join(lines), runs)
    return "\n".join(lines), runs


def list_changes(text: str, op: str, kind: str = "", start: int = 0, end: int = 0, step: int = 0):
    """What Bullets/Numbering ("toggle"), a list level ("indent") or a fresh count ("renumber") changes."""
    items = [_parse(line) for line in text.split("\n")]
    if op == "toggle":  # the lines from start to end (the caret's line, or the selection); every line if end < 0
        first, last = (0, len(items) - 1) if end < 0 else (text.count("\n", 0, start), text.count("\n", 0, end))
        mine = [it for i, it in enumerate(items) if first <= i <= last]
        off = any(w for _l, _k, w in mine) and all(k == kind for _l, k, w in mine if w)
        items = [((0, "", w) if off else (lvl, kind if w else "", w)) if first <= i <= last else (lvl, k, w)
                 for i, (lvl, k, w) in enumerate(items)]
    elif op == "indent":
        first, last = text.count("\n", 0, start), text.count("\n", 0, end)
        items = [(max(0, min(MAX_LEVEL, lvl + step)) if first <= i <= last else lvl, k, w)
                 for i, (lvl, k, w) in enumerate(items)]
    return _changes(text, items)


def toggle_list(text: str, runs: list[list], kind: str) -> tuple[str, list[list]]:
    """Word's Bullets/Numbering on every line of a box: put the marks on (keeping each line's level), or take
    them off if they are already there."""
    return apply_changes(text, runs, list_changes(text, "toggle", kind, end=-1))


def indent_lines(text: str, runs: list[list], start: int, end: int, step: int) -> tuple[str, list[list]]:
    """Increase (step 1) or decrease (-1) the level of the lines between character offsets start..end: a
    sub-bullet, as Tab / Shift+Tab do in a list."""
    return apply_changes(text, runs, list_changes(text, "indent", start=start, end=end, step=step))


def list_mark(level: int, kind: str) -> str:
    """A new item's mark (numbers are put right by a "renumber")."""
    return INDENT * level + _marker(kind, level, 1)


def list_line(text: str, offset: int) -> tuple[int, str, str]:
    """(level, kind, words) of the line the offset is in."""
    start = text.rfind("\n", 0, offset) + 1
    end = text.find("\n", offset)
    return _parse(text[start:end if end >= 0 else len(text)])


def is_list_line(text: str, offset: int) -> bool:
    return bool(list_line(text, offset)[1])
