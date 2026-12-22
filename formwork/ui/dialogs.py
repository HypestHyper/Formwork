"""Small reusable dialogs (Adw.AlertDialog based)."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk  # noqa: E402

from .selectable import selectable_tree
from ..i18n import _


def ask_text(parent: Gtk.Widget | None, heading: str, initial: str, confirm: str, on_ok: Callable[[str], None],
             placeholder: str = "", allow_empty: bool = False) -> Adw.AlertDialog:
    dlg = Adw.AlertDialog(heading=heading)
    dlg.add_response("cancel", _("Cancel"))
    dlg.add_response("ok", confirm)
    dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dlg.set_default_response("ok")
    dlg.set_close_response("cancel")
    entry = Gtk.Entry(text=initial, placeholder_text=placeholder, activates_default=True)
    entry.set_property("enable-undo", False)
    dlg.set_extra_child(entry)
    dlg.set_response_enabled("ok", allow_empty or bool(initial.strip()))
    entry.connect("changed", lambda e: dlg.set_response_enabled("ok", allow_empty or bool(e.get_text().strip())))

    def on_response(_d, response: str) -> None:
        if response == "ok" and (allow_empty or entry.get_text().strip()):
            on_ok(entry.get_text().strip())

    dlg.connect("response", on_response)
    selectable_tree(dlg)
    dlg.present(parent)
    entry.grab_focus()
    return dlg


def confirm(parent: Gtk.Widget | None, heading: str, body: str, action: str, on_ok: Callable[[], None]) -> Adw.AlertDialog:
    dlg = Adw.AlertDialog(heading=heading, body=body)
    dlg.add_response("cancel", _("Cancel"))
    dlg.add_response("ok", action)
    dlg.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
    dlg.set_close_response("cancel")
    dlg.connect("response", lambda _d, r: r == "ok" and on_ok())
    selectable_tree(dlg)
    dlg.present(parent)
    return dlg


def local_path(file, widget: Gtk.Widget) -> str | None:
    """The chosen file's path; a location that has none (a network share) gets a message instead of a crash."""
    path = file.get_path()
    root = widget.get_root()
    if path is None and hasattr(root, "toast"):
        root.toast(_("That location can't be used. Choose a folder on this computer."))
    return path
