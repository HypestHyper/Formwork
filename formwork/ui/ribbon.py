"""Word-style ribbon: tabs, each with a row of captioned tool groups.

A group holds large buttons (icon over name), small buttons stacked three high, or lines of controls (the
Font and Paragraph groups). In a narrow window the names go and groups wrap onto another line, so nothing is
ever cut off. libadwaita older than 1.7 has no wrap box; there the bar scrolls sideways instead.
"""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, GObject, Gtk  # noqa: E402

from .icons import icon
from .selectable import selectable
from ..i18n import _

_WRAPS = hasattr(Adw, "WrapBox")
_RowBase = Adw.WrapBox if _WRAPS else Gtk.Box


def _face(b: Gtk.Widget, label: str, icon_name: str, large: bool) -> None:
    """Icon beside the name (small) or above it (large, Word's big buttons)."""
    if large:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        box.append(icon(icon_name, "rb-icon-l"))
        lab = Gtk.Label(label=label, justify=Gtk.Justification.CENTER, wrap=True, max_width_chars=9, lines=2)
        b.add_css_class("rb-large")
    else:
        box = Gtk.Box(spacing=5, halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
        box.append(icon(icon_name))
        lab = Gtk.Label(label=label)
    lab.add_css_class("rb-label")
    box.append(lab)
    b.set_child(box)


def big_button(label: str, icon_name: str, fn: Callable[[], None] | None = None, tooltip: str | None = None,
               toggle: bool = False, large: bool = False) -> Gtk.Button:
    """A tool button: an icon with its name beside it, or above it when `large`."""
    # never takes the focus: Cut, Copy, Paste and the formatting tools act on the text that has it
    b: Gtk.Button = (Gtk.ToggleButton if toggle else Gtk.Button)(valign=Gtk.Align.CENTER, focus_on_click=False)
    _face(b, label, icon_name, large)
    b.add_css_class("rb-big")
    b.set_tooltip_text(tooltip or label)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tooltip or label])
    if fn is not None and not toggle:
        b.connect("clicked", lambda *_: fn())
    return b


def big_menu_button(label: str, icon_name: str, popover: Gtk.Popover | None = None, menu=None, tooltip: str | None = None,
                    large: bool = False) -> Gtk.MenuButton:
    mb = Gtk.MenuButton(valign=Gtk.Align.CENTER, always_show_arrow=False, focus_on_click=False)
    _face(mb, label, icon_name, large)
    mb.add_css_class("rb-big")
    mb.set_tooltip_text(tooltip or label)
    mb.update_property([Gtk.AccessibleProperty.LABEL], [tooltip or label])
    if popover is not None:
        mb.set_popover(popover)
    if menu is not None:
        mb.set_menu_model(menu)
    return mb


def small_button(label: str, icon_name: str, fn: Callable[[], None], tooltip: str | None = None) -> Gtk.Button:
    """A tool of the selected block."""
    b = big_button(label, icon_name, fn, tooltip)
    b.add_css_class("rb-small")  # (marks it as a block tool)
    return b


def icon_button(icon_name: str, tooltip: str, fn: Callable[[], None] | None = None, toggle: bool = False) -> Gtk.Button:
    """An icon-only tool for the lines of the Font and Paragraph groups (bold, alignment...)."""
    b: Gtk.Button = Gtk.ToggleButton(focus_on_click=False) if toggle else Gtk.Button(focus_on_click=False)
    box = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)  # (the same make-up as the other tools: same size)
    box.append(icon(icon_name))
    b.set_child(box)
    b.add_css_class("rb-big")
    b.add_css_class("rb-icon")
    b.set_tooltip_text(tooltip)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    if fn is not None and not toggle:
        b.connect("clicked", lambda *_: fn())
    return b


STACK = 3  # small buttons per column, as in Word

_LABEL_CLASSES = ("rb-label",)


