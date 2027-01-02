"""What the checks need to know about the project."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

from mimufs.core import period
from mimufs.core.period import Period
from mimufs.core.specs.models import CoverageRule, MimufReportSpec, MonthCoverageSlots, YearSlots


def norm_text(value: str) -> str:
    """Compare names the way a person would: case, accents and spacing don't matter."""
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value).strip().casefold()


@dataclass(frozen=True)
class ProjectCtx:
    unit: str  # the main unit, exactly as in MIM@UF ("Unidade Funcional")
    doctor: str  # the project's author (e.g. the interno); may be empty
    periods: tuple[Period, ...]  # sorted, non-overlapping date ranges (core.period)
    #: médicos orientadores as in MIM@UF ("NOME: M 00000"), the main one first (PRD §6.2)
    orientadores: tuple[str, ...] = ()
    #: up to 2 more units: each needs its own extractions (slot keys ``<key>@<unit>``)
    other_units: tuple[str, ...] = ()
    #: 01 Projeto › Definições avançadas: report code -> its months tolerance (else the spec's)
    coverage: tuple[tuple[str, CoverageRule], ...] = ()

    def coverage_rule(self, spec: MimufReportSpec) -> CoverageRule:
        """How far the report's months may sit from the period, for this project."""
        if not isinstance(spec.slots, MonthCoverageSlots | YearSlots):
            return CoverageRule()
        own = dict(self.coverage).get(spec.code) if spec.slots.adjustable else None
        return own or spec.slots.coverage

    @property
    def units(self) -> tuple[str, ...]:
        return (self.unit, *self.other_units)

    @property
    def multi_unit(self) -> bool:
        return bool(self.other_units)

    def unit_of(self, found: str) -> str | None:
        """The project unit a value names (as the project writes it), or None."""
        return next((u for u in self.units if norm_text(found) == norm_text(u)), None)

    def for_unit(self, unit: str) -> ProjectCtx:
        """The same project seen as single-unit (what per-unit checks run on)."""
        return replace(self, unit=unit, other_units=())

    @property
    def orientador(self) -> str:
        """The main médico orientador ("" when not set yet)."""
        return self.orientadores[0] if self.orientadores else ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "periods", period.normalise(self.periods))

    @property
    def years(self) -> list[int]:
        """Calendar years the periods touch (1 or 2)."""
        return period.years(self.periods)

    @property
    def months(self) -> list[str]:
        """Every month (YYYY-MM) the periods touch: what "all months" reports must cover."""
        return period.months(self.periods)

    @property
    def span(self) -> list[str]:
        """Every month from the first start to the last end, interruptions included."""
        return period.span_months(self.periods)

    def anchor(self, which: str) -> str:
        """``start`` → the first period's start month; ``end`` → the last period's end month."""
        day = self.periods[0].start if which == "start" else self.periods[-1].end
        return period.month_key(day)

    @property
    def period_text(self) -> str:
        return period.text(self.periods)

    def same_unit(self, found: str) -> bool:
        """One of the project's units."""
        return self.unit_of(found) is not None

    def is_project_doctor(self, found: str) -> bool:
        """A doctor page of the project: any orientador, or the author."""
        return any(same_doctor(found, name) for name in (*self.orientadores, self.doctor))

    def is_orientador(self, found: str) -> bool:
        """The main orientador (S05)."""
        return same_doctor(found, self.orientador)


#: the professional number after a doctor's name: "NOME: M 00001" or "NOME M:00001"
_DOCTOR_NUMBER_RE = re.compile(r"[\s:]*\bm\s*:?\s*(\d+)\s*$")


def doctor_key(value: str) -> tuple[str, str]:
    """(name, number) of a doctor as MIM@UF writes it, case and accents folded. MIM@UF uses
    both «NOME: M 00001» and «NOME M:00001»; the number is "" when there is none."""
    text = norm_text(value)
    match = _DOCTOR_NUMBER_RE.search(text)
    if match is None:
        return text.split(":")[0].strip(), ""
    return text[: match.start()].strip(" :"), match[1]


def same_doctor(found: str, name: str) -> bool:
    """The same doctor: the same name, and the same number when both have one
    ("NOME MEDICO: M 00001" = "NOME MEDICO M:00001" = "Nome Medico")."""
    if not name.strip() or not found.strip():
        return False
    (a, n), (b, m) = doctor_key(found), doctor_key(name)
    return a == b and (not n or not m or n == m)
