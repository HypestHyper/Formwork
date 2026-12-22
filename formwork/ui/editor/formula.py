"""Writing a table formula the way a spreadsheet does it: click or drag over cells to put their addresses in,
with a small helper popup above the table that never moves the page."""

from __future__ import annotations

import re
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from ...core.formulas import function_names, index_to_col
from .. import menu
from ..selectable import selectable
from ...i18n import _

# canonical name: what goes between its brackets, what it does
SYNTAX = {
    "SUM": (("cells",), _("adds them up")),
    "AVERAGE": (("cells",), _("the mean")),
    "MIN": (("cells",), _("the smallest")),
    "MAX": (("cells",), _("the largest")),
    "COUNT": (("cells",), _("how many are numbers")),
    "IF": (("test", "then", "else"), _("one value or the other")),
    "COUNTA": (("cells",), _("how many are filled in")),
    "IFERROR": (("value", "otherwise"), _("something else if it fails")),
    "ROUND": (("number", "decimals"), _("rounds it")),
    "ABS": (("number",), _("without its sign")),
    "AND": (("test", "test"), _("both true")),
    "OR": (("test", "test"), _("either true")),
    "NOT": (("test",), _("the opposite")),
}
BUTTONS = ("SUM", "AVERAGE", "MIN", "MAX", "COUNT", "IF")


def explain(name: str, locale) -> str:
    args, what = SYNTAX.get(name, (("…",), ""))
    return f"{locale.local_function(name)}({f'{locale.arg_sep} '.join(args)}) {what}".rstrip()


def suggest(text: str, cursor: int, locale, columns: list[str]) -> tuple[int, list[tuple[str, str]]]:
    """(where the half-typed word starts, [(what to show, what to put there)]) for the text before the cursor."""
    before = text[:cursor]
    if not text.startswith("="):
        return cursor, []
    word = re.search(r"\[([^\[\]]*)$", before)  # inside [...]: column names only
    if word is None:
        word = re.search(r"(?<=[=(;,+\-*/^<>&:])\s*([^\W\d_]+)$", before)
        if word is None:
            return cursor, []
        start, typed = word.start(1), word.group(1).casefold()
        found = [(explain(n, locale), f"{locale.local_function(n)}(") for n in function_names()
                 if locale.local_function(n).casefold().startswith(typed)]
    else:
        start, typed, found = word.start(), word.group(1).casefold(), []
    found += [(_("[{c}] column").format(c=c), f"[{c}]") for c in columns if c and c.casefold().startswith(typed)]
    return start, found[:6]


def reference(a: tuple[int, int], b: tuple[int, int]) -> str:
    """(row, col) corners -> "B2" or "B2:C5"."""
    first = f"{index_to_col(min(a[1], b[1]))}{min(a[0], b[0]) + 1}"
    last = f"{index_to_col(max(a[1], b[1]))}{max(a[0], b[0]) + 1}"
    return first if first == last else f"{first}:{last}"


def pointing(text: str, cursor: int, span: tuple[int, int] | None) -> bool:
    """Would a click on a cell put its address here? After an operator or bracket, or over the one just put."""
    if not text.startswith("="):
        return False
    if span and span[1] == cursor:
        return True
    before = text[:cursor].rstrip()
    return bool(before) and before[-1] in "=(;,+-*/^<>&:"


def put(text: str, cursor: int, span: tuple[int, int] | None, ref: str) -> tuple[str, tuple[int, int]]:
    """`text` with `ref` at the cursor, replacing the reference clicked just before it."""
    start = span[0] if span and span[1] == cursor else cursor
    return text[:start] + ref + text[cursor:], (start, start + len(ref))


def closed(text: str, cursor: int) -> str:
    """`text` with the brackets left open before `cursor` closed right after it, unless the rest already
    closes them: picking cells for "=SUM(" gives "=SUM(A1:A3)", the cursor still after the reference."""
    before, rest = text[:cursor], text[cursor:]
    if '"' in text:  # brackets inside quoted text aren't counted right here: leave it as typed
        return text
    missing = before.count("(") - before.count(")") - (rest.count(")") - rest.count("("))
    return before + rest + ")" * missing if missing > 0 and not rest.strip() else text


class Helper:
    """The popup. Nothing in it takes the focus: typing goes on in the cell."""

    def __init__(self, over: Gtk.Widget, locale, on_function: Callable[[str], None]) -> None:
        width = over.get_width()
        self.pop = menu.popover(over, width / 2, 0)
        self.pop.set_autohide(False)
        self.pop.set_can_focus(False)
        self.pop.set_position(Gtk.PositionType.TOP)  # clear of the cells there are to click
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=8, margin_bottom=8,
                      margin_start=8, margin_end=8)
        self.title = selectable(Gtk.Label(xalign=0))
        self.title.add_css_class("heading")
        box.append(self.title)
        buttons = Gtk.Box(spacing=4)
        for name in BUTTONS:
            local = locale.local_function(name)
            b = Gtk.Button(label=local, focus_on_click=False, can_focus=False)
            b.add_css_class("small")
            b.set_tooltip_text(explain(name, locale))
            b.connect("clicked", lambda *_, n=local: on_function(n))
            buttons.append(b)
        box.append(buttons)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.matches: list[tuple[str, str]] = []
        self.start = self.chosen = 0
        self.on_pick: Callable[[], None] = lambda: None
        box.append(self.list)
        hint = selectable(Gtk.Label(xalign=0, label=_("Click a cell to add it, drag for a range, click a heading for "
                                                    "the column.\nTab completes, Enter finishes, Esc undoes.")))
        hint.add_css_class("small")
        hint.add_css_class("dim")
        box.append(hint)
        self.result = selectable(Gtk.Label(xalign=0))
        box.append(self.result)
        self.pop.set_child(box)
        self.pop.popup()

    def show(self, address: str, result: str) -> None:
        self.title.set_label(_("Formula in {address}").format(address=address))
        self.result.set_label(_("Result: {result}").format(result=result) if result else "")
        self.pop.present()

    def offer(self, start: int, matches: list[tuple[str, str]]) -> None:
        """What the word being typed could become: Tab takes the marked one, Up and Down move the mark."""
        if (start, matches) == (self.start, self.matches):
            return
        self.start, self.matches, self.chosen = start, matches, 0
        while self.list.get_first_child() is not None:
            self.list.remove(self.list.get_first_child())
        for i, (shown, _insert) in enumerate(matches):
            b = Gtk.Button(child=Gtk.Label(label=shown, xalign=0), focus_on_click=False, can_focus=False)
            b.add_css_class("menu-row")
            b.connect("clicked", lambda *_, i=i: (setattr(self, "chosen", i), self.on_pick()))
            self.list.append(b)
        self._mark()
        self.pop.present()  # its height changed: place it again, or GTK drops it

    def step(self, by: int) -> None:
        self.chosen = (self.chosen + by) % len(self.matches)
        self._mark()

    def _mark(self) -> None:
        child, i = self.list.get_first_child(), 0
        while child is not None:
            (child.add_css_class if i == self.chosen else child.remove_css_class)("chosen")
            child, i = child.get_next_sibling(), i + 1

    def close(self) -> None:
        self.pop.popdown()
