"""Proofreading a whole document: find mistakes in every block's text and apply fixes (as one undo step)."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.model import Block, Document, TextField
from .checker import Issue, SpellChecker, Suggestion


@dataclass
class Finding:
    block: Block
    field: TextField
    issue: Issue
    quick: list[Suggestion]       # accent fixes: instant

    @property
    def word(self) -> str:
        return self.issue.word

    @property
    def top_accent(self) -> str | None:
        return self.quick[0].text if self.quick else None


def scan(doc: Document, checker: SpellChecker) -> list[Finding]:
    out: list[Finding] = []
    for block in doc.blocks():
        for f in block.text_fields():
            text = f.get()
            for issue in checker.issues(text):
                out.append(Finding(block, f, issue, checker.quick_suggestions(issue.word)))
    return out


def replace(field: TextField, issue: Issue, new: str) -> bool:
    """Swap the word for `new` if the text still has it where it was found. False if the text changed meanwhile."""
    text = field.get()
    if text[issue.start:issue.end] != issue.word:
        return False
    field.set(text[:issue.start] + new + text[issue.end:])
    return True


def fix(findings: list[Finding], replacements: dict[int, str]) -> int:
    """Apply replacements keyed by finding index. Within one field, later words go first so earlier offsets stay valid."""
    done = 0
    order = sorted(replacements, key=lambda i: (id(findings[i].field), -findings[i].issue.start))
    for i in order:
        f = findings[i]
        done += replace(f.field, f.issue, replacements[i])
    return done


def fix_all_accents(findings: list[Finding]) -> int:
    """Every misspelling that has an accent fix gets its best one."""
    return fix(findings, {i: f.top_accent for i, f in enumerate(findings) if f.top_accent})
