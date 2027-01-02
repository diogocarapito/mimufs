"""Which extractions ("slots") a report needs, and which slots a file fills (TECH_SPECS §6.2).

Slot keys are stable strings stored with each imported file:

==================  =================  =========================================
kind               key                tile label
=================  =================  =========================================
months             ``2024-07``        ``Jul``
months + scope     ``2024-12/unidade``  ``Unidade`` / ``Médico orientador`` (P04.R06)
month_coverage     ``2024-T3``        ``T3`` (quarters) or ``Jul`` (months)
year               ``2024``           ``2024`` (an ``Ano`` file, or ``Mês`` files covering it)
values             ``2024-12/hba1c``  spec label (``HbA1c``)
icpc_sets          ``2024-12/set2``   ``Lote 2``
=================  =================  =========================================

In a project with more than one unit, every unit needs its own slots: the key gets the unit
(``2024-07@USF Exemplo``, :func:`qualify`) and ``SlotDef.unit`` says which.

Placing a file reads only its parsed metadata (filter, then Páginas), never its file name.
Problems found while placing (period outside the year, unknown exam…) are checks V04 and V06.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import cache

from mimufs.core.readers.mimuf_header import RawSheet, is_total
from mimufs.core.specs.loader import load_icpc_batches
from mimufs.core.specs.models import (
    IcpcBatches,
    IcpcSetsSlots,
    MimufReportSpec,
    MonthCoverageSlots,
    MonthsSlots,
    ValuesSlots,
    YearSlots,
)
from mimufs.core.validation import messages as M
from mimufs.core.validation.context import ProjectCtx
from mimufs.core.validation.result import Issue, Status

MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
QUARTER_RE = re.compile(r"^(\d{4})-T([1-4])$")
YEAR_RE = re.compile(r"^\d{4}$")


@dataclass(frozen=True)
class SlotDef:
    key: str
    label: str
    year: int
    months: tuple[str, ...]  # YYYY-MM covered by this slot
    detail: str = ""  # e.g. "A01 → H99 · 205 códigos"
    unit: str = ""  # multi-unit projects: the unit this slot belongs to
    optional: bool = False  # may be extracted, never a missing extraction (P10 Barthel…)


UNIT_SEP = "@"


def shifted(ym: str, years: int) -> str:
    """The same month ``years`` later (``2025-11``, 1 → ``2026-11``)."""
    return f"{int(ym[:4]) + years}{ym[4:]}"


def covered_months(spec: MimufReportSpec, months: Sequence[str], ctx: ProjectCtx) -> set[str]:
    """The period's months a file's months cover: themselves and, as the project's coverage
    rule allows (:meth:`ProjectCtx.coverage_rule`), the month a year later for each accepted
    month before the period, and a year earlier for each accepted month after it."""
    covered = set(months)
    rule = ctx.coverage_rule(spec)
    before, after = set(months_before(ctx, rule.before)), set(months_after(ctx, rule.after))
    covered |= {shifted(m, 1) for m in months if m in before}
    covered |= {shifted(m, -1) for m in months if m in after}
    return covered


def months_before(ctx: ProjectCtx, n: int) -> list[str]:
    """The ``n`` months before the period starts (up to 12)."""
    return [_from_index(_index(ctx.anchor("start")) - k) for k in range(n, 0, -1)]


def months_after(ctx: ProjectCtx, n: int) -> list[str]:
    """The ``n`` months after the period ends."""
    return [_from_index(_index(ctx.anchor("end")) + k) for k in range(1, n + 1)]


def optional_months(spec: MimufReportSpec, ctx: ProjectCtx) -> list[str]:
    """The period's last months a coverage report does not need (``optional_last``)."""
    n = ctx.coverage_rule(spec).optional_last
    return list(ctx.months[-n:]) if n and isinstance(spec.slots, MonthCoverageSlots) else []


def months_needed(spec: MimufReportSpec, ctx: ProjectCtx, months: Sequence[str]) -> int:
    """How many of ``months`` the files must cover: all, or ``min_months`` (at most all)."""
    n = ctx.coverage_rule(spec).min_months
    return min(n, len(months)) if n else len(months)


