"""Read a folder of MIM@UF exports before a project exists and guess its fields (PRD §6.2).

"+ Novo projeto › Abrir pasta com extrações" fills Dados do projeto from what the files
already say, for the user to confirm:

* **units**: the ``Unidade Funcional`` of each file (filter, then Páginas), the most frequent
  first; another unit only when it has a set of files of its own (see :func:`_units`);
* **orientador**: a specific doctor in the ``Médico Familia`` page (the list exported), else a
  doctor page value that is one of the family doctors of Inscritos › Utente, else the most
  frequent doctor page value;
* **doctor** (the author): the doctor of the work pages (``Médico de Registo``, ``Médico
  Consulta``, ``Médico``), the most frequent first, preferring one who is not the orientador;
  else the orientador (a family doctor's own project);
* **period**: from the first to the last month the files cover (Mês, Trimestre, else Ano), in
  the year most files cover (and the next or previous one, if files cover it too).

Only headers and the family-doctor column are read; nothing is stored and nothing is logged
but counts. Archives are not opened here (they may need a password): the import does that.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from mimufs.core.archives import archive_kind, expand_paths
from mimufs.core.period import Period
from mimufs.core.project import MAX_UNITS
from mimufs.core.readers import sclinico_pdf
from mimufs.core.readers.excel import UnreadableFileError
from mimufs.core.readers.mimuf_header import (
    HeaderParseError,
    RawSheet,
    bind_columns,
    is_total,
    norm,
    read_mimuf_file,
)
from mimufs.core.specs import active_specs
from mimufs.core.specs.models import MimufReportSpec
from mimufs.core.validation.context import norm_text, same_doctor
from mimufs.core.validation.slots import file_months, file_years

log = logging.getLogger(__name__)

#: the page that names whose list was exported
FAMILY_DOCTOR_PAGE = "medico familia"


@dataclass(frozen=True)
class Discovery:
    """What a folder of exports says about the project. Empty fields: nothing found."""

    units: tuple[str, ...] = ()
    orientador: str = ""
    doctor: str = ""
    #: every specific doctor named in a doctor page, the most frequent first
    doctors: tuple[str, ...] = ()
    periods: tuple[Period, ...] = ()
    reports: frozenset[str] = frozenset()  # report codes recognised
    recognised: int = 0  # MIM@UF exports of the reports projects use
    unused: int = 0  # exports of known reports projects don't use for now (refused at import)
    appointments: int = 0  # SClínico PDF/CSV files (read at import)
    archives: int = 0  # .zip/.7z (opened at import)
    unreadable: int = 0  # anything else

    @property
    def files(self) -> int:
        return self.recognised + self.appointments + self.archives

    @property
    def unit(self) -> str:
        return self.units[0] if self.units else ""


def _doctor_page(key: str) -> bool:
    """``Médico Familia``, ``Médico de Registo``, ``Médico Consulta``, ``Médico``; not the
    ``Flag Médico Família`` page (C/ Med Fam, Total)."""
    return norm_text(key).startswith("medico")


def _family_doctors(raw: RawSheet, spec: MimufReportSpec) -> set[str]:
    cols = spec.header.by_role("doctor")
    if not cols:
        return set()
    data = bind_columns(raw, spec).data
    if cols[0].name not in data.columns:
        return set()
    return {v for v in data[cols[0].name].drop_nulls().unique().to_list() if not is_total(v)}


def _span(months: Iterable[str]) -> tuple[Period, ...]:
    ordered = sorted(months)
    if not ordered:
        return ()
    y0, m0 = (int(p) for p in ordered[0].split("-"))
    y1, m1 = (int(p) for p in ordered[-1].split("-"))
    nxt = date(y1 + 1, 1, 1) if m1 == 12 else date(y1, m1 + 1, 1)
    return (Period(date(y0, m0, 1), nxt - timedelta(days=1)),)


def _months_kept(months: set[str], year_votes: Counter[int]) -> set[str]:
    """The months of the year most files cover, and of the neighbouring year with more files
    (a project touches at most 2 calendar years); whole years when no file names a month."""
    if not year_votes:
        return set()
    best = max(year_votes, key=lambda y: (year_votes[y], y))
    neighbour = max((best - 1, best + 1), key=lambda y: (year_votes[y], y))
    kept = {best, neighbour} if year_votes[neighbour] else {best}
    inside = {m for m in months if int(m[:4]) in kept}
    return inside or {f"{min(kept)}-01", f"{max(kept)}-12"}


def _counted(counts: Counter[str]) -> list[tuple[str, int]]:
    """Most frequent first, ties in name order; names that differ only in case/accents count
    as one (the first spelling seen is kept)."""
    spelled: dict[str, str] = {}
    folded: Counter[str] = Counter()
    for name, n in counts.items():
        key = norm_text(name)
        spelled.setdefault(key, name)
        folded[key] += n
    return [(spelled[k], n) for k, n in sorted(folded.items(), key=lambda kv: (-kv[1], kv[0]))]


def _ranked(counts: Counter[str]) -> list[str]:
    return [name for name, _n in _counted(counts)]


def _units(counts: Counter[str]) -> tuple[str, ...]:
    """The main unit, and the others with a full set of files too (at least half as many
    files as the main one): a unit in a stray file or two is not made a project unit."""
    ranked = _counted(counts)
    if not ranked:
        return ()
    top = ranked[0][1]
    return tuple(name for name, n in ranked if 2 * n >= top)[:MAX_UNITS]


class DiscoveryCancelled(Exception):
    """The user stopped reading the folder (nothing was written)."""


def discover(
    paths: Iterable[Path],
    specs: Mapping[str, MimufReportSpec] | None = None,
    progress: Callable[[float, str], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Discovery:
    """Scan files and folders (recursively) and guess the project's fields. ``progress``
    receives the fraction done and the name of the file being read; ``cancel`` is checked
    before each file (:class:`DiscoveryCancelled`)."""
    units: Counter[str] = Counter()
    doctors: Counter[str] = Counter()
    list_owners: Counter[str] = Counter()  # specific doctors in the Médico Familia page
    authors: Counter[str] = Counter()  # in the other doctor pages: who registered / consulted
    family: set[str] = set()
    months: set[str] = set()
    year_votes: Counter[int] = Counter()  # files per calendar year
    reports: set[str] = set()
    recognised = unused = appointments = archives = unreadable = 0
    used = active_specs()
    every = sorted(expand_paths(paths))
    for n, path in enumerate(every):
        if cancel is not None and cancel():
            raise DiscoveryCancelled
        if progress is not None:
            progress(n / len(every), path.name)
        if archive_kind(path) is not None:
            archives += 1
            continue
        try:
            with path.open("rb") as fh:
                head = fh.read(8)
        except OSError:
            unreadable += 1
            continue
        if sclinico_pdf.is_pdf(head) or path.suffix.lower() == ".csv":
            appointments += 1
            continue
        try:
            raw = read_mimuf_file(path, specs)
        except (UnreadableFileError, HeaderParseError, OSError):
            unreadable += 1
            continue
        if raw.code is None or raw.spec is None:
            unreadable += 1
            continue
        if raw.code not in used:  # still read: its header names the unit and the doctor
            unused += 1
        else:
            recognised += 1
            reports.add(raw.code)
        for value in raw.effective("unidade"):
            if value.strip() and not is_total(value):
                units[norm(value)] += 1
        for key, value in raw.pages.items():
            if _doctor_page(key) and value.strip() and not is_total(value):
                doctors[norm(value)] += 1
                if norm_text(key) == FAMILY_DOCTOR_PAGE:
                    list_owners[norm(value)] += 1
                else:
                    authors[norm(value)] += 1
        months.update(file_months(raw))
        year_votes.update(file_years(raw))
        if raw.spec.doctor_list:
            family |= _family_doctors(raw, raw.spec)

    ranked = _ranked(doctors)
    orientador = next(iter(_ranked(list_owners)), "")
    if not orientador:
        orientador = next((d for d in ranked if any(same_doctor(d, f) for f in family)), "")
    if not orientador and ranked:
        orientador = ranked[0]
    by_work = _ranked(authors)
    doctor = next((d for d in by_work if not same_doctor(d, orientador)), "")
    doctor = doctor or next(iter(by_work), "") or orientador
    periods = _span(_months_kept(months, year_votes))
    found = Discovery(
        units=_units(units),
        orientador=orientador,
        doctor=doctor,
        doctors=tuple(ranked),
        periods=periods,
        reports=frozenset(reports),
        recognised=recognised,
        unused=unused,
        appointments=appointments,
        archives=archives,
        unreadable=unreadable,
    )
    log.info(
        "folder scanned: %d export(s), %d report(s), %d unused, %d unit(s), %d doctor(s), "
        "%d other",
        recognised, len(reports), unused, len(found.units), len(ranked), unreadable,
    )  # fmt: skip
    return found
