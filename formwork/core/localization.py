"""Locale data for formulas and number formatting.

Formulas are stored canonically (English function names, ',' separators, '.' decimals).
A Locale only affects what the user types and sees.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .registry import Registry


@dataclass(frozen=True)
class Locale:
    code: str
    decimal: str = "."
    thousands: str = ","
    arg_sep: str = ","
    date_format: str = "%Y-%m-%d"
    # canonical function name -> localized name
    functions: dict[str, str] = field(default_factory=dict)
    true_word: str = "TRUE"
    false_word: str = "FALSE"
    total_label: str = "TOTAL"
    period_sep: str = "–"

    def local_function(self, canonical: str) -> str:
        return self.functions.get(canonical, canonical)

    def canonical_function(self, local: str) -> str:
        up = _plain(local.upper())  # DACĂ typed with its accent is DACA
        for canon, loc in self.functions.items():
            if _plain(loc.upper()) == up:
                return canon
        return local.upper()


def _plain(name: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch))


locales: Registry[Locale] = Registry("locale")

EN = locales.register("en", Locale("en"))
RO = locales.register(
    "ro",
    Locale(
        "ro",
        decimal=",",
        thousands=".",
        arg_sep=";",
        date_format="%d.%m.%Y",
        functions={
            "SUM": "SUMA",
            "AVERAGE": "MEDIA",
            "MIN": "MIN",
            "MAX": "MAX",
            "COUNT": "NUMARA",
            "COUNTA": "NUMARAA",
            "IF": "DACA",
            "IFERROR": "DACAEROARE",
            "ROUND": "ROTUNJESTE",
            "ABS": "ABS",
            "AND": "SI",
            "OR": "SAU",
            "NOT": "NU",
        },
        true_word="ADEVARAT",
        false_word="FALS",
    ),
)


def format_number(value: Decimal, loc: Locale = EN, decimals: int | None = None) -> str:
    """Format a Decimal for display. decimals=None keeps significant digits only."""
    if value.is_finite() and abs(value.adjusted()) > 20:
        # Astronomically large/small: scientific form, so a typo can't produce a million-digit string.
        return f"{value.normalize():E}".replace(".", loc.decimal)
    try:
        if decimals is not None:
            value = value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)  # as ROUND() does
            text = f"{value:.{decimals}f}"
        else:
            text = format(value.normalize(), "f") if value != 0 else "0"
    except InvalidOperation:  # more digits than Decimal's precision allows: show it compactly
        return f"{value:E}".replace(".", loc.decimal)
    if text.startswith("-") and not text.strip("-0.,"):
        text = text[1:]  # no "-0.00"
    if "." in text:
        whole, frac = text.split(".")
    else:
        whole, frac = text, ""
    return whole + (loc.decimal + frac if frac else "")


def parse_number(text: str, loc: Locale = EN) -> Decimal | None:
    """Parse user-typed number in the given locale; None if not a number."""
    t = text.strip().replace(" ", "")
    if not t:
        return None
    if loc.thousands and loc.thousands != loc.decimal:
        t = t.replace(loc.thousands, "")
    if loc.decimal != ".":
        t = t.replace(loc.decimal, ".")
    try:
        d = Decimal(t)
    except Exception:
        return None
    return d if d.is_finite() else None