def enough_months(spec: MimufReportSpec, ctx: ProjectCtx, months: Sequence[str],
                  covered: set[str]) -> bool:  # fmt: skip
    """Do the ``covered`` months suffice for ``months``?"""
    return len(set(months) & covered) >= months_needed(spec, ctx, months)


def spared_months(spec: MimufReportSpec, ctx: ProjectCtx, slots: Sequence[SlotDef],
                  covered: set[str]) -> set[str]:  # fmt: skip
    """The months of ``slots`` no longer needed because ``min_months`` of them are covered
    (P05.R01, P05.01.L02; Diogo, 2027-01-02): for a year report, every month of each year
    with enough months; for a coverage report, every month of the period once its required
    months (the optional last ones left out) have enough. They show as information only."""
    if not ctx.coverage_rule(spec).min_months:
        return set()
    if isinstance(spec.slots, YearSlots):
        return {m for s in slots if enough_months(spec, ctx, s.months, covered) for m in s.months}
    spare = set(optional_months(spec, ctx))
    required = [m for s in slots for m in s.months if m not in spare]
    if enough_months(spec, ctx, required, covered):
        return {m for s in slots for m in s.months}
    return set()


def _from_index(i: int) -> str:
    return f"{(i - 1) // 12}-{(i - 1) % 12 + 1:02d}"


def _months_from(first: str, n: int) -> list[str]:
    y, m = int(first[:4]), int(first[5:])
    out = []
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def is_coverage(spec: MimufReportSpec) -> bool:
    """Slots filled by whichever files cover their months: quarters/months of a coverage
    report, and years (one ``Ano`` file, or ``Mês`` files that together cover the year)."""
    return isinstance(spec.slots, MonthCoverageSlots | YearSlots)


def qualify(key: str, unit: str) -> str:
    return f"{key}{UNIT_SEP}{unit}"


def unqualify(key: str) -> str:
    return key.split(UNIT_SEP, 1)[0]


def for_unit(placement: Placement, unit: str) -> Placement:
    """A placement made on a single-unit view, keyed for a multi-unit project."""
    return replace(placement, slot_keys=tuple(qualify(k, unit) for k in placement.slot_keys))


@dataclass(frozen=True)
class Placement:
    slot_keys: tuple[str, ...]  # slots the file fills (empty: none)
    months: tuple[str, ...]  # YYYY-MM the file covers (coverage reports, info card)
    period: str  # readable period, e.g. "2024-07", "2024-T3", "2024"
    issues: tuple[Issue, ...] = field(default_factory=tuple)


@cache
def icpc_batches(sets_file: str) -> IcpcBatches:
    return load_icpc_batches(sets_file)


def _ym(year: int, month: int) -> str:
    return f"{year}-{month:02d}"


def expected_months(spec: MimufReportSpec, ctx: ProjectCtx) -> list[str]:
    """The months (YYYY-MM) a report's files must cover for this project."""
    slots = spec.slots
    if isinstance(slots, YearSlots | MonthCoverageSlots) or slots.months == "all":
        return list(ctx.months)
    return list(dict.fromkeys(ctx.anchor(a) for a in slots.months))


def _month_label(ym: str, many_years: bool) -> str:
    label = M.MONTHS_PT[int(ym[5:]) - 1]
    return f"{label} {ym[:4]}" if many_years else label


def expected_slots(spec: MimufReportSpec, ctx: ProjectCtx) -> list[SlotDef]:
    """Every slot the report needs, for every unit of the project (one set per unit)."""
    base = _expected_slots(spec, ctx)
    if not ctx.multi_unit:
        return base
    return [replace(s, key=qualify(s.key, u), unit=u) for u in ctx.units for s in base]