def _show_labels(root: Gtk.Widget, shown: bool) -> None:
    """Show or hide the text under/next to ribbon icons. Hidden (not shrunk), so the icon is exactly centred."""
    for cls in _LABEL_CLASSES:
        if root.has_css_class(cls):
            root.set_visible(shown)
    child = root.get_first_child()
    while child:
        _show_labels(child, shown)
        child = child.get_next_sibling()


class RibbonRow(_RowBase):
    """One bar of groups. `compact` (settable from an Adw.Breakpoint) leaves just the icons."""

    compact = GObject.Property(type=bool, default=False)

    def __init__(self) -> None:
        gaps = {"child_spacing": 0, "line_spacing": 2} if _WRAPS else {"spacing": 0}
        super().__init__(valign=Gtk.Align.START, vexpand=False, **gaps)
        self.add_css_class("ribbon")
        self.connect("notify::compact", lambda *_: self._apply_compact())

    def _apply_compact(self) -> None:
        (self.add_css_class if self.compact else self.remove_css_class)("compact")
        child = self.get_first_child()
        while child:
            if isinstance(child, RibbonGroup):
                _show_labels(child.body, child.always or not self.compact)
                child.caption.set_visible(not self.compact)
            child = child.get_next_sibling()


class RibbonGroup(Gtk.Box):
    def __init__(self, title: str, labelled: bool = True, always: bool = False) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.FILL, vexpand=False,
                         hexpand=False)  # the caption expands inside the group only
        self.always = always  # names stay even in a narrow window
        self.add_css_class("rb-group")
        self.body = Gtk.Box(spacing=2, valign=Gtk.Align.FILL, vexpand=True)
        self.body.add_css_class("rb-body")
        self.append(self.body)
        self.caption = selectable(Gtk.Label(label=title, valign=Gtk.Align.END, hexpand=True))
        self.caption.add_css_class("rb-caption")
        self.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self.foot = Gtk.Box()
        self.foot.append(self.caption)
        self.append(self.foot)
        self._col: Gtk.Box | None = None
        self._lines: list[Gtk.Box] = []

    def _prepare(self, w: Gtk.Widget) -> None:
        row = self.get_parent()
        _show_labels(w, self.always or not (isinstance(row, RibbonRow) and row.compact))

    def add(self, w: Gtk.Widget, line: int | None = None) -> Gtk.Widget:
        """Large buttons stand alone; others stack three high; `line` puts a control on that line of the group."""
        self._prepare(w)
        if line is not None:
            if not self._lines:
                column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
                self.body.append(column)
                self._lines = [Gtk.Box(spacing=2) for _ in range(2)]
                for ln in self._lines:
                    column.append(ln)
            self._lines[line].append(w)
            return w
        if w.has_css_class("rb-large"):
            w.set_valign(Gtk.Align.FILL)
            self.body.append(w)
            self._col = None
            return w
        if self._col is None or len(list(_children(self._col))) >= STACK:
            self._col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, valign=Gtk.Align.START)
            self.body.append(self._col)
        w.set_valign(Gtk.Align.START)
        w.set_halign(Gtk.Align.FILL)
        self._col.append(w)
        return w

    def add_launcher(self, button: Gtk.Widget) -> None:
        """Word's small corner button that opens all of the group's settings."""
        self.foot.append(button)

    def show_group(self, shown: bool) -> None:
        """Hide a group that has nothing to offer, instead of keeping an empty one."""
        self.set_visible(shown)

    def set_widgets(self, widgets: list[Gtk.Widget]) -> None:
        for child in list(_children(self.body)):
            self.body.remove(child)
        self._col, self._lines = None, []
        for w in widgets:
            parent = w.get_parent()
            if parent is not None:
                parent.remove(w)
            self.add(w)


def _children(w: Gtk.Widget):
    c = w.get_first_child()
    while c:
        nxt = c.get_next_sibling()
        yield c
        c = nxt


