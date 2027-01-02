"""Report-level checks over all files of one report: V11 and S01–S04 (PRD §6.3.2).

Run again whenever a file of the report is added or removed. Issues about one file (V11) carry
its ``file_id``; the others belong to the report.
"""

from __future__ import annotations

import dataclasses
import difflib
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from mimufs.core.readers.mimuf_header import RawSheet, bind_columns, is_total, locate_columns
from mimufs.core.specs.models import IcpcSetsSlots, MimufReportSpec, ValuesSlots
from mimufs.core.validation import messages as M
from mimufs.core.validation.context import ProjectCtx, norm_text
from mimufs.core.validation.result import Issue, Status
from mimufs.core.validation.slots import (
    Placement,
    SlotDef,
    covered_months,
    expected_slots,
    icpc_batches,
    is_coverage,
    months_before,
    optional_months,
    shifted,
    spared_months,
    unqualify,
)


@dataclass(frozen=True)
class ReportFile:
    """What the report-level checks need about one imported file."""

    file_id: int
    name: str
    sha256: str
    raw: RawSheet
    placement: Placement
    unit: str = ""  # the project unit the file belongs to ("" when unknown)


def _issue(
    template: str,
    severity: Status,
    location: str | None = None,
    file_id: int | None = None,
    **values: object,
) -> Issue:
    message, hint = M.text(template, **values)
    return Issue(template.split(".")[0], severity, message, location, hint, file_id, template)


def check_duplicates(
    files: Sequence[ReportFile],
    slot_labels: dict[str, str],
    *,
    coverage: bool = False,
    variant: Callable[[ReportFile], str] | None = None,
) -> tuple[list[Issue], set[int]]:
    """V11: identical files, or two files for the same slot. Returns (issues, duplicate ids).

    ``variant``: files of one slot that differ by it are not duplicates, e.g. two lab codes of
    the same analysis (650410:COLESTEROL TOTAL and 651029:Colesterol total, s/l), both kept and
    merged later (Diogo, 2026-12-14)."""
    issues: list[Issue] = []
    first_by_sha: dict[str, ReportFile] = {}
    first_by_slot: dict[tuple[str, str], ReportFile] = {}
    duplicates: set[int] = set()
    for f in sorted(files, key=lambda f: f.file_id):
        if f.sha256 in first_by_sha:
            duplicates.add(f.file_id)
            issues.append(
                _issue(
                    "V11.same_file",
                    Status.WARNING,
                    f.name,
                    f.file_id,
                    other=first_by_sha[f.sha256].name,
                )
            )
            continue
        first_by_sha[f.sha256] = f
        if coverage:
            continue  # overlapping periods of coverage reports are S01's job
        kind = variant(f) if variant else ""
        for key in f.placement.slot_keys:
            if (key, kind) in first_by_slot:
                issues.append(
                    _issue(
                        "V11.same_slot",
                        Status.WARNING,
                        f.name,
                        f.file_id,
                        slot=slot_labels.get(key, key),
                        other=first_by_slot[key, kind].name,
                    )
                )
            else:
                first_by_slot[key, kind] = f
    return issues, duplicates