def _expected_slots(spec: MimufReportSpec, ctx: ProjectCtx) -> list[SlotDef]:
    """Every slot the report needs for the project period, in display order (TECH_SPECS §6.2).

    Anchored kinds use the first/last month of the project ("start"/"end"); "all" and
    coverage kinds use every month the periods touch (months inside an interruption are not
    needed); year kinds use every calendar year the periods touch.
    """
    slots = spec.slots
    many = len(ctx.years) > 1
    months = expected_months(spec, ctx)
    out: list[SlotDef] = []
    if isinstance(slots, YearSlots):
        for y in ctx.years:
            in_year = tuple(m for m in ctx.months if m.startswith(f"{y}-"))
            out.append(SlotDef(str(y), str(y), y, in_year))
    elif isinstance(slots, MonthCoverageSlots) and slots.display == "quarters":
        quarters: dict[str, list[str]] = {}
        for ym in months:
            quarters.setdefault(f"{ym[:4]}-T{(int(ym[5:]) - 1) // 3 + 1}", []).append(ym)
        spare = set(optional_months(spec, ctx))
        for key, in_quarter in quarters.items():
            label = key[5:] + (f" {key[:4]}" if many else "")
            optional = set(in_quarter) <= spare
            out.append(SlotDef(key, label, int(key[:4]), tuple(in_quarter), optional=optional))
    elif isinstance(slots, MonthCoverageSlots):
        spare = set(optional_months(spec, ctx))
        out += [SlotDef(ym, _month_label(ym, many), int(ym[:4]), (ym,), optional=ym in spare)
                for ym in months]  # fmt: skip
    elif isinstance(slots, MonthsSlots) and slots.any_month:
        (ym,) = months
        first, last = ctx.months[0], ctx.months[-1]
        detail = M.ANY_MONTH_DETAIL.format(
            first=_month_label(first, True), last=_month_label(last, True),
            preferred=_month_label(ym, True),
        )  # fmt: skip
        out.append(SlotDef(ym, _month_label(ym, many), int(ym[:4]), (ym,), detail))
    elif isinstance(slots, MonthsSlots) and slots.scope_page:
        for ym in months:
            suffix = f" · {_month_label(ym, True)}" if len(months) > 1 else ""
            out += [
                SlotDef(f"{ym}/{scope}", label + suffix, int(ym[:4]), (ym,),
                        M.SCOPE_DETAIL[scope].format(page=slots.scope_page))
                for scope, label in M.SCOPE_LABELS.items()
            ]  # fmt: skip
    elif isinstance(slots, MonthsSlots):
        out += [SlotDef(ym, _month_label(ym, many), int(ym[:4]), (ym,)) for ym in months]
    elif isinstance(slots, ValuesSlots):
        for ym in months:
            suffix = f" · {_month_label(ym, True)}" if len(months) > 1 else ""
            detail = ""
            if slots.any_month:
                detail = M.ANY_MONTH_DETAIL.format(
                    first=_month_label(ctx.months[0], True),
                    last=_month_label(ctx.months[-1], True),
                    preferred=_month_label(ym, True),
                )
            out += [
                SlotDef(f"{ym}/{slot_id}", slots.label(slot_id) + suffix, int(ym[:4]), (ym,),
                        detail, optional=slot_id in slots.optional)
                for slot_id in slots.values
            ]  # fmt: skip
    elif isinstance(slots, IcpcSetsSlots):
        for ym in months:
            suffix = f" · {_month_label(ym, True)}" if len(months) > 1 else ""
            for b in icpc_batches(slots.sets_file).batches:
                detail = f"{b.first} → {b.last} · {b.unique} códigos"
                out.append(
                    SlotDef(f"{ym}/set{b.n}", f"Lote {b.n}{suffix}", int(ym[:4]), (ym,), detail)
                )
    return out


# ------------------------------------------------------------------------------ periods


def file_months(raw: RawSheet) -> tuple[str, ...]:
    """Months (YYYY-MM) the file covers, from Mês or Trimestre (filter first, then pages)."""
    months: list[str] = []
    for value in raw.effective("mes"):
        if MONTH_RE.match(value.strip()):
            months.append(value.strip())
    for value in raw.effective("trimestre"):
        match = QUARTER_RE.match(value.strip())
        if match:
            y, q = int(match[1]), int(match[2])
            months += [_ym(y, m) for m in range(3 * q - 2, 3 * q + 1)]
    return tuple(sorted(set(months)))


def _explicit_years(raw: RawSheet) -> bool:
    return any(YEAR_RE.match(v.strip()) for v in raw.effective("ano"))


def file_years(raw: RawSheet) -> tuple[int, ...]:
    years = {int(v) for v in raw.effective("ano") if YEAR_RE.match(v.strip())}
    if not years:
        years = {int(m[:4]) for m in file_months(raw)}
    return tuple(sorted(years))


