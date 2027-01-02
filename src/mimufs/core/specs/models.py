"""Pydantic models for the report specs (TECH_SPECS §6).

The YAML files in ``core/specs/reports/`` are the source of truth for what each MIM@UF export
(or the SClínico appointments list) looks like. These models validate them at start-up and in CI.
Every model forbids unknown keys, so a typo in a spec fails loudly instead of being ignored.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ColumnType = Literal["str", "cat", "int", "float", "date", "ignore"]
Role = Literal[
    "sns", "nop", "doctor", "unit", "icpc", "medication", "exam", "indicator", "prescriber",
    "period",
]  # fmt: skip
Level = Literal["patient", "patient_event", "doctor", "unit", "family"]
Anchor = Literal["start", "end"]
#: Which months of the project period a slot kind needs: "all" months the periods touch, or
#: anchors: "start" = the first period's start month, "end" = the last period's end month.
MonthSpec = Literal["all"] | tuple[Anchor, ...]

MIMUF_CODE_RE = re.compile(r"^P\d{2}(?:\.\d{2}){0,2}\.[LR]\d{2}$")
SCLINICO_CODE_RE = re.compile(r"^SCLINICO\.[a-z_]+$")
SLOT_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: Placeholders allowed in instructions and ``filter_expect`` values.
#: {ano}: the calendar year(s); {inicio}/{fim}: the first and last month (YYYY-MM);
#: {periodo}: the project period as text; {unidade}: the unit.
PLACEHOLDERS = ("{ano}", "{inicio}", "{fim}", "{periodo}", "{unidade}")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _normalise_cell(value: str) -> str:
    """Whitespace-normalise a header cell the way the specs were generated."""
    return re.sub(r"\s+", " ", value).strip()


class Column(_Model):
    """One column of a MIM@UF export, matched by position."""

    at: int = Field(ge=0, description="0-based column index in the file")
    header: str = Field(description="Exact header text in the file; '' = untitled cell")
    name: str = Field(min_length=1, description="Canonical column name")
    type: ColumnType
    role: Role | None = None
    required: bool = False
    #: may be absent (no V07 error): MIM@UF moved some columns to «Páginas» (2026 headers)
    optional: bool = False
    pii: bool = False
    drop: bool = Field(False, description="Removed at import, never stored (data minimisation)")
    export_default: bool = True
    row2: bool = Field(False, description="The header text lives in the second header row")
    match: Literal["exact", "startswith"] = "exact"
    aliases: tuple[str, ...] = Field((), description="Other header texts accepted (exact)")
    parse: Literal["decimal_pt"] | None = None

    def matches(self, cell: str) -> bool:
        """Whether a (whitespace-normalised) header cell matches this column."""
        got = _normalise_cell(cell)
        if got in self.aliases:
            return True
        if self.match == "startswith":
            return got.startswith(self.header)
        return got == self.header


class Header(_Model):
    rows: Literal[1, 2] = 1
    columns: tuple[Column, ...] = Field(min_length=1)
    note: str | None = None

    @field_validator("columns")
    @classmethod
    def _sorted_unique(cls, columns: tuple[Column, ...]) -> tuple[Column, ...]:
        positions = [c.at for c in columns]
        if len(set(positions)) != len(positions):
            raise ValueError(f"duplicate column positions: {positions}")
        names = [c.name for c in columns]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate column names: {names}")
        return tuple(sorted(columns, key=lambda c: c.at))

    @model_validator(mode="after")
    def _row2_needs_two_rows(self) -> Header:
        if self.rows == 1 and any(c.row2 for c in self.columns):
            raise ValueError("'row2' columns need header.rows = 2")
        return self

    @property
    def width(self) -> int:
        return self.columns[-1].at + 1

    def by_role(self, *roles: Role) -> tuple[Column, ...]:
        return tuple(c for c in self.columns if c.role in roles)


# ----------------------------------------------------------------------------------- slots


class _SlotsBase(_Model):
    note: str | None = None


def _check_month_spec(months: MonthSpec) -> MonthSpec:
    if months == "all":
        return months
    if not months:
        raise ValueError("months: 'all' or a non-empty list of 'start'/'end'")
    if len(set(months)) != len(months):
        raise ValueError(f"duplicate months: {months}")
    return tuple(sorted(months, key=("start", "end").index))


class MonthsSlots(_SlotsBase):
    """One file per month (``YYYY-MM`` from the effective ``Mês``): anchors or all months."""

    kind: Literal["months"]
    months: MonthSpec
    #: One file whose Mês may be any month of the project, the anchor preferred: the newest
    #: month is sometimes not published yet (indicators; Diogo, 2026-12-12).
    any_month: bool = False
    #: Two files per month, told apart by this doctor page (also listed in ``doctor_pages``):
    #: the whole unit (``Total``) and the médico orientador's list (P04.R06; Diogo, 2026-12-14)
    scope_page: str | None = None

    _check_months = field_validator("months")(_check_month_spec)

    @model_validator(mode="after")
    def _one_anchor(self) -> MonthsSlots:
        if self.any_month and (self.months == "all" or len(self.months) != 1):
            raise ValueError("any_month needs exactly one anchor month ('start' or 'end')")
        return self


class CoverageRule(_Model):
    """How far a coverage report's months may sit from the period (P06.01.01.L03; Diogo,
    2026-12-29). The spec gives the defaults; each project may change them in 01 Projeto ›
    Definições avançadas (``ProjectInfo.coverage``)."""

    #: Months before the period's start that are accepted: each stands in for the same month a
    #: year later (Nov 2025 for a Nov 2026 not yet published)
    before: int = Field(0, ge=0, le=12)
    #: The period's last months that are not required (the newest months are often not
    #: published yet); they show as optional extractions
    optional_last: int = Field(0, ge=0, le=11)
    #: Months after the period's end that are accepted with a warning (V04.after_period, it can
    #: be acknowledged); each stands in for the same month a year earlier
    after: int = Field(0, ge=0, le=11)
    #: Year reports (``kind: year``) by Mês files: the months of each year of the period that
    #: suffice (0: every month); the rest show as information, not as missing (P05.R01;
    #: Diogo, 2027-01-02)
    min_months: int = Field(0, ge=0, le=12)


class MonthCoverageSlots(_SlotsBase):
    """Files by quarter or month (or one file listing months) that together cover the period."""

    kind: Literal["month_coverage"]
    months: MonthSpec
    display: Literal["months", "quarters"] = "months"
    #: the default tolerances (none: every month of the period, and only those)
    coverage: CoverageRule = Field(default_factory=CoverageRule)
    #: the project may change ``coverage`` in 01 Projeto › Definições avançadas
    adjustable: bool = False

    _check_months = field_validator("months")(_check_month_spec)


class YearSlots(_SlotsBase):
    """One file for the project year (``Ano``), or ``Mês`` files that together cover it, or at
    least ``coverage.min_months`` of its months."""

    kind: Literal["year"]
    #: only ``min_months`` applies to a year report
    coverage: CoverageRule = Field(default_factory=CoverageRule)
    #: the project may change ``coverage`` in 01 Projeto › Definições avançadas
    adjustable: bool = False

    @model_validator(mode="after")
    def _only_min_months(self) -> YearSlots:
        rule = self.coverage
        if rule.before or rule.optional_last or rule.after:
            raise ValueError("a year report's coverage only takes min_months")
        return self


class ValuesSlots(_SlotsBase):
    """One file per value of a filter field (e.g. ``Tipo Dado``); slot id -> regex."""

    kind: Literal["values"]
    key: str = Field(pattern=r"^filter\..+")
    months: MonthSpec
    #: any month of the period fills the anchor month's slots (the newest month is sometimes
    #: not available yet: P10.01.L01; Diogo, 2026-12-14)
    any_month: bool = False
    values: dict[str, str] = Field(min_length=1)
    labels: dict[str, str] = Field(
        default_factory=dict, description="PT-PT tile label per slot id (default: the id)"
    )
    #: slot ids that may be extracted but are not needed (never a missing extraction)
    optional: tuple[str, ...] = ()

    _check_months = field_validator("months")(_check_month_spec)

    @model_validator(mode="after")
    def _any_month_one_anchor(self) -> ValuesSlots:
        if self.any_month and (self.months == "all" or len(self.months) != 1):
            raise ValueError("any_month needs exactly one anchor month ('start' or 'end')")
        return self

    @model_validator(mode="after")
    def _labels_for_known_slots(self) -> ValuesSlots:
        unknown = (set(self.labels) | set(self.optional)) - set(self.values)
        if unknown:
            raise ValueError(f"labels for unknown slot ids: {sorted(unknown)}")
        return self

    def label(self, slot_id: str) -> str:
        return self.labels.get(slot_id, slot_id)

    @field_validator("values")
    @classmethod
    def _valid_patterns(cls, values: dict[str, str]) -> dict[str, str]:
        for slot_id, pattern in values.items():
            if not SLOT_ID_RE.match(slot_id):
                raise ValueError(f"slot id {slot_id!r} must be snake_case")
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"slot {slot_id!r}: invalid regex {pattern!r}: {exc}") from exc
        return values

    @property
    def filter_key(self) -> str:
        return self.key.removeprefix("filter.")

    def match(self, value: str) -> list[str]:
        """Slot ids whose pattern matches ``value`` (normally exactly one)."""
        return [slot for slot, pattern in self.values.items() if re.search(pattern, value)]


class IcpcSetsSlots(_SlotsBase):
    """P04.01.L01: one file per ICPC code set (``core/reference/<sets_file>``)."""

    kind: Literal["icpc_sets"]
    sets_file: str
    months: MonthSpec

    _check_months = field_validator("months")(_check_month_spec)


Slots = Annotated[
    MonthsSlots | MonthCoverageSlots | YearSlots | ValuesSlots | IcpcSetsSlots,
    Field(discriminator="kind"),
]


# ----------------------------------------------------------------------------------- specs


class _SpecBase(_Model):
    code: str
    title: str = Field(min_length=1)
    short_title: str | None = Field(None, description="PT-PT label in the navigation")
    group: str = Field(min_length=1, description="Section of the report checklist (PT-PT)")
    level: Level
    required: bool
    enabled: bool = Field(True, description="False: hidden from projects for now")
    purpose: str = Field(min_length=1, description="PT-PT, one line")
    instructions: tuple[str, ...] = Field(min_length=1, description="PT-PT steps")
    slots: Slots

    @property
    def nav_title(self) -> str:
        return self.short_title or self.title

    def render_instructions(
        self,
        *,
        ano: int | str,
        unidade: str,
        inicio: str = "",
        fim: str = "",
        periodo: str = "",
    ) -> list[str]:
        """Instructions with the PLACEHOLDERS filled in (other braces untouched)."""
        values = {"{ano}": str(ano), "{inicio}": inicio, "{fim}": fim, "{periodo}": periodo,
                  "{unidade}": unidade}  # fmt: skip
        out = []
        for line in self.instructions:
            for key, value in values.items():
                if value:
                    line = line.replace(key, value)
            out.append(line)
        return out


#: A metadata key, or the keys that may stand in for one another (``[Mês, Trimestre]``).
KeyChoice = str | tuple[str, ...]


class MetadataExpect(_Model):
    """What a complete export's metadata block names (check V13), from the real headers.

    Keys are compared ignoring case and accents; the unit key matches both
    ``Unidade Funcional / Polo Hospitalar`` and ``Unidade Funcional``.
    """

    filter: tuple[KeyChoice, ...] = Field(
        min_length=1, description="Keys of «Filtro do relatório» (the prompt answers)"
    )
    pages: tuple[KeyChoice, ...] = Field((), description="Keys of «Páginas» (empty: no section)")

    @staticmethod
    def choices(item: KeyChoice) -> tuple[str, ...]:
        return (item,) if isinstance(item, str) else item

    @staticmethod
    def label(item: KeyChoice) -> str:
        return " ou ".join(MetadataExpect.choices(item))


class MimufReportSpec(_SpecBase):
    source: Literal["mimuf"]
    header: Header
    metadata: MetadataExpect
    #: page key -> the value it must have, or a list of accepted values (V06)
    pages_expect: dict[str, str | tuple[str, ...]] = Field(default_factory=dict)
    filter_expect: dict[str, str] = Field(default_factory=dict)
    doctor_pages: tuple[str, ...] = ()
    #: Páginas keys that may hold any value (no V13 "restricted" warning), e.g. a subgroup the
    #: user picks on purpose
    pages_allowed: tuple[str, ...] = ()
    #: Páginas keys whose chosen value (not Total) restricts the data but is often on purpose:
    #: a warning that never blocks (V13.pages_tolerated / V06.value_tolerated; Diogo,
    #: 2026-12-29). The default applies to every report unless its YAML says otherwise.
    pages_tolerated: tuple[str, ...] = ("Enfermeiro de Família",)
    doctor_pages_default: Literal["total_or_project_doctor"] = "total_or_project_doctor"
    no_pages: bool = False
    doctor_list: bool = Field(
        False, description="Its doctor column lists the unit's family doctors (check S05)"
    )

    @field_validator("code")
    @classmethod
    def _code_format(cls, code: str) -> str:
        if not MIMUF_CODE_RE.match(code):
            raise ValueError(f"not a MIM@UF report code: {code!r}")
        return code

    @model_validator(mode="after")
    def _pages_agree(self) -> MimufReportSpec:
        if self.no_pages == bool(self.metadata.pages):
            raise ValueError("metadata.pages must be empty exactly when no_pages is true")
        return self

    @property
    def id_columns(self) -> tuple[Column, ...]:
        """Patient-ID columns (SNS number and NOP)."""
        return self.header.by_role("sns", "nop")


class SclinicoReportSpec(_SpecBase):
    source: Literal["sclinico_pdf"]
    output_contract: tuple[str, ...] = Field(min_length=1)
    column_labels: dict[str, str] = Field(default_factory=dict)  # contract column -> PT-PT
    todo: str | None = None

    @field_validator("code")
    @classmethod
    def _code_format(cls, code: str) -> str:
        if not SCLINICO_CODE_RE.match(code):
            raise ValueError(f"not a SClínico report code: {code!r}")
        return code


ReportSpec = Annotated[MimufReportSpec | SclinicoReportSpec, Field(discriminator="source")]


# ----------------------------------------------------------------------------- ICPC batches


class IcpcBatch(_Model):
    n: int = Field(ge=1)
    first: str
    last: str
    entries: int
    unique: int
    codes: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> IcpcBatch:
        if len(self.codes) != self.entries or len(set(self.codes)) != self.unique:
            raise ValueError(f"batch {self.n}: entries/unique do not match its codes")
        if (self.codes[0], self.codes[-1]) != (self.first, self.last):
            raise ValueError(f"batch {self.n}: first/last do not match its codes")
        return self

    def paste_text(self, separator: str = ", ") -> str:
        """The text the user pastes into the MIM@UF ICPC filter."""
        return separator.join(self.codes)


class IcpcBatches(_Model):
    source: str
    paste_separator: str
    paste_format: Literal["code_only"]
    note: str | None = None
    batches: tuple[IcpcBatch, ...] = Field(min_length=1)
    target_unique: tuple[str, ...]
    target_count: int

    @model_validator(mode="after")
    def _target_matches(self) -> IcpcBatches:
        if len(self.target_unique) != self.target_count:
            raise ValueError("target_count does not match target_unique")
        union = {code for batch in self.batches for code in batch.codes}
        if union != set(self.target_unique):
            raise ValueError("the union of the batches is not the target list")
        return self

    @property
    def target(self) -> frozenset[str]:
        return frozenset(self.target_unique)


def accepted_values(expected: str | tuple[str, ...]) -> tuple[str, ...]:
    """A ``pages_expect`` entry as the tuple of values it accepts."""
    return (expected,) if isinstance(expected, str) else expected
