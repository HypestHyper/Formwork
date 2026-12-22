"""Field types: what a FieldBlock's `kind` means. Register a FieldType to add one; its HTML goes through
render.html.register_field_html and its widgets through ui.page.fields.register_field_widget.

A kind this version doesn't know is kept as it is and treated as text.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from .localization import format_number, parse_number
from .periods import moved
from .registry import Registry
from .text import N_

BOX, TICKED = "\u2610", "\u2612"


def format_date(iso: str, ctx) -> str:
    try:
        return date.fromisoformat(iso).strftime(ctx.locale.date_format)
    except ValueError:
        return iso


class FieldType:
    label = N_("Text")
    words = True        # the value is prose: spell checked, found and replaced
    from_list = True    # a column of a list can fill it
    own_value = False   # the value means nothing to other kinds: dropped when switching away

    def resolve(self, b, ctx) -> str:
        """What a copy shows."""
        return b.value or "" if ctx.filled else ""

    def parse(self, b, raw: str, convention) -> None:
        """Take a value from a list."""
        b.value = raw or None

    def roll(self, b, months: int) -> None:
        """Make the value ready for next time."""

    def convert(self, b, locale) -> None:
        """The field has just become this kind: adapt or drop what it held."""
        b.value_end = None


class Number(FieldType):
    label, words = N_("Number"), False

    def resolve(self, b, ctx) -> str:
        if not ctx.filled or not b.value:
            return ""
        try:  # stored in canonical form (1234.5) ...
            n = Decimal(b.value.strip())
            n = n if n.is_finite() else None
        except InvalidOperation:  # ... but accept what someone typed in their own locale
            n = parse_number(b.value, ctx.locale)
        text = format_number(n, ctx.locale) if n is not None else b.value
        return f"{text} {b.unit}".strip()

    def parse(self, b, raw: str, convention) -> None:
        from .paste import _number  # paste builds tables, and the blocks import this module

        number = _number(raw.replace(" ", ""), convention)
        b.value = (number if number is not None else raw) or None

    def convert(self, b, locale) -> None:
        super().convert(b, locale)
        if b.value:  # "12,50" typed as text is 12.5, not 1250
            n = parse_number(b.value, locale)
            b.value = format(n, "f") if n is not None else b.value


class Date(FieldType):
    label, words = N_("Date"), False

    def resolve(self, b, ctx) -> str:
        return format_date(b.value, ctx) if ctx.filled and b.value else ""

    def parse(self, b, raw: str, convention) -> None:
        b.value = _iso(raw)

    def roll(self, b, months: int) -> None:
        b.value, b.value_end = moved(b.value, months), moved(b.value_end, months)

    def convert(self, b, locale) -> None:
        super().convert(b, locale)
        b.value = b.value if _is_date(b.value) else None


class Period(Date):
    label = N_("Period")

    def resolve(self, b, ctx) -> str:
        text = super().resolve(b, ctx)
        if text and b.value_end:
            text += f" {ctx.locale.period_sep} " + format_date(b.value_end, ctx)
        return text

    def parse(self, b, raw: str, convention) -> None:
        ends = re.split(r"\s+(?:-|–|to|până la)\s+|\s*–\s*", raw, maxsplit=1)
        b.value, b.value_end = _iso(ends[0]), _iso(ends[1]) if len(ends) > 1 else None

    def convert(self, b, locale) -> None:
        b.value = b.value if _is_date(b.value) else None
        b.value_end = b.value_end if _is_date(b.value_end) else None


class Check(FieldType):
    label, words, own_value = N_("Tick box"), False, True

    def resolve(self, b, ctx) -> str:
        return TICKED if ctx.filled and b.value else BOX

    def parse(self, b, raw: str, convention) -> None:
        b.value = "1" if raw.strip().casefold() in ("1", "x", "yes", "true", "da", "✓") else None

    def convert(self, b, locale) -> None:
        b.value = b.value_end = None


class Choice(Check):
    label = N_("Choice")

    def resolve(self, b, ctx) -> str:
        if ctx.filled and b.value:
            return b.value
        return "     ".join(f"{BOX} {o}" for o in b.choices())  # tick one by hand

    def parse(self, b, raw: str, convention) -> None:
        b.value = raw or None


class Serial(Check):
    label, from_list = N_("Document number"), False

    def resolve(self, b, ctx) -> str:
        return b.value or ""  # the number is part of the form: blank copies carry it too

    def roll(self, b, months: int) -> None:
        b.value = None  # a new number when it is next given one


def _iso(raw: str) -> str | None:
    from .paste import _iso as parse

    return parse(raw) or raw or None


def _is_date(value: str | None) -> bool:
    try:
        date.fromisoformat(value or "")
        return True
    except ValueError:
        return False


field_types: Registry[FieldType] = Registry("field type")
for _name, _type in (("text", FieldType()), ("number", Number()), ("date", Date()), ("period", Period()),
                     ("check", Check()), ("choice", Choice()), ("serial", Serial())):
    field_types.register(_name, _type)


def field_type(kind: str) -> FieldType:
    return field_types.get(kind) or field_types["text"]
