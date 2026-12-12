"""Checks of the SClínico appointments list (PRD §7.1, TECH_SPECS §10.1).

Per file: V08 (no appointments), V04 (dates missing or outside the project's periods), V10 (SNS
number not 9 digits). Over all files: V11 (same file twice) and S01 (months of the project with
no appointment; months in more than one file). Every issue is a warning: the list is usable,
the user confirms with "Continuar mesmo assim".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

from mimufs.core.period import month_key
from mimufs.core.validation import messages as M
from mimufs.core.validation.context import ProjectCtx
from mimufs.core.validation.result import Issue, Status
from mimufs.core.validation.slots import Placement


@dataclass(frozen=True)
class AppointmentFile:
    file_id: int
    name: str
    sha256: str
    frame: pl.DataFrame  # sclinico_pdf output contract (``data`` as pl.Date)


def _issue(template: str, location: str | None = None, file_id: int | None = None,
           **values: object) -> Issue:  # fmt: skip
    message, hint = M.text(template, **values)
    return Issue(template.split(".")[0], Status.WARNING, message, location, hint, file_id, template)


def check_file(f: AppointmentFile, ctx: ProjectCtx) -> tuple[list[Issue], Placement]:
    issues: list[Issue] = []
    frame = f.frame
    if frame.height == 0:
        issues.append(_issue("V08.empty", f.name, f.file_id))
    days = frame["data"].drop_nulls().to_list()
    undated = frame.height - len(days)
    if undated:
        issues.append(_issue("V04.appointments_undated", f.name, f.file_id, n=undated,
                             s=M.plural(undated, "", "s")))  # fmt: skip
    outside = sorted(d for d in days if not any(p.contains(d) for p in ctx.periods))
    if outside:
        n = len(outside)
        issues.append(_issue(
            "V04.appointments_outside", f.name, f.file_id, n=n, s=M.plural(n, "", "s"),
            first=outside[0].strftime("%d-%m-%Y"), last=outside[-1].strftime("%d-%m-%Y"),
            period=ctx.period_text,
        ))  # fmt: skip
    ids = frame["utente"].cast(pl.Utf8).str.strip_chars()
    bad_ids = int((~ids.str.contains(r"^\d{9}$").fill_null(False)).sum())
    if bad_ids:
        summary = M.text("V10.appointment_ids", n=bad_ids, s=M.plural(bad_ids, "", "s"))[0]
        issues.append(_issue("V10.ids", f"{f.name} · Utente", f.file_id, summary=summary))
    inside = sorted({month_key(d) for d in days if any(p.contains(d) for p in ctx.periods)})
    placement = Placement((ctx.period_text,), tuple(inside), ctx.period_text)
    return issues, placement


def check_report(files: Sequence[AppointmentFile], placements: dict[int, Placement],
                 ctx: ProjectCtx) -> list[Issue]:  # fmt: skip
    issues: list[Issue] = []
    first_by_sha: dict[str, AppointmentFile] = {}
    unique: list[AppointmentFile] = []
    for f in files:
        if f.sha256 in first_by_sha:
            issues.append(_issue("V11.same_file", f.name, f.file_id,
                                 other=first_by_sha[f.sha256].name))  # fmt: skip
            continue
        first_by_sha[f.sha256] = f
        unique.append(f)
    if not unique:
        return issues
    counts = Counter(m for f in unique for m in placements[f.file_id].months)
    missing = [m for m in ctx.months if m not in counts]
    if missing:
        issues.append(_issue("S01.missing_months", items=M.listing(map(M.month_label, missing))))
    overlap = sorted(m for m, n in counts.items() if n > 1)
    if overlap:
        issues.append(_issue("S01.overlap", items=M.listing(map(M.month_label, overlap))))
    return issues
