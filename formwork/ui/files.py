"""Telling where a file is, and opening the folder it is in (through the desktop's own file manager)."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402
from ..i18n import _


def shown(path) -> str:
    """The path as people write it: with ~ for the home folder."""
    text, home = str(path), str(Path.home())
    return "~" + text[len(home):] if text == home or text.startswith(home + "/") else text


def show_in_folder(path, window: Gtk.Window | None) -> None:
    def done(launcher, result) -> None:
        try:
            launcher.open_containing_folder_finish(result)
        except GLib.Error:
            pass  # no file manager to ask: the path is on screen to copy

    Gtk.FileLauncher.new(Gio.File.new_for_path(str(path))).open_containing_folder(window, None, done)


def folder_button(path) -> Gtk.Button:
    button = Gtk.Button(label=_("Show in folder"), halign=Gtk.Align.START)
    button.add_css_class("text")
    button.add_css_class("small")
    button.set_tooltip_text(str(path))
    button.connect("clicked", lambda b: show_in_folder(path, b.get_root()))
    return button