def _period_text(raw: RawSheet, months: Sequence[str]) -> str:
    quarters = [v.strip() for v in raw.effective("trimestre") if QUARTER_RE.match(v.strip())]
    if quarters:
        return ", ".join(quarters)
    if not months:
        return ""
    if len(months) == 1:
        return months[0]
    return f"{months[0]} → {months[-1]}"


def _issue(template: str, severity: Status, location: str, **values: object) -> Issue:
    message, hint = M.text(template, **values)
    return Issue(template.split(".")[0], severity, message, location, hint, rule=template)


# ---------------------------------------------------------------------------------- place


def place(raw: RawSheet, spec: MimufReportSpec, ctx: ProjectCtx, file_name: str) -> Placement:
    """The slot(s) a parsed file fills, plus V04/V06 issues found on the way."""
    slots = spec.slots
    loc = f"{file_name} · Filtro"
    project = ctx.period_text
    issues: list[Issue] = []

    if isinstance(slots, YearSlots):
        years = file_years(raw)
        if not years:
            issues.append(_issue("V04.no_period", Status.ERROR, loc, what="Ano ou Mês"))
            return Placement((), (), "", tuple(issues))
        by_month = file_months(raw) if not _explicit_years(raw) else ()
        keys = []
        for y in years:
            if y in ctx.years:
                keys.append(str(y))
            else:
                issues.append(
                    _issue(
                        "V04.outside_year",
                        Status.ERROR,
                        loc,
                        period=y,
                        project=project,
                        what="Ano",
                        suggestion=ctx.years[0],
                    )
                )
        if by_month:  # Mês = 2026-01, …: covers only those months (S01 lists the rest)
            return Placement(tuple(keys), by_month, _period_text(raw, by_month), tuple(issues))
        months = tuple(_ym(y, m) for y in years for m in range(1, 13))
        return Placement(tuple(keys), months, ", ".join(map(str, years)), tuple(issues))

    months = file_months(raw)
    period = _period_text(raw, months)
    what = "Mês ou Trimestre" if isinstance(slots, MonthCoverageSlots) else "Mês"
    if not months:
        issues.append(_issue("V04.no_period", Status.ERROR, loc, what=what))
        return Placement((), (), "", tuple(issues))

    wanted = expected_months(spec, ctx)
    wanted_set = set(wanted)
    span = set(ctx.span)
    anchored = not isinstance(slots, MonthCoverageSlots) and slots.months != "all"
    # any_month: every month of the project fills the one (anchor) slot.
    # Since 2026-12-14 every single-month snapshot does too (Diogo): data from any month of the
    # period is accepted, the anchor is only the preferred month.
    any_month = (isinstance(slots, MonthsSlots | ValuesSlots) and slots.any_month) or (
        anchored and len(wanted) == 1
    )
    # months just before or after the period may stand in for the same month a year later or
    # earlier, as the project's coverage rule allows (P06; Diogo, 2026-12-29)
    rule = ctx.coverage_rule(spec)
    before, after = set(months_before(ctx, rule.before)), set(months_after(ctx, rule.after))
    adjustable = isinstance(slots, MonthCoverageSlots) and slots.adjustable
    valid: list[str] = []
    for ym in months:
        nearest = min(wanted, key=lambda w: abs(_index(w) - _index(ym)))
        if ym in wanted_set:
            valid.append(ym)
        elif ym in before and shifted(ym, 1) in wanted_set:
            valid.append(shifted(ym, 1))
        elif ym in before:
            issues.append(_issue("V04.before_period_unused", Status.WARNING, loc, period=ym,
                                 project=project))  # fmt: skip
        elif ym in after:
            earlier = shifted(ym, -1)
            fills = earlier in wanted_set
            if fills:
                valid.append(earlier)
            issues.append(
                _issue(
                    "V04.after_period" if fills else "V04.after_period_unused",
                    Status.WARNING,
                    loc,
                    period=ym,
                    project=project,
                    n=rule.after,
                    stands_for=M.month_label(earlier),
                )
            )
        elif any_month and ym in ctx.months:
            valid.append(wanted[0])
        elif ym not in span:
            issues.append(
                _issue(
                    "V04.outside_accepted" if adjustable else "V04.outside_year",
                    Status.ERROR,
                    loc,
                    period=ym,
                    project=project,
                    what="Mês",
                    suggestion=nearest,
                )
            )
        elif anchored:
            expected_text = ", ".join(_month_label(w, True) for w in wanted)
            issues.append(
                _issue(
                    "V04.unexpected_month",
                    Status.WARNING,
                    loc,
                    period=ym,
                    expected=expected_text,
                    suggestion=nearest,
                )
            )
        else:
            issues.append(_issue("V04.gap_month", Status.WARNING, loc, period=ym, project=project))
    if not valid:
        return Placement((), months, period, tuple(issues))

    if isinstance(slots, MonthsSlots) and slots.scope_page:
        scope = _scope(raw, slots.scope_page, ctx)
        keys = [f"{ym}/{scope}" for ym in dict.fromkeys(valid)] if scope else []
        return Placement(tuple(keys), months, period, tuple(issues))
    if isinstance(slots, MonthsSlots):
        return Placement(tuple(dict.fromkeys(valid)), months, period, tuple(issues))
    if isinstance(slots, MonthCoverageSlots):
        if slots.display == "quarters":
            keys = sorted({f"{v[:4]}-T{(int(v[5:]) - 1) // 3 + 1}" for v in valid})
        else:
            keys = sorted(valid)
        return Placement(tuple(keys), months, period, tuple(issues))
    if isinstance(slots, ValuesSlots):
        return _place_value(raw, slots, valid, months, period, issues, loc)
    if isinstance(slots, IcpcSetsSlots):
        return _place_icpc(raw, slots, valid, months, period, issues, loc)
    raise TypeError(f"unknown slot kind for {spec.code}")


