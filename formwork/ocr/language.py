"""Which language to read a page in.

The user picks: "auto" (read once with every switched-on language, decide, read again with the winner),
"mixed" (all switched-on languages together, for pages that really mix them) or one language code.
Auto matters because reading with many languages at once mixes up accents (a Romanian "ă" comes out as "ä").
"""

from __future__ import annotations

import re

# Very common short words and letters particular to each language (Tesseract codes).
_HINTS: dict[str, tuple[str, str]] = {
    "ron": ("de în la cu că să pe și şi este sunt din pentru care nu al ale prin sau mai", "ăâîșşțţ"),
    "eng": ("the of and to in is for that on with are this be or by from your not", ""),
    "fra": ("le la les de des et en est pour que qui dans une avec sur pas vous", "éèêàçùœ"),
    "deu": ("der die das und ist nicht mit von für den dem ein eine auf zu sie", "äöüß"),
    "hun": ("az és hogy nem egy van meg vagy is ez a kell által", "őűáéíóöüú"),
    "spa": ("el los las de que y en por para con una del se es no su", "ñ¿¡áéíóú"),
    "ita": ("il di che e la per un una con del della sono non nel alla gli", "àèìòù"),
    "pol": ("i w na z do nie się jest oraz dla przez że od po", "ąęłśźżćńó"),
}
SPELLING = {"ron": "ro_RO", "eng": "en_US", "fra": "fr_FR", "deu": "de_DE", "hun": "hu_HU", "spa": "es_ES",
            "ita": "it_IT", "pol": "pl_PL"}


AUTO, MIXED = "auto", "mixed"


def plan(mode: str, enabled: str) -> tuple[str, bool]:
    """(languages to read with, whether to narrow down after a first read) for the user's choice."""
    if mode == MIXED:
        return enabled, False
    if mode and mode != AUTO:
        return mode, False
    return enabled, True


def narrowed(found: str, allowed: list[str]) -> str:
    """The detected language, plus English when it is switched on (forms often carry a few English words)."""
    return "+".join(dict.fromkeys([found, *(["eng"] if "eng" in allowed else [])]))


def detect(texts: list[str], allowed: list[str]) -> str | None:
    """The best matching code among `allowed`, or None when the text doesn't say."""
    words = [w for t in texts for w in re.findall(r"[^\W\d_]+", t.lower())]
    scores: dict[str, float] = {}
    for code in allowed:
        if code not in _HINTS:
            continue
        common, letters = _HINTS[code]
        known = set(common.split())
        scores[code] = sum(w in known for w in words) + 0.25 * sum(ch in letters for w in words for ch in w)
    best = max(scores, key=scores.get, default=None)
    return best if best is not None and scores[best] >= 3 else None
