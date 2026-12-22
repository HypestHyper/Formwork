"""Find and replace, as a bar above the page (Ctrl+H)."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from ..core.find import find, replace_all
from .editor.widgets import entry
from .icons import icon
from .selectable import selectable
from ..i18n import _


class FindBar(Gtk.Revealer):
    def __init__(self, view) -> None:
        super().__init__(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.view = view
        self._at = -1
        row = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=3, margin_bottom=8)  # room for focus rings
        self.needle = entry("", lambda _v: self._count(), _("Find"), width_chars=14, hexpand=False)
        self.needle.connect("activate", lambda *_: self.next())
        self.replacement = entry("", None, _("Replace with"), width_chars=14, hexpand=False)
        row.append(self.needle)
        row.append(self.replacement)
        self.case = Gtk.CheckButton(label=_("Match case"))
        self.word = Gtk.CheckButton(label=_("Whole words"))
        for check in (self.case, self.word):
            check.connect("toggled", lambda *_: self._count())
            row.append(check)
        self.status = selectable(Gtk.Label(xalign=0, hexpand=True))
        self.status.add_css_class("dim")
        row.append(self.status)
        for label, action in ((_("Next"), self.next), (_("Replace all"), self.replace)):
            b = Gtk.Button(label=label)
            b.add_css_class("tonal")
            b.add_css_class("small")
            b.connect("clicked", lambda *_, action=action: action())
            row.append(b)
        close = Gtk.Button(tooltip_text=_("Close (Escape)"))
        close.set_child(icon("close"))
        for css in ("flat", "circle", "small"):
            close.add_css_class(css)
        close.connect("clicked", lambda *_: self.close())
        row.append(close)
        self.set_child(Gtk.ScrolledWindow(child=row, vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, k, *_: k == Gdk.KEY_Escape and bool(self.close() or True))
        self.add_controller(keys)

    def open(self) -> None:
        self.set_reveal_child(True)
        self.needle.grab_focus()
        self._count()

    def close(self) -> None:
        self.set_reveal_child(False)

    def _found(self) -> list:
        return find(self.view.session.doc, self.needle.get_text(), self.case.get_active(), self.word.get_active())

    def _count(self) -> None:
        self._at = -1
        total = sum(n for _b, n in self._found())
        self.status.set_label(f"{total} found" if self.needle.get_text() else "")

    def next(self) -> None:
        found = [ident for ident, _n in self._found() if ident]
        if not found:
            return
        blocks = list(dict.fromkeys(found))
        self._at = (self._at + 1) % len(blocks)
        block = next((b for b in self.view.session.doc.blocks() if b.id == blocks[self._at]), None)
        if block is not None:
            self.view.reveal(block)

    def replace(self) -> int:
        n = replace_all(self.view.session.doc, self.needle.get_text(), self.replacement.get_text(),
                        self.case.get_active(), self.word.get_active())
        if n:
            self.view.session.changed(None)
            self.view.canvas.rebuild()
        self.status.set_label(_("Replaced {n}").format(n=n))
        return n
