"""What carrying a document over to next time needs: the plan, and moving dates forward."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date


@dataclass
class TablePlan:
    carry: dict[int, int] = field(default_factory=dict)  # from column -> to column
    clear: set[int] = field(default_factory=set)


@dataclass
class Plan:
    tables: dict[str, TablePlan] = field(default_factory=dict)  # block id
    months: int = 1                                             # how far dates move
    clear_fields: set[str] = field(default_factory=set)         # block ids


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year += day.year
    last = calendar.monthrange(year, month + 1)[1]
    # the end of a month stays the end of a month
    return date(year, month + 1, last if day.day == calendar.monthrange(day.year, day.month)[1] else min(day.day, last))


def moved(value: str | None, months: int) -> str | None:
    if not value or not months:
        return value
    try:
        return add_months(date.fromisoformat(value), months).isoformat()
    except (ValueError, OverflowError):
        return value
