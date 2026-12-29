"""Validation result types (TECH_SPECS §7, PRD §6.1).

A status is ordered by how bad it is, so the status of anything made of parts is the worst
status among its parts (``max``): file → slot → report → step.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class Status(IntEnum):
    PENDING = 0  # ⚪ not started (nothing imported)
    SKIPPED = 1  # ⚪ dashed: optional report the user skipped
    VALID = 2  # 🟢
    WARNING = 3  # 🟠 usable after explicit acknowledgement
    ERROR = 4  # 🔴 must be fixed (or the file removed)


#: Warnings that only say an extraction (a month, a slot, an ICPC set) is missing. They show
#: as 🟠 but don't need "Continuar mesmo assim" (decided 2026-12-12).
MISSING_RULES = frozenset(
    {
        "S01.missing_slots",
        "S01.missing_months",
        "S01.missing_months_previous",
        "S02.missing_set",
        "S02.missing",
    }
)


#: Warnings about a choice that may restrict the data but is often made on purpose (e.g. a
#: «Enfermeiro de Família» page left on one nurse): 🟠, never blocking (Diogo, 2026-12-29).
NOTICE_RULES = frozenset({"V13.pages_tolerated", "V06.value_tolerated"})


@dataclass(frozen=True)
class Issue:
    """One problem: what is wrong (message), where (location) and how to fix it (fix_hint)."""

    check_id: str  # "V05", "S01"
    severity: Status  # WARNING or ERROR
    message: str  # PT-PT
    location: str | None = None  # "ficheiro.xls · Páginas"
    fix_hint: str | None = None  # PT-PT, actionable
    file_id: int | None = None  # the stored file it belongs to (None: report-level)
    rule: str = ""  # the message template, e.g. "S01.missing_slots" ("" in old projects)

    @property
    def missing(self) -> bool:
        """An extraction is missing: a warning that never blocks the next phase (PRD §6.1)."""
        return self.rule in MISSING_RULES

    @property
    def notice(self) -> bool:
        """A warning shown for information only: it never blocks the next phase."""
        return self.rule in NOTICE_RULES

    @property
    def blocks(self) -> bool:
        """Must be fixed or acknowledged («Continuar mesmo assim») before phase 03."""
        return not (self.missing or self.notice)

    def __post_init__(self) -> None:
        if self.severity not in (Status.WARNING, Status.ERROR):
            raise ValueError("an issue is a warning or an error")


def worst(statuses: Iterable[Status], default: Status = Status.VALID) -> Status:
    return max(statuses, default=default)


def status_of(issues: Iterable[Issue]) -> Status:
    return worst((i.severity for i in issues), Status.VALID)


@dataclass
class ValidationResult:
    status: Status
    issues: list[Issue]
    info: dict[str, Any] = field(default_factory=dict)
