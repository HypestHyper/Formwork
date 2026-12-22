"""Plain text in the UI can be selected and copied.

A selectable GtkLabel is also focusable, which would add every hint and heading to the Tab order. So a label
only takes focus once the pointer presses it (needed for Ctrl+C) and gives that up when focus moves on.
Text on buttons and list rows is left alone: pressing there has to keep meaning "click".
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402


def selectable(label: Gtk.Label) -> Gtk.Label:
    label.set_selectable(True)
    label.set_focusable(False)
    press = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
    press.connect("pressed", lambda *_: label.set_focusable(True))
    label.add_controller(press)
    focus = Gtk.EventControllerFocus()
    focus.connect("leave", lambda *_: label.set_focusable(False))
    label.add_controller(focus)
    return label


def selectable_tree(root: Gtk.Widget) -> None:
    """For widgets that build their own labels (dialogs, toasts): every label that isn't on a button."""
    if isinstance(root, (Gtk.Button, Gtk.MenuButton, Gtk.Entry, Gtk.Text)):
        return
    if isinstance(root, Gtk.Label):
        if not root.get_selectable() and not root.has_css_class("icon"):
            selectable(root)
        return
    child = root.get_first_child()
    while child:
        selectable_tree(child)
        child = child.get_next_sibling()
