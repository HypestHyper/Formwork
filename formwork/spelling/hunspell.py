"""A small reader for Hunspell dictionaries (.aff + .dic): enough to check words and suggest fixes.

Supported: prefix/suffix rules with conditions, continuation flags (two levels), cross products, the usual flag
encodings (char, UTF-8, long, num), ICONV, REP, TRY, NEEDAFFIX, FORBIDDENWORD, ONLYINCOMPOUND, KEEPCASE-agnostic
case handling. Not supported: compounding (so languages that rely on it, like German, aren't offered).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_DEPTH = 2


@dataclass(frozen=True)
class Rule:
    flag: str
    strip: str
    add: str
    cond: "re.Pattern[str] | None"
    cross: bool
    cont: frozenset[str]


@dataclass
class Dictionary:
    stems: dict[str, frozenset[str]] = field(default_factory=dict)
    suffixes: dict[str, list[Rule]] = field(default_factory=dict)   # keyed by the last character of `add` ("" = none)
    prefixes: dict[str, list[Rule]] = field(default_factory=dict)   # keyed by the first character of `add`
    try_chars: str = ""
    rep: list[tuple[str, str]] = field(default_factory=list)
    iconv: list[tuple[str, str]] = field(default_factory=list)
    needaffix: str | None = None
    forbidden: str | None = None
    onlyincompound: str | None = None
    flag_mode: str = "char"

    # ------------------------------------------------------------ loading
    @classmethod
    def parse(cls, aff: str, dic: str) -> "Dictionary":
        d = cls()
        header: dict[tuple[str, str], bool] = {}
        for raw in aff.splitlines():
            line = raw.split("#", 1)[0].strip() if not raw.lstrip().startswith(("PFX", "SFX")) else raw.strip()
            if not line:
                continue
            parts = line.split()
            key = parts[0]
            if key == "FLAG" and len(parts) > 1:
                d.flag_mode = {"long": "long", "num": "num"}.get(parts[1], "char")
            elif key == "TRY" and len(parts) > 1:
                d.try_chars = parts[1]
            elif key == "REP" and len(parts) == 3:
                d.rep.append((parts[1], parts[2].replace("_", " ")))
            elif key == "ICONV" and len(parts) == 3:
                d.iconv.append((parts[1], parts[2]))
            elif key == "NEEDAFFIX" and len(parts) > 1:
                d.needaffix = parts[1]
            elif key == "FORBIDDENWORD" and len(parts) > 1:
                d.forbidden = parts[1]
            elif key == "ONLYINCOMPOUND" and len(parts) > 1:
                d.onlyincompound = parts[1]
            elif key in ("PFX", "SFX") and len(parts) >= 4:
                if parts[2] in ("Y", "N") and parts[3].isdigit() and len(parts) == 4:
                    header[(key, parts[1])] = parts[2] == "Y"   # "SFX A Y 12"
                    continue
                cross = header.get((key, parts[1]), False)
                strip = "" if parts[2] == "0" else parts[2]
                add_raw = parts[3]
                add, _, cont = add_raw.partition("/")
                add = "" if add == "0" else add
                cond_src = parts[4] if len(parts) > 4 else "."
                try:
                    cond = None if cond_src == "." else re.compile(cond_src + "$" if key == "SFX" else "^" + cond_src)
                except re.error:
                    continue
                rule = Rule(parts[1], strip, add, cond, cross, frozenset(d._flags(cont)))
                if key == "SFX":
                    d.suffixes.setdefault(add[-1:] if add else "", []).append(rule)
                else:
                    d.prefixes.setdefault(add[:1], []).append(rule)
        lines = dic.splitlines()
        for raw in lines[1:] if lines and lines[0].strip().isdigit() else lines:
            raw = raw.split("\t", 1)[0].strip()
            if not raw or raw.startswith("#"):
                continue
            word, _, flags = raw.partition("/")
            word = word.replace("\\/", "/")
            fl = frozenset(d._flags(flags.split(" ", 1)[0])) if flags else frozenset()
            old = d.stems.get(word)
            d.stems[word] = fl if old is None else old | fl
        return d

    def _flags(self, s: str) -> list[str]:
        if not s:
            return []
        if self.flag_mode == "long":
            return [s[i:i + 2] for i in range(0, len(s) - 1, 2)]
        if self.flag_mode == "num":
            return [f for f in s.split(",") if f]
        return list(s)

    # ------------------------------------------------------------ checking
    def check(self, word: str) -> bool:
        """Is `word` spelled correctly? Handles capitalization the way Hunspell does."""
        w = word
        for a, b in self.iconv:
            w = w.replace(a, b)
        if not any(c.isalpha() for c in w) or any(c.isdigit() for c in w):
            return True
        if w.islower():
            return self._word(w)
        if w.isupper() and len(w) > 1:
            return self._word(w) or self._word(w.lower()) or self._word(w.capitalize())
        if w[0].isupper() and w[1:].islower():
            return self._word(w) or self._word(w.lower())
        return self._word(w)

    def _word(self, w: str) -> bool:
        f = self.stems.get(w)
        if f is not None and self.forbidden and self.forbidden in f:
            return False
        return self._core(w, frozenset(), frozenset(), 0, True)

    def _core(self, w: str, outer: frozenset[str], pref: frozenset[str], depth: int, allow_prefix: bool) -> bool:
        """Is `w` a stem, or derived from one, that can take the affixes already peeled off?

        `outer`: flags of suffix rules peeled off after this form, which it must allow (as a stem flag, or as the
        continuation flags of the rule that made it). `pref`: flags of a prefix peeled off; the same stem takes the
        prefix and the suffix when both rules are cross-product ("Y")."""
        flags = self.stems.get(w)
        if flags is not None and (outer | pref) <= flags:
            if outer or pref or not any(x is not None and x in flags for x in (self.needaffix, self.onlyincompound)):
                return True
        if depth >= MAX_DEPTH:
            return False
        for r in ([*self.suffixes.get(w[-1:], []), *self.suffixes.get("", [])] if w else []):
            if r.add and not w.endswith(r.add):
                continue
            if any(f not in r.cont for f in outer):
                continue
            carried = frozenset(p for p in pref if p not in r.cont)
            if carried and not r.cross:
                continue
            x = w[: len(w) - len(r.add)] + r.strip
            if not x or (r.cond is not None and not r.cond.search(x)):
                continue
            if self._core(x, frozenset({r.flag}), carried, depth + 1, False):
                return True
        if allow_prefix and not outer and not pref:
            for r in [*self.prefixes.get(w[:1], []), *self.prefixes.get("", [])]:
                if r.add and not w.startswith(r.add):
                    continue
                x = r.strip + w[len(r.add):]
                if not x or (r.cond is not None and not r.cond.search(x)):
                    continue
                if self._core(x, frozenset(), frozenset({r.flag}), depth + 1, False):
                    return True
        return False

    # ------------------------------------------------------------ suggesting
    def edits(self, word: str, limit: int = 12) -> list[str]:
        """Words one edit away that are valid (insert, delete, replace, swap) plus REP-table fixes. Stops at `limit`."""
        letters = self.try_chars or "abcdefghijklmnopqrstuvwxyz"
        seen: set[str] = set()
        out: list[str] = []

        def consider(c: str) -> None:
            if c and c not in seen and c != word and len(out) < limit:
                seen.add(c)
                if self.check(c):
                    out.append(c)

        for a, b in self.rep:
            i = word.find(a)
            while i != -1:
                consider(word[:i] + b + word[i + len(a):])
                i = word.find(a, i + 1)
        n = len(word)
        for i in range(n + 1):
            if len(out) >= limit:
                break
            if i < n:
                consider(word[:i] + word[i + 1:])
            if i < n - 1:
                consider(word[:i] + word[i + 1] + word[i] + word[i + 2:])
            for c in letters:
                if i < n:
                    consider(word[:i] + c + word[i + 1:])
                consider(word[:i] + c + word[i:])
        return out
