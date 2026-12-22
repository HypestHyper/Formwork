"""Find misspelled words in text and suggest corrections, with missing accents handled first."""

from __future__ import annotations

import itertools
import re
import unicodedata
from dataclasses import dataclass

from .hunspell import Dictionary

WORD = re.compile(r"[^\W\d_]+(?:['’ʼ-][^\W\d_]+)*", re.UNICODE)
SKIP = re.compile(r"https?://\S+|www\.\S+|\S+@\S+|\S*\d\S*")  # URLs, e-mail addresses, anything with a digit
LEGACY = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})   # Romanian cedilla -> comma below
EXTRA_BASE = {"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ħ": "h", "ı": "i", "ð": "d", "þ": "t"}
MAX_VARIANT_CHECKS = 600


@dataclass(frozen=True)
class Issue:
    start: int
    end: int
    word: str


@dataclass(frozen=True)
class Suggestion:
    text: str
    kind: str   # "accent": the same word with its accents/diacritics fixed; "typo": a nearby word


def base_letter(ch: str) -> str:
    """The plain letter an accented one stands for ("ș" -> "s", "ł" -> "l")."""
    if ch in EXTRA_BASE:
        return EXTRA_BASE[ch]
    d = unicodedata.normalize("NFD", ch)
    return d[0] if d and d[0].isascii() and d[0].isalpha() else ch


def fold(word: str) -> str:
    return "".join(base_letter(c) for c in word.casefold())


def match_case(model: str, word: str) -> str:
    if model.isupper() and len(model) > 1:
        return word.upper()
    if model[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


class SpellChecker:
    def __init__(self, dictionary: Dictionary, user_words: set[str] | None = None) -> None:
        self.dic = dictionary
        self.user = {w.casefold() for w in (user_words or ())}
        self.ignored: set[str] = set()
        self._ok: dict[str, bool] = {}
        self._sugg: dict[str, list[Suggestion]] = {}
        self._accents: dict[str, list[str]] | None = None

    # ------------------------------------------------------------ checking
    def correct(self, token: str) -> bool:
        low = token.casefold()
        if low in self.user or low in self.ignored:
            return True
        hit = self._ok.get(token)
        if hit is None:
            hit = self._check(token)
            self._ok[token] = hit
        return hit

    def _check(self, token: str) -> bool:
        if self.dic.check(token):
            return True
        if "-" in token or "’" in token or "'" in token:
            parts = re.split(r"[-]", token)
            if len(parts) > 1 and all(len(p) < 2 or self.dic.check(p) for p in parts):
                return True
            if "’" in token and self.dic.check(token.replace("’", "'")):
                return True
        return False

    def issues(self, text: str) -> list[Issue]:
        skip = [(m.start(), m.end()) for m in SKIP.finditer(text)]
        out = []
        for m in WORD.finditer(text):
            w = m.group()
            if len(w) < 2 or any(a <= m.start() < b for a, b in skip):
                continue
            if not self.correct(w):
                out.append(Issue(m.start(), m.end(), w))
        return out

    # ------------------------------------------------------------ suggesting
    def _alphabet(self) -> dict[str, list[str]]:
        """plain letter -> accented letters this dictionary actually uses (found in its own words)."""
        if self._accents is None:
            seen: set[str] = set()
            for w in self.dic.stems:
                seen.update(c for c in w if not c.isascii() and c.isalpha())
            acc: dict[str, list[str]] = {}
            for c in sorted(seen):
                b = base_letter(c)
                if b != c and len(b) == 1:
                    acc.setdefault(b, []).append(c)
            self._accents = acc
        return self._accents

    def accent_variants(self, word: str) -> list[str]:
        """Valid words that differ from `word` only by accents, fewest changes first."""
        acc = self._alphabet()
        low = word.casefold().translate(LEGACY)
        spots = [i for i, c in enumerate(low) if c in acc or any(c in v for v in acc.values())]
        found: list[tuple[int, str]] = []
        checked = 0
        for n in range(0, min(len(spots), 6) + 1):
            for combo in itertools.combinations(spots, n):
                options = [[low[i], *acc.get(base_letter(low[i]), [])] if low[i] in acc or base_letter(low[i]) != low[i] else acc.get(low[i], [])
                           for i in combo]
                options = [[o for o in dict.fromkeys(opts) if o != low[i] or n == 0] for opts, i in zip(options, combo)]
                for pick in itertools.product(*options) if combo else [()]:
                    cand = list(low)
                    for i, ch in zip(combo, pick):
                        cand[i] = ch
                    s = "".join(cand)
                    checked += 1
                    if checked > MAX_VARIANT_CHECKS:
                        return [match_case(word, s) for _, s in sorted(found)]
                    if s != word.casefold() and fold(s) == fold(word) and self.dic.check(match_case(word, s)):
                        found.append((n, s))
        return [match_case(word, s) for _, s in sorted(dict.fromkeys(found))]

    def quick_suggestions(self, word: str) -> list[Suggestion]:
        """Accent fixes only: fast enough to show for every misspelling at once."""
        out: list[Suggestion] = []
        legacy = word.translate(LEGACY)
        if legacy != word and self.dic.check(legacy):
            out.append(Suggestion(legacy, "accent"))
        out += [Suggestion(s, "accent") for s in self.accent_variants(word) if s != legacy]
        return out

    def suggestions(self, word: str, limit: int = 6) -> list[Suggestion]:
        got = self._sugg.get(word)
        if got is not None:
            return got[:limit]
        out: list[Suggestion] = []
        seen: set[str] = set()

        def add(text: str, kind: str) -> None:
            if text not in seen and text != word:
                seen.add(text)
                out.append(Suggestion(text, kind))

        for s in self.quick_suggestions(word):
            add(s.text, "accent")
        for s in self.dic.edits(word.casefold()):
            add(match_case(word, s), "accent" if fold(s) == fold(word) else "typo")
        for s in self.dic.edits(word) if word != word.casefold() else []:
            add(s, "typo")
        out.sort(key=lambda s: s.kind != "accent")  # stable: accent fixes first
        self._sugg[word] = out
        return out[:limit]

    def add_word(self, word: str) -> None:
        self.user.add(word.casefold())

    def ignore(self, word: str) -> None:
        self.ignored.add(word.casefold())

    def possible_missing_accents(self, text: str) -> list[tuple[Issue, str]]:
        """Correct words that also have a *different* correct accented form ("si" / "și"). Only hints."""
        out = []
        for m in WORD.finditer(text):
            w = m.group()
            if len(w) >= 2 and self.correct(w) and w.isascii():
                alt = [s for s in self.accent_variants(w) if s != w]
                if alt:
                    out.append((Issue(m.start(), m.end(), w), alt[0]))
        return out