def check_completeness(
    spec: MimufReportSpec,
    files: Sequence[ReportFile],
    slots: Sequence[SlotDef],
    project: ProjectCtx,
) -> list[Issue]:
    """S01: every required slot filled; coverage reports cover the 12 months without overlap."""
    if isinstance(spec.slots, IcpcSetsSlots):
        return []  # S02 reports missing ICPC sets with their code ranges
    if is_coverage(spec):
        expected = [m for s in slots for m in s.months]
        counts = Counter(m for f in files for m in set(f.placement.months))
        covered = {m for f in files for m in covered_months(spec, f.placement.months, project)}
        issues = []
        # the period's last months may be optional (01 Projeto › Definições avançadas)
        spare = set(optional_months(spec, project))
        # min_months covered: the rest show in the info card only
        enough = spared_months(spec, project, slots, covered)
        missing = [m for m in expected if m not in covered and m not in spare and m not in enough]
        if missing:
            items = M.listing(M.month_label(m) for m in missing)
            accepted = set(months_before(project, project.coverage_rule(spec).before))
            stand_ins = [shifted(m, -1) for m in missing if shifted(m, -1) in accepted]
            if stand_ins:
                previous = M.listing(M.month_label(m) for m in stand_ins)
                issues.append(_issue("S01.missing_months_previous", Status.WARNING, items=items,
                                     previous=previous))  # fmt: skip
            else:
                issues.append(_issue("S01.missing_months", Status.WARNING, items=items))
        overlap = sorted(m for m, n in counts.items() if n > 1 and m in expected)
        if overlap:
            issues.append(
                _issue(
                    "S01.overlap",
                    Status.WARNING,
                    items=M.listing(M.month_label(m) for m in overlap),
                )
            )
        return issues
    filled = {k for f in files for k in f.placement.slot_keys}
    missing_slots = [s for s in slots if s.key not in filled and not s.optional]
    if not missing_slots:
        return []
    n = len(missing_slots)
    return [
        _issue(
            "S01.missing_slots",
            Status.WARNING,
            n=n,
            plural_s=M.plural(n, "", "m"),
            plural_oes=M.plural(n, "ão", "ões"),
            items=M.listing(s.label for s in missing_slots),
        )
    ]


def check_icpc_coverage(spec: MimufReportSpec, files: Sequence[ReportFile]) -> list[Issue]:
    """S02: the ICPC codes in all batch filters cover the target list."""
    if not isinstance(spec.slots, IcpcSetsSlots):
        return []
    batches = icpc_batches(spec.slots.sets_file)
    per_file = [f.raw.icpc_codes() for f in files]
    covered: set[str] = set().union(*per_file) if per_file else set()
    issues: list[Issue] = []
    missing = batches.target - covered
    for b in batches.batches:
        if not covered & set(b.codes):
            issues.append(
                _issue(
                    "S02.missing_set",
                    Status.WARNING,
                    n=b.n,
                    first=b.first,
                    last=b.last,
                    count=b.unique,
                )
            )
            missing -= set(b.codes)
    if missing:
        issues.append(
            _issue("S02.missing", Status.WARNING, n=len(missing), items=M.listing(sorted(missing)))
        )
    counts = Counter(code for codes in per_file for code in codes)
    overlap = sorted(c for c, n in counts.items() if n > 1)
    if overlap:
        issues.append(
            _issue("S02.overlap", Status.WARNING, n=len(overlap), items=M.listing(overlap))
        )
    return issues


def check_consistency(spec: MimufReportSpec, files: Sequence[ReportFile]) -> list[Issue]:
    """S03: same unit and flags in every file of the report."""
    if len(files) < 2:
        return []
    issues: list[Issue] = []
    fields: dict[str, dict[str, str]] = {"a unidade": {}}
    for f in files:
        for value in f.raw.effective("unidade"):
            fields["a unidade"].setdefault(norm_text(value), value)
        for key in spec.pages_expect:
            page = f.raw.page(key)
            if page is not None:
                fields.setdefault(f"«{key}»", {}).setdefault(norm_text(page), page)
    for what, values in fields.items():
        if len(values) > 1:
            issues.append(
                _issue(
                    "S03.inconsistent",
                    Status.ERROR,
                    what=what,
                    items=M.listing(sorted(values.values())),
                )
            )
    return issues


def _columns(raw: RawSheet, spec: MimufReportSpec | None) -> tuple[tuple[str, str], ...]:
    """A file's columns as (header row 1, header row 2) pairs, sorted (the order does not
    count), with each accepted alias replaced by the spec's own header text."""
    row1 = list(raw.header)
    row2 = list(raw.header2 or ())
    if spec is not None:
        located = locate_columns(raw.header, raw.header2, spec)
        for col in spec.header.columns:
            at = located.get(col.name)
            if col.aliases and at is not None:
                row = row2 if col.row2 and raw.header2 is not None else row1
                row[at] = col.header
    width = max(len(row1), len(row2))
    cells = [(row1[i] if i < len(row1) else "", row2[i] if i < len(row2) else "")
             for i in range(width)]  # fmt: skip
    return tuple(sorted(c for c in cells if any(c)))


