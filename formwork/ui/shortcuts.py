"""The keyboard shortcuts, listed. Adw.ShortcutsDialog needs libadwaita 1.8, so this uses plain rows."""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk  # noqa: E402

from .selectable import selectable_tree
from ..i18n import _

GROUPS = (
    (_("Documents"), ((_("New document"), _("Ctrl+N or Ctrl+T")), (_("Close tab"), _("Ctrl+W")), (_("Next / previous tab"), _("Ctrl+PgDn / Ctrl+PgUp")),
                   (_("Export"), _("Ctrl+P")), (_("Find (the library when no document is open)"), _("Ctrl+F")),
                   (_("Find and replace"), _("Ctrl+H")), (_("Open a file"), _("Ctrl+O")), (_("Save now"), _("Ctrl+S")),
                   (_("File menu"), _("Alt+F")), (_("Import form from picture (outside text)"), _("Ctrl+I")))),
    (_("Writing"), ((_("Undo / redo"), _("Ctrl+Z / Ctrl+Shift+Z")), (_("Bold, italic, underline"), _("Ctrl+B / Ctrl+I / Ctrl+U")),
                 (_("Page break"), _("Ctrl+Enter")), (_("Select table cells"), _("Shift+arrows")))),
    (_("View"), ((_("Spelling"), "F7"), (_("Library"), "F8"), (_("Preview"), "F9"), (_("Full screen"), "F11"), (_("Zoom"), _("Ctrl+scroll")),
              (_("Preferences"), _("Ctrl+,")), (_("Quit"), _("Ctrl+Q")))),
    (_("Focused picture, shape or page number"), ((_("Move (Shift: bigger steps)"), _("Arrows")), (_("Menu"), _("Menu or Shift+F10")),
                                               (_("Resize a picture"), "+ / -"), (_("Write in a shape"), _("Enter")),
                                               (_("Pick a corner (moving corners)"), _("PgUp / PgDn")),
                                               (_("Add / remove a corner"), _("Insert / Delete")))),
)


def build() -> Adw.PreferencesDialog:
    dialog = Adw.PreferencesDialog(title=_("Keyboard shortcuts"), search_enabled=True)
    page = Adw.PreferencesPage()
    for title, rows in GROUPS:
        group = Adw.PreferencesGroup(title=title)
        for what, keys in rows:
            row = Adw.ActionRow(title=what)
            row.add_suffix(Gtk.Label(label=keys))
            group.add(row)
        page.add(group)
    dialog.add(page)
    selectable_tree(dialog)
    return dialog