def _scope(raw: RawSheet, page_key: str, ctx: ProjectCtx) -> str:
    """Which of the two files this is: the whole unit (``Total``, or no such page) or a project
    doctor's list; "" for another doctor's page (V06 says so: it fills no slot)."""
    values = [v for c in raw.clauses(page_key) if c.op == "=" for v in c.values]
    page = raw.page(page_key)
    value = values[0] if values else (page or "")
    if not value.strip() or is_total(value):
        return "unidade"
    return "orientador" if ctx.is_project_doctor(value) else ""


def _index(ym: str) -> int:
    return int(ym[:4]) * 12 + int(ym[5:])


def _place_value(
    raw: RawSheet,
    slots: ValuesSlots,
    valid: list[str],
    months: tuple[str, ...],
    period: str,
    issues: list[Issue],
    loc: str,
) -> Placement:
    key = slots.filter_key
    values = [v for c in raw.clauses(key) if c.op == "=" for v in c.values]
    if not values:
        page = raw.page(key)
        values = [page] if page and not is_total(page) else []
    if not values:
        issues.append(_issue("V06.slot_filter", Status.ERROR, loc, key=key))
        return Placement((), months, period, tuple(issues))
    keys: list[str] = []
    expected = ", ".join(slots.label(s) for s in slots.values)
    for value in values:
        matched = slots.match(value)
        if not matched:
            issues.append(
                _issue(
                    "V04.unknown_value",
                    Status.WARNING,
                    loc,
                    key=key,
                    value=value,
                    expected=expected,
                )
            )
            continue
        keys += [f"{ym}/{matched[0]}" for ym in valid]
    return Placement(tuple(dict.fromkeys(keys)), months, period, tuple(issues))


def _place_icpc(
    raw: RawSheet,
    slots: IcpcSetsSlots,
    valid: list[str],
    months: tuple[str, ...],
    period: str,
    issues: list[Issue],
    loc: str,
) -> Placement:
    codes = raw.icpc_codes()
    if not raw.clauses("ICPC"):
        issues.append(_issue("V06.slot_filter", Status.ERROR, loc, key="ICPC"))
        return Placement((), months, period, tuple(issues))
    best = max(
        icpc_batches(slots.sets_file).batches,
        key=lambda b: len(codes & set(b.codes)),
    )
    if not codes & set(best.codes):
        issues.append(_issue("V04.unknown_icpc_set", Status.WARNING, loc, n=len(codes)))
        return Placement((), months, period, tuple(issues))
    keys = tuple(f"{ym}/set{best.n}" for ym in valid)
    return Placement(keys, months, period, tuple(issues))
