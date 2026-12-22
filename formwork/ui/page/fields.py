"""Field types on the page: the widgets that hold the value, and the tool bar's extra controls.
Add a type with register_field_widget(); the type itself lives in core/fields.py."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ...core.blocks import FieldBlock
from ...core.fields import field_type, field_types
from ...core.localization import format_number, parse_number
from ..editor.datepicker import DatePicker
from ..editor.widgets import dropdown, entry
from ..selectable import selectable
from ...i18n import _

Widgets = Callable[[FieldBlock, object], list[Gtk.Widget]]
_values: dict[str, Widgets] = {}
_tools: dict[str, Widgets] = {}


def register_field_widget(kind: str, value: Widgets, tools: Widgets | None = None) -> None:
    _values[kind] = value
    if tools:
        _tools[kind] = tools


def value_widgets(b: FieldBlock, host) -> list[Gtk.Widget]:
    return _values.get(b.kind, _values["text"])(b, host)


def _set(b: FieldBlock, host, name: str):
    return lambda v: (setattr(b, name, v or None), host.ctx.changed(b, name))


def _flat(text: str, on_change) -> Gtk.Widget:
    return entry(text, on_change, _("Value"), "pg-entry", "pg-field-value", width_chars=4)


def _text(b, host):
    return [_flat(b.value or "", _set(b, host, "value"))]


def _number(b, host):
    shown = b.value or ""
    if shown:
        n = parse_number(shown)  # stored canonically (1234.5); typed in the document's locale (1234,5)
        shown = format_number(n, host.ctx.locale) if n is not None else shown

    def typed(text: str) -> None:
        n = parse_number(text, host.ctx.locale)
        b.value = (format(n, "f") if n is not None else text) or None
        host.ctx.changed(b, "value")

    out = [_flat(shown, typed)]
    if b.unit:
        out.append(selectable(Gtk.Label(label=b.unit)))
    return out


def _picker(b, host, name: str, hint: str) -> Gtk.Widget:
    dp = DatePicker(getattr(b, name), host.ctx.locale, _set(b, host, name), hint)
    dp.add_css_class("pg-datepicker")
    return dp


def _date(b, host):
    return [_picker(b, host, "value", _("Pick a date"))]


def _period(b, host):
    return [_picker(b, host, "value", _("Start date")), selectable(Gtk.Label(label=host.ctx.locale.period_sep)),
            _picker(b, host, "value_end", _("End date"))]


def _check(b, host):
    tick = Gtk.CheckButton(active=bool(b.value), tooltip_text=_("Ticked on filled copies"))
    tick.update_property([Gtk.AccessibleProperty.LABEL], [b.label or _("Tick box")])
    tick.connect("toggled", lambda w: _set(b, host, "value")("1" if w.get_active() else ""))
    return [tick]


def _choice(b, host):
    choices = b.choices()
    if choices:
        return [dropdown([("", _("(not chosen)")), *((o, o) for o in choices)], b.value or "", _set(b, host, "value"))]
    hint = Gtk.Label(label=_("Type the choices in the tool bar above"))
    hint.add_css_class("pg-placeholder")
    return [hint]


def _serial(b, host):
    out: list[Gtk.Widget] = [Gtk.Label(label=b.value or "")]
    if not b.value:
        give = Gtk.Button(label=_("Give it the next number"))
        give.add_css_class("pg-give")
        give.connect("clicked", lambda *_: give_number(b, host))
        out.append(give)
    return out


def give_number(b: FieldBlock, host) -> None:
    """The next number of this field's series (its prefix), given once."""
    prefix = b.unit.strip()
    b.value = f"{prefix}{host.app.library.next_number(prefix or 'default'):04d}"
    host.ctx.changed(b, "value")
    host.refresh_block(b)


def _unit_entry(hint: str, width: int) -> Widgets:
    return lambda b, host: [entry(b.unit, _set_unit(b, host), hint, width_chars=width, hexpand=False)]


def _set_unit(b, host):
    return lambda v: (setattr(b, "unit", v), host.ctx.changed(b, "unit"))


def _choice_tools(b, host):
    choices = entry(", ".join(b.options), None, _("Choices, separated by commas"), width_chars=24, hexpand=False)

    def keep(*_a) -> None:
        options = [o.strip() for o in choices.get_text().split(",") if o.strip()]
        if options != b.options:
            b.options = options
            host.ctx.changed(b, "options")
            host.refresh_block(b)

    choices.connect("activate", keep)
    choices.commits = True
    focus = Gtk.EventControllerFocus()
    focus.connect("leave", lambda *_: GLib.idle_add(lambda: (keep(), False)[1]))
    choices.add_controller(focus)
    return [choices]


def field_tools(b: FieldBlock, host) -> list[Gtk.Widget]:
    def set_kind(kind: str) -> None:
        if field_type(b.kind).own_value:
            b.value = None
        b.kind = kind
        field_type(kind).convert(b, host.ctx.locale)
        host.ctx.changed(b, "kind")
        host.refresh_block(b)

    kinds = [(name, _(kind.label)) for name, kind in field_types.items()]
    if b.kind not in field_types:
        kinds.append((b.kind, b.kind))  # from a newer version: shown, not lost
    extra = _tools.get(b.kind)
    return [dropdown(kinds, b.kind, set_kind), *(extra(b, host) if extra else [])]


register_field_widget("text", _text)
register_field_widget("number", _number, _unit_entry(_("Unit"), 6))
register_field_widget("date", _date)
register_field_widget("period", _period)
register_field_widget("check", _check)
register_field_widget("choice", _choice, _choice_tools)
register_field_widget("serial", _serial, _unit_entry(_("Prefix, e.g. INV-"), 10))
