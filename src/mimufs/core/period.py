"""The project period: one or more date ranges, to the day (PRD §6.2).

A project normally covers one range (e.g. the previous calendar year). Extra ranges model an
interruption, e.g. ``01/01/2024–30/06/2024`` + ``01/09/2024–31/12/2024`` for a doctor's leave in
July and August. MIM@UF exports whole months, so validation works with the months the ranges
touch; filtering events to the exact days happens at aggregation (M2).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

MAX_YEARS = 2  # calendar years a project may touch (PRD §6.2)


class PeriodError(ValueError):
    """Invalid project period. ``str(exc)`` is PT-PT and safe to show."""


def month_key(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def _months_between(start: date, end: date) -> list[str]:
    months = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f"{year}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


@dataclass(frozen=True, order=True)
class Period:
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise PeriodError("A data de fim é anterior à data de início.")

    @classmethod
    def year(cls, year: int) -> Period:
        return cls(date(year, 1, 1), date(year, 12, 31))

    @property
    def is_calendar_year(self) -> bool:
        return (self.start.month, self.start.day, self.end.month, self.end.day) == (1, 1, 12, 31)

    def months(self) -> list[str]:
        """Every month (YYYY-MM) the range touches, even partly."""
        return _months_between(self.start, self.end)

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end

    def text(self) -> str:
        return f"{self.start:%d/%m/%Y}–{self.end:%d/%m/%Y}"


def normalise(periods: Iterable[Period]) -> tuple[Period, ...]:
    """Sorted, non-overlapping, within MAX_YEARS calendar years; raises PeriodError."""
    ordered = tuple(sorted(periods))
    if not ordered:
        raise PeriodError("Indique pelo menos um período.")
    for a, b in pairwise(ordered):
        if b.start <= a.end:
            raise PeriodError("Os períodos não se podem sobrepor.")
    years = {y for p in ordered for y in range(p.start.year, p.end.year + 1)}
    if len(years) > MAX_YEARS:
        raise PeriodError(f"O projeto pode abranger no máximo {MAX_YEARS} anos civis.")
    return ordered


def months(periods: Sequence[Period]) -> list[str]:
    return sorted({m for p in periods for m in p.months()})


def years(periods: Sequence[Period]) -> list[int]:
    return sorted({y for p in periods for y in range(p.start.year, p.end.year + 1)})


def span_months(periods: Sequence[Period]) -> list[str]:
    """Every month from the first period's start to the last period's end (gaps included)."""
    return _months_between(periods[0].start, periods[-1].end)


def text(periods: Sequence[Period]) -> str:
    """``2024``, ``2023–2024`` for whole calendar years; else the ranges joined by `` + ``."""
    if all(p.is_calendar_year for p in periods):
        ys = years(periods)
        contiguous = ys == list(range(ys[0], ys[-1] + 1)) and len(periods) == len(ys)
        if contiguous:
            return str(ys[0]) if len(ys) == 1 else f"{ys[0]}–{ys[-1]}"
    return " + ".join(p.text() for p in periods)


def name_part(periods: Sequence[Period]) -> str:
    """For folder names: ``2024`` or ``2023-2024`` (the calendar years touched)."""
    ys = years(periods)
    return str(ys[0]) if len(ys) == 1 else f"{ys[0]}-{ys[-1]}"


def previous_year(today: date | None = None) -> tuple[Period, ...]:
    """The default project period: the whole previous calendar year."""
    return (Period.year((today or date.today()).year - 1),)


def next_period_after(periods: Sequence[Period]) -> Period:
    """A month right after the last range ends."""
    start = periods[-1].end + timedelta(days=1)
    return Period(start, start + timedelta(days=30))


def with_interruption(periods: Sequence[Period]) -> tuple[Period, ...]:
    """ "+ Acrescentar período (interrupção)": split the last range around a one-month gap in its
    middle (01/01–31/12 → 01/01–15/06 + 16/07–31/12); the user then adjusts the dates. Ranges
    too short to split get a new month after them instead."""
    *before, last = periods
    days = (last.end - last.start).days
    if days < 60:
        return (*periods, next_period_after(periods))
    middle = last.start + timedelta(days=days // 2)
    first = Period(last.start, middle - timedelta(days=15))
    second = Period(middle + timedelta(days=16), last.end)
    return (*before, first, second)


def to_json(periods: Sequence[Period]) -> str:
    return json.dumps([[p.start.isoformat(), p.end.isoformat()] for p in periods])


def from_json(text_: str) -> tuple[Period, ...]:
    return tuple(Period(date.fromisoformat(a), date.fromisoformat(b)) for a, b in json.loads(text_))
