"""Native date picker: a button that opens a calendar popover. Values are ISO dates (or None)."""

from __future__ import annotations

from datetime import date
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ...core.localization import Locale  # noqa: E402
from ..icons import icon  # noqa: E402
from ...i18n import _


def _to_glib(d: date) -> GLib.DateTime:
    return GLib.DateTime.new_local(d.year, d.month, d.day, 0, 0, 0)


class DatePicker(Gtk.MenuButton):
    def __init__(self, value: str | None, locale: Locale, on_change: Callable[[str | None], None], placeholder: str = _("Pick a date")) -> None:
        super().__init__(hexpand=True, always_show_arrow=False)
        self.locale, self.on_change, self.placeholder = locale, on_change, placeholder
        self._syncing = False
        self.add_css_class("date-picker")
        self.value: date | None = None
        try:
            self.value = date.fromisoformat(value) if value else None
        except ValueError:
            self.value = None

        face = Gtk.Box(spacing=8, halign=Gtk.Align.START)
        face.append(icon("calendar_month"))
        self.label = Gtk.Label(xalign=0, hexpand=True)
        face.append(self.label)
        self.set_child(face)

        self.calendar = Gtk.Calendar()
        self.calendar.connect("day-selected", self._on_day)
        today = Gtk.Button(label=_("Today"))
        today.add_css_class("text")
        today.add_css_class("small")
        today.connect("clicked", lambda *_: self._pick(date.today(), close=True))
        clear = Gtk.Button(label=_("Clear"))
        clear.add_css_class("text")
        clear.add_css_class("small")
        clear.connect("clicked", lambda *_: self._clear())
        row = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        row.append(clear)
        row.append(today)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
        box.append(self.calendar)
        box.append(row)
        self.set_popover(Gtk.Popover(child=box))
        self._refresh()

    def _refresh(self) -> None:
        self.label.set_label(self.value.strftime(self.locale.date_format) if self.value else self.placeholder)
        self.label.remove_css_class("dim")
        if not self.value:
            self.label.add_css_class("dim")
        if self.value:
            self._syncing = True
            self.calendar.select_day(_to_glib(self.value))
            self._syncing = False

    def _on_day(self, cal: Gtk.Calendar) -> None:
        if self._syncing:
            return
        dt = cal.get_date()
        self._pick(date(dt.get_year(), dt.get_month(), dt.get_day_of_month()), close=False)

    def _pick(self, d: date, close: bool) -> None:
        self.value = d
        self._refresh()
        self.on_change(d.isoformat())
        if close:
            self.popdown()

    def _clear(self) -> None:
        self.value = None
        self._refresh()
        self.on_change(None)
        self.popdown()
