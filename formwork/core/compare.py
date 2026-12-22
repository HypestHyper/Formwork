"""Compare the text of two documents page by page (what was added, removed, kept)."""
from __future__ import annotations

import difflib


def compare_pages(old: list[str], new: list[str]) -> list[dict]:
    """One entry per page pair: {"page": n (1-based), "lines": [(op, text)]} where op is " " kept, "-" only in the
    old file, "+" only in the new one. Lines are compared with spacing evened out; unchanged pages have no lines."""
    out = []
    for n in range(max(len(old), len(new))):
        a = _lines(old[n] if n < len(old) else "")
        b = _lines(new[n] if n < len(new) else "")
        if a == b:
            out.append({"page": n + 1, "lines": [], "same": True})
            continue
        lines: list[tuple[str, str]] = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if tag == "equal":
                lines += [(" ", t) for t in a[i1:i2]]
            else:
                lines += [("-", t) for t in a[i1:i2]] + [("+", t) for t in b[j1:j2]]
        out.append({"page": n + 1, "lines": lines, "same": False})
    return out


def _lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]