def check_structure(files: Sequence[ReportFile],
                    spec: MimufReportSpec | None = None) -> list[Issue]:  # fmt: skip
    """S04: the same columns in every file of the report, in any order (aliases count as one)."""
    groups: dict[tuple[tuple[str, str], ...], list[str]] = defaultdict(list)
    for f in sorted(files, key=lambda f: f.file_id):
        groups[_columns(f.raw, spec)].append(f.name)
    if len(groups) < 2:
        return []
    odd = [name for names in list(groups.values())[1:] for name in names]
    return [_issue("S04.columns", Status.ERROR, items=M.listing(odd))]


def report_doctors(spec: MimufReportSpec, files: Sequence[ReportFile]) -> list[str]:
    """Distinct doctors in the report's doctor column (P01.01.L01: the family doctors)."""
    cols = spec.header.by_role("doctor")
    names: set[str] = set()
    for f in files:
        data = bind_columns(f.raw, spec).data
        if cols and cols[0].name in data.columns:
            names |= {
                v for v in data[cols[0].name].drop_nulls().unique().to_list() if not is_total(v)
            }
    return sorted(names)


def closest_doctors(doctor: str, names: Sequence[str], n: int = 3) -> list[str]:
    """The names most like ``doctor``, best first; with no name yet, the first ``n``."""
    if not doctor.strip():
        return sorted(names)[:n]
    by_norm = {norm_text(name): name for name in names}
    found = difflib.get_close_matches(norm_text(doctor), list(by_norm), n=n, cutoff=0.0)
    return [by_norm[k] for k in found]


def check_project_doctor(spec: MimufReportSpec, files: Sequence[ReportFile],
                         project: ProjectCtx) -> list[Issue]:  # fmt: skip
    """S05: the main médico orientador appears in the list of family doctors (PRD §6.2)."""
    if not spec.doctor_list:
        return []
    names = report_doctors(spec, files)
    if not names:
        return []
    if not project.orientador:
        return [_issue("S05.no_orientador", Status.WARNING,
                       closest=" · ".join(closest_doctors("", names)))]  # fmt: skip
    if any(project.is_orientador(n) for n in names):
        return []
    closest = closest_doctors(project.orientador, names)
    return [_issue("S05.doctor", Status.WARNING, doctor=project.orientador,
                   closest=" · ".join(closest))]  # fmt: skip


def check_report(
    spec: MimufReportSpec, files: Sequence[ReportFile], project: ProjectCtx
) -> list[Issue]:
    """Every report-level check. No files → no issues (the report is simply pending).

    In a multi-unit project the checks run once per unit, on that unit's files (a file of no
    project unit counts with the main one), and their issues say which unit. S05 looks at the
    files of every unit together (the orientador may work in any of them).
    """
    if not files:
        return []
    if not project.multi_unit:
        return _unit_report(spec, files, project) + check_project_doctor(spec, files, project)
    issues: list[Issue] = []
    for unit in project.units:
        mine = [
            dataclasses.replace(f, placement=dataclasses.replace(
                f.placement, slot_keys=tuple(unqualify(k) for k in f.placement.slot_keys)))
            for f in files
            if (f.unit or project.unit) == unit
        ]  # fmt: skip
        for issue in _unit_report(spec, mine, project.for_unit(unit)):
            where = f"{unit} · {issue.location}" if issue.location else unit
            issues.append(dataclasses.replace(issue, location=where))
    return issues + check_project_doctor(spec, files, project)


def _unit_report(spec: MimufReportSpec, files: Sequence[ReportFile],
                 project: ProjectCtx) -> list[Issue]:  # fmt: skip
    slots = expected_slots(spec, project)
    coverage = is_coverage(spec)
    variant = None
    if isinstance(spec.slots, ValuesSlots):
        key = spec.slots.filter_key
        variant = lambda f: " · ".join(  # noqa: E731 - the slot value: one lab code each
            sorted(norm_text(v) for c in f.raw.clauses(key) if c.op == "=" for v in c.values)
        )
    issues, duplicates = check_duplicates(
        files, {s.key: s.label for s in slots}, coverage=coverage, variant=variant
    )
    distinct = [f for f in files if f.file_id not in duplicates]
    issues += check_completeness(spec, distinct, slots, project)
    issues += check_icpc_coverage(spec, distinct)
    issues += check_consistency(spec, distinct)
    issues += check_structure(distinct, spec)
    return issues
