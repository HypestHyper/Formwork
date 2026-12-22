"""Spell checking with downloadable Hunspell dictionaries. GTK-free; depends on core only."""

from .checker import Issue, SpellChecker, Suggestion
from .hunspell import Dictionary
from .store import DictEntry, SpellingError

__all__ = ["Dictionary", "DictEntry", "Issue", "SpellChecker", "SpellingError", "Suggestion"]
