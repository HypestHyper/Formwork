"""Adw.Application: wires settings, library, search index, fonts, theme and actions."""

from __future__ import annotations

import sys

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .. import __version__, paths  # noqa: E402
from ..core.library import Library  # noqa: E402
from ..index import SqliteFtsIndex, attach  # noqa: E402
from ..ocr import TesseractCli  # noqa: E402
from ..settings import Settings  # noqa: E402
from . import fonts, prefs, shortcuts  # noqa: E402
from .style import Style  # noqa: E402
from ..i18n import _

APP_ID = "io.github.HypestHyper.Formwork"

_SCHEMES = {"system": Adw.ColorScheme.DEFAULT, "light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}


def open_library(path) -> Library:
    """Open the library. A file that isn't a database is moved aside (never deleted) and replaced."""
    import sqlite3
    import time
    from pathlib import Path

    try:
        lib = Library(path)
        lib.conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return lib
    except sqlite3.DatabaseError as e:
        # Only a file that really isn't a database is set aside. A locked or full disk is not damage.
        code = getattr(e, "sqlite_errorcode", None)
        if code not in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
            print(f"formwork: can't open the library: {e}", file=sys.stderr)
            raise SystemExit(1) from None
        p = Path(path)
        backup = p.with_name(f"{p.name}.damaged-{int(time.time())}")
        p.rename(backup)
        print(f"formwork: the library file was damaged; moved it to {backup} and started a new one", file=sys.stderr)
        return Library(path)
    except RuntimeError as e:  # created by a newer version
        print(f"formwork: {e}. Update Formwork to open this library.", file=sys.stderr)
        raise SystemExit(1) from None


class FormworkApp(Adw.Application):
    def __init__(self, flags: Gio.ApplicationFlags = Gio.ApplicationFlags.DEFAULT_FLAGS) -> None:
        super().__init__(application_id=APP_ID, flags=flags | Gio.ApplicationFlags.HANDLES_OPEN)
        self.settings = Settings.load()
        self.library: Library
        self.index: SqliteFtsIndex
        self.style_: Style

    # ------------------------------------------------------------ lifecycle
    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        fonts.register()
        self.library = open_library(paths.default_library_path())
        self.index = attach(self.library)  # type: ignore[assignment]
        self.index.rebuild_if_stale(self.library)
        self.ocr_backend = TesseractCli()  # swappable: anything implementing ocr.OcrBackend
        self.ocr_backend.best = self.settings.ocr_quality == "best"
        self.style_ = Style()
        sm = Adw.StyleManager.get_default()
        sm.connect("notify::dark", lambda *_: self.apply_style())
        self.apply_style()
        self._add_actions()

    def _daily_backup(self) -> None:
        from ..core.backup import back_up_if_due
        from ..paths import data_dir

        try:
            back_up_if_due(self.library, data_dir() / "backups")
        except Exception as e:  # noqa: BLE001 - a failed backup must never stop the app
            print(f"formwork: backup failed: {e}", file=sys.stderr)

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            from .window import MainWindow

            self._daily_backup()
            win = MainWindow(self)
        win.present()

    def do_open(self, files: list, _n: int, _hint: str) -> None:
        """`formwork file.pdf`, or Open with > Formwork: each PDF or picture opens in the PDF editor."""
        self.activate()
        win = self.props.active_window
        for f in files:
            path = f.get_path()
            if path and win is not None:
                win.open_file(path)

    def do_shutdown(self) -> None:
        # Quitting doesn't close windows, so flush the open editor first or the last edits are lost.
        win = self.props.active_window
        if win is not None and hasattr(win, "close_document"):
            win._remember_tabs()
            win._restoring = True
            win.close_all_tabs()
        self.library.close()
        Adw.Application.do_shutdown(self)

    # ------------------------------------------------------------ theme
    _desktop_animations = None

    def apply_style(self) -> None:
        sm = Adw.StyleManager.get_default()
        sm.set_color_scheme(_SCHEMES[self.settings.scheme])
        s = self.settings
        self.style_.apply(s.seed, sm.get_dark(), s.palette, s.size)
        for win in self.get_windows():
            if hasattr(win, "fit_min_width"):
                win.fit_min_width()  # the Size preference changes what the window needs
        desktop = Gtk.Settings.get_default()
        if desktop is not None:  # on top of the desktop's own setting: animations play only if neither says no
            if self._desktop_animations is None:
                self._desktop_animations = desktop.props.gtk_enable_animations
            desktop.props.gtk_enable_animations = self._desktop_animations and s.reduce_motion != "1"

    # ------------------------------------------------------------ actions
    def _italic_or_import(self) -> None:
        win = self._win()
        if win and not (win.view and win.view.italic_key()):
            win.choose_form_picture()

    def _action(self, name: str, cb, accel: str | None = None) -> None:
        act = Gio.SimpleAction.new(name, None)
        act.connect("activate", lambda *_: cb())
        self.add_action(act)
        if accel:
            self.set_accels_for_action(f"app.{name}", [accel])

    def _win(self):
        return self.props.active_window

    def _add_actions(self) -> None:
        self._action("new-document", lambda: self._win() and self._win().new_document(), "<Control>n")
        self.set_accels_for_action("app.new-document", ["<Control>n", "<Control>t"])
        # Ctrl+F finds in the open document, like Office; with none open it searches the library
        self._action("search", self._find, "<Control>f")
        self._action("save", lambda: self._win() and self._win().save_now(), "<Control>s")
        self._action("undo", lambda: self._win() and self._win().undo(), "<Control>z")
        self._action("redo", lambda: self._win() and self._win().redo(), "<Control><Shift>z")
        self._action("print", lambda: self._win() and (self._win().pdf_view.print_pdf() if self._win().pdf_view
                                                        else self._win().view and self._win().view.show_export()), "<Control>p")
        self._action("toggle-preview", lambda: self._win() and self._win().view and
                     self._win().view.set_preview(not self._win().view.preview_btn.get_active()), "F9")
        self._action("open-file", lambda: self._win() and self._win().choose_open_file(), "<Control>o")
        self._action("home", lambda: self._win() and self._win().show_home(), "<Alt>f")
        self._action("import-form", lambda: self._win() and self._win().choose_form_picture())
        # Ctrl+I is italic while writing, and "import from picture" otherwise: an application accelerator
        # wins over the editor's own keys, so the choice is made here
        self._action("italic-or-import", self._italic_or_import, "<Control>i")
        self._action("poster", lambda: self._win() and self._win().show_poster())
        self._action("find", lambda: self._win() and self._win().view and self._win().view.findbar.open(), "<Control>h")
        self._action("backups", lambda: self._win() and self._win().show_backups())
        self._action("spelling", lambda: self._win() and self._win().view and self._win().view.show_spelling(), "F7")
        self._action("toggle-sidebar", lambda: self._win() and self._win().toggle_sidebar(), "F8")
        self._action("fullscreen", lambda: (w := self._win()) and (w.unfullscreen() if w.is_fullscreen() else w.fullscreen()),
                     "F11")
        self._action("close-tab", lambda: self._win() and self._win().close_document(), "<Control>w")
        self._action("next-tab", lambda: self._win() and self._win().next_tab(1), "<Control>Page_Down")
        self._action("prev-tab", lambda: self._win() and self._win().next_tab(-1), "<Control>Page_Up")
        self._action("preferences", self._show_prefs, "<Control>comma")
        self._action("shortcuts", lambda: shortcuts.build().present(self._win()), "<Control>question")
        self._action("about", self._show_about)
        self._action("quit", self.quit, "<Control>q")

    def _show_prefs(self) -> None:
        prefs.build(self.settings, self.apply_style, self).present(self._win())

    def _show_about(self) -> None:
        about = Adw.AboutDialog(application_name=_("Formwork"), version=__version__, application_icon=APP_ID,
                                comments=_("Build, fill, search and print standardized documents."),
                                website="https://github.com/HypestHyper/Formwork",
                                issue_url="https://github.com/HypestHyper/Formwork/issues",
                                license_type=Gtk.License.GPL_3_0)
        about.present(self._win())

    def _find(self) -> None:
        """Ctrl+F finds in the open document or PDF, like Office; with none open it searches the library."""
        win = self._win()
        if win is None:
            return
        if win.pdf_view is not None:
            win.pdf_view.open_find()
        elif win.view is not None:
            win.view.findbar.open()
        else:
            win.focus_search()

    def build_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        menu.append(_("Import form from picture…"), "app.import-form")
        menu.append(_("Print a picture at real size…"), "app.poster")
        menu.append(_("Backups…"), "app.backups")
        menu.append(_("Preferences"), "app.preferences")
        menu.append(_("Keyboard shortcuts"), "app.shortcuts")
        menu.append(_("About Formwork"), "app.about")
        menu.append(_("Quit"), "app.quit")
        return menu


def main(argv: list[str] | None = None) -> int:
    GLib.set_prgname(APP_ID)  # dialogs without an application take their window class from this
    GLib.set_application_name("Formwork")
    Gtk.Window.set_default_icon_name(APP_ID)
    return FormworkApp().run(argv if argv is not None else sys.argv)
