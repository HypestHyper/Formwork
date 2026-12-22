"""Material Symbols Rounded icons as labels. Names come from data/icon-names.txt."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from .fonts import ICON_CODEPOINTS  # noqa: E402


def glyph(name: str) -> str:
    return chr(ICON_CODEPOINTS[name])  # KeyError on typos: add the name to icon-names.txt


def icon(name: str, *classes: str, filled: bool = False) -> Gtk.Label:
    # accessible_role must be a construct argument: calling set_accessible_role() on a widget changes the role of
    # the whole class in PyGObject (every Label in the app would be hidden from screen readers).
    lbl = Gtk.Label(label=glyph(name), accessible_role=Gtk.AccessibleRole.PRESENTATION)
    lbl.add_css_class("icon")
    if filled:
        lbl.add_css_class("filled")
    for c in classes:
        lbl.add_css_class(c)
    return lbl


def button(label: str | None = None, icon_name: str | None = None, *classes: str, tooltip: str | None = None) -> Gtk.Button:
    """Pill button with optional icon and label. classes: filled, tonal, text, outlined, danger, small, circle, flat."""
    btn = Gtk.Button(valign=Gtk.Align.CENTER)  # never stretched by a tall bar into an oval
    box = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
    if icon_name:
        box.append(icon(icon_name))
    if label:
        box.append(Gtk.Label(label=label))
    btn.set_child(box)
    if not label:
        btn.add_css_class("circle")
        if tooltip:
            btn.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    for c in classes:
        btn.add_css_class(c)
    if tooltip:
        btn.set_tooltip_text(tooltip)
    return btn
