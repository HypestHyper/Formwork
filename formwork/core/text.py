"""Marks text the interface shows: `N_("Ring binder")` changes nothing here (core knows no languages); the
interface translates it where it is shown, and `tools/translations.py` collects it for the translators."""


def N_(text: str) -> str:
    return text
