"""Interface language (gettext). No GTK.

Strings are marked `_("...")`; catalogues live in `formwork/locale/<code>/LC_MESSAGES/formwork.mo`, made from
`po/<code>.po` by `tools/translations.py`. The language is the one chosen in Preferences, or the system's
(LANGUAGE, LC_ALL, LC_MESSAGES, LANG), else English. It is read once, when this module is first imported:
a change in Preferences applies after a restart.
"""

from __future__ import annotations

import gettext
from pathlib import Path

DOMAIN = "formwork"
LOCALE_DIR = Path(__file__).parent / "locale"
LANGUAGES = {"en": "English", "ro": "Română", "fr": "Français", "de": "Deutsch", "es": "Español"}

_catalog: gettext.NullTranslations = gettext.NullTranslations()
language = "en"


def setup(choice: str = "") -> str:
    """Load the catalogue for `choice` ("" = the system's language); returns the language in use."""
    global _catalog, language
    _catalog = gettext.translation(DOMAIN, LOCALE_DIR, languages=[choice] if choice else None, fallback=True)
    language = (_catalog.info().get("language") or "en").split("_")[0]
    return language


def _(text: str) -> str:
    return _catalog.gettext(text)


def ngettext(singular: str, plural: str, n: int) -> str:
    return _catalog.ngettext(singular, plural, n)


def _load() -> None:
    try:
        from .settings import Settings
        choice = Settings.load().ui_language
    except Exception:  # (a broken settings file must not stop the app from starting)
        choice = ""
    setup(choice if choice in LANGUAGES else "")


_load()
