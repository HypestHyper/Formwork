"""A new document from last time's: values move along (this month's reading becomes the old one), what is
to be filled in again is emptied, and dates move forward. Each block type says what that means for it."""

from __future__ import annotations

from .localization import EN, locales
from .formulas import SimpleEngine
from .model import Document, new_id
from .modes import FILLED, ResolveContext
from .periods import Plan, TablePlan, add_months  # noqa: F401


def suggest(doc: Document) -> Plan:
    plan = Plan()
    for block in doc.blocks():
        block.suggest_rollover(plan)
    return plan


def roll_over(doc: Document, plan: Plan, title: str = "") -> Document:
    new = Document.from_dict(doc.to_dict())
    new.id = new_id()
    new.title = title or f"{doc.title} (next)"
    new.meta.pop("imported_from_scan", None)
    # what is written by hand each time
    new.pictures = [p for p in new.pictures if not p["filled_only"]]
    context = ResolveContext(FILLED, locale=locales.get(new.locale) or EN, engine=SimpleEngine())
    for block in new.blocks():
        block.roll_over(plan, context)
    return new