class Ribbon(Gtk.Box):
    """Word-style ribbon: a strip of tabs (File first), then the chosen tab's tools on one line.

    A contextual tab (Table, Picture...) appears while something with tools of its own is selected.
    Double-clicking a tab folds the tools away, as in Office; clicking a tab brings them back.
    """

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START, vexpand=False)
        self.add_css_class("ribbon-box")
        self.strip = Gtk.Box(spacing=2)
        self.strip.add_css_class("rb-tabs")
        self.tab_box = Gtk.Box(spacing=2)
        # in a narrow window the tabs scroll sideways rather than widen the window
        self.strip.append(Gtk.ScrolledWindow(child=self.tab_box, hscrollbar_policy=Gtk.PolicyType.EXTERNAL,
                                             vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_width=True,
                                             propagate_natural_height=True, hexpand=True))
        self.end = Gtk.Box(spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        self.strip.append(self.end)
        self.append(self.strip)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120,
                               vhomogeneous=False)
        self.tools = Gtk.Revealer(child=self.stack, reveal_child=True, transition_duration=150)
        self.append(self.tools)
        self.groups: dict[str, RibbonGroup] = {}
        self.rows: dict[str, RibbonRow] = {}
        self.tabs: dict[str, Gtk.ToggleButton] = {}
        self._first: Gtk.ToggleButton | None = None
        self._current = ""
        self._last_plain = ""  # the tab to go back to when the contextual one disappears
        self.row = self.add_tab("home", _("Home"))  # its `compact` flag drives every tab's (set from a breakpoint)
        self.row.connect("notify::compact", lambda *_: self._compact())

    def _compact(self) -> None:
        for r in self.rows.values():
            if r is not self.row:
                r.set_property("compact", self.row.compact)
        _show_labels(self.end, not self.row.compact)  # the end of the strip keeps its icons only

    def add_file_button(self, fn: Callable[[], None]) -> Gtk.Button:
        b = Gtk.Button(label=_("File"), focus_on_click=False, tooltip_text=_("New, open, import, export and settings"))
        b.add_css_class("rb-file")
        b.connect("clicked", lambda *_: fn())
        self.tab_box.prepend(b)
        return b

    def add_tab(self, key: str, label: str, context: bool = False) -> RibbonRow:
        row = RibbonRow()
        self.rows[key] = row
        self.stack.add_named(row, key)
        tab = Gtk.ToggleButton(label=label, focus_on_click=False)
        tab.add_css_class("rb-tab")
        if context:
            tab.add_css_class("rb-context")
            tab.set_visible(False)
        if self._first is None:
            self._first = tab
            tab.set_active(True)
        else:
            tab.set_group(self._first)
        tab.connect("toggled", self._on_tab, key)
        twice = Gtk.GestureClick()
        twice.connect("pressed", lambda _g, n, _x, _y: n == 2 and self.tools.set_reveal_child(not self.tools.get_reveal_child()))
        tab.add_controller(twice)
        self.tabs[key] = tab
        self.tab_box.append(tab)
        self._current = key
        return row

    def _on_tab(self, tab: Gtk.ToggleButton, key: str) -> None:
        if tab.get_active():
            self.stack.set_visible_child_name(key)
            self.tools.set_reveal_child(True)
            if not tab.has_css_class("rb-context"):
                self._last_plain = key

    def show_tab(self, key: str) -> None:
        self.tabs[key].set_active(True)

    def visible_tab(self) -> str:
        return self.stack.get_visible_child_name() or "home"

    def set_context(self, key: str, label: str | None) -> None:
        """Show the contextual tab `key` named `label`, or hide it (None)."""
        tab = self.tabs[key]
        if label:
            tab.set_label(label)
        tab.set_visible(bool(label))
        if not label and tab.get_active():
            self.show_tab(self._last_plain or "home")

    def add_group(self, key: str, title: str, line: int = 1, labelled: bool = True, always: bool = False,
                  tab: str | None = None) -> RibbonGroup:
        g = RibbonGroup(title, labelled, always)
        self.groups[key] = g
        self.rows[tab or self._current].append(g)
        return g
