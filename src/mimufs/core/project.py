"""A mimufs project: one folder, one DuckDB file, byte copies of every import (TECH_SPECS §4).

::

    ANA_SOUSA_USF_Exemplo_2024/
    ├── ANA_SOUSA_USF_Exemplo_2024.mimufs   # DuckDB: info, files, issues, raw_<report> tables
    ├── raw/                      # byte-identical copies: <sha256[:12]>__<original name>
    ├── exports/
    └── logs/

Each thread gets its own long-lived connection (``connect()``), so the GUI thread and worker
threads never share one, and nothing pays DuckDB's connect cost per query. ``close()`` closes
them all (the window calls it when it switches projects).

Importing a file never changes or deletes earlier data; removing a file deletes its rows from
the project tables but keeps its byte copy in ``raw/``.

Patient data stays in this folder. Nothing here logs cell values (CLAUDE.md rule 2).
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from mimufs import __version__
from mimufs.core import db, period
from mimufs.core.archives import MAX_DEPTH, ArchiveError, archive_kind, expand_paths, extract
from mimufs.core.period import Period, PeriodError
from mimufs.core.readers import java_runtime, sclinico_pdf
from mimufs.core.readers.excel import FileFormat, UnreadableFileError
from mimufs.core.readers.mimuf_header import (
    HeaderParseError,
    RawSheet,
    parse_filter,
    read_mimuf_file,
)
from mimufs.core.specs import active_specs
from mimufs.core.specs.models import (
    CoverageRule,
    MimufReportSpec,
    MonthCoverageSlots,
    ReportSpec,
    SclinicoReportSpec,
    YearSlots,
)
from mimufs.core.validation import appointments
from mimufs.core.validation import messages as M
from mimufs.core.validation.checks import check_file
from mimufs.core.validation.context import ProjectCtx
from mimufs.core.validation.result import Issue, Status, status_of, worst
from mimufs.core.validation.set_checks import (
    ReportFile,
    check_report,
    closest_doctors,
    report_doctors,
)
from mimufs.core.validation.slots import (
    Placement,
    SlotDef,
    covered_months,
    expected_slots,
    is_coverage,
    spared_months,
)

log = logging.getLogger(__name__)

SUFFIX = ".mimufs"
SCHEMA_VERSION = "1"


@cache
def checks_digest() -> str:
    """Changes whenever the checks, the readers or the report specs do (or the app version):
    a project opened by a different build checks its reports again, so stored issues never
    lag behind the rules that produced them."""
    core = Path(__file__).parent
    h = hashlib.sha256(__version__.encode())
    sources = [(core / "validation", "*.py"), (core / "readers", "*.py"),
               (core / "specs", "*.py"), (core / "specs" / "reports", "*.yaml")]  # fmt: skip
    for folder, pattern in sources:
        for f in sorted(folder.glob(pattern)):
            h.update(f.name.encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


MAX_LOG_EVENTS = 500

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key VARCHAR PRIMARY KEY, value VARCHAR);
CREATE SEQUENCE IF NOT EXISTS file_id_seq START 1;
CREATE TABLE IF NOT EXISTS files (
    file_id INTEGER PRIMARY KEY,
    sha256 VARCHAR NOT NULL,
    original_name VARCHAR NOT NULL,
    raw_path VARCHAR NOT NULL,
    report_code VARCHAR NOT NULL,
    imported_at TIMESTAMP NOT NULL,
    format VARCHAR,
    sheet_name VARCHAR,
    code_source VARCHAR,
    title VARCHAR,
    title_raw VARCHAR,
    filter_text VARCHAR,
    pages VARCHAR,          -- JSON object
    has_pages BOOLEAN,
    header VARCHAR,         -- JSON list
    header2 VARCHAR,        -- JSON list or null
    columns VARCHAR,        -- JSON list of stored raw columns (c0, c1, …)
    footer VARCHAR,         -- JSON list of removed footer rows (kept for the info card)
    n_rows INTEGER,
    max_row INTEGER,
    slot_keys VARCHAR,      -- JSON list (set by validation)
    months VARCHAR,         -- JSON list
    period VARCHAR,
    status INTEGER
);
ALTER TABLE files ADD COLUMN IF NOT EXISTS unit VARCHAR;  -- the project unit (set by validation)
CREATE SEQUENCE IF NOT EXISTS issue_id_seq START 1;
CREATE TABLE IF NOT EXISTS issues (
    issue_id INTEGER PRIMARY KEY,
    report_code VARCHAR NOT NULL,
    file_id INTEGER,
    check_id VARCHAR NOT NULL,
    severity INTEGER NOT NULL,
    message VARCHAR NOT NULL,
    location VARCHAR,
    fix_hint VARCHAR
);
ALTER TABLE issues ADD COLUMN IF NOT EXISTS rule VARCHAR;  -- message template (since 2026-12-12)
CREATE TABLE IF NOT EXISTS report_state (
    report_code VARCHAR PRIMARY KEY,
    skipped BOOLEAN NOT NULL DEFAULT FALSE,
    acknowledged_at TIMESTAMP,
    ack_digest VARCHAR,
    ack_note VARCHAR
);
CREATE TABLE IF NOT EXISTS event_log (
    ts TIMESTAMP NOT NULL,
    kind VARCHAR NOT NULL,     -- "OK" or a check id
    report_code VARCHAR,
    message VARCHAR NOT NULL
);
"""


class ProjectError(Exception):
    """A project cannot be created or opened. ``str(exc)`` is PT-PT and safe to show."""


MAX_ORIENTADORES = 3
MAX_UNITS = 3  # the main unit + 2 more


@dataclass(frozen=True)
class Orientador:
    """A médico orientador, named as in MIM@UF ("NOME: M 00000")."""

    name: str
    #: include this doctor's list in the list analysis (a later phase). Always true for the
    #: main orientador; asked for the 2nd and 3rd.
    list_analysis: bool = True


@dataclass(frozen=True)
class Unidade:
    """A further unit of the project (the main one is ``ProjectInfo.unit``), as in MIM@UF."""

    name: str
    #: include this unit's data in the analysis (a later phase); imported and checked anyway
    analysis: bool = True


@dataclass(frozen=True)
class ProjectInfo:
    unit: str
    doctor: str  # the project's author (e.g. the interno)
    periods: tuple[Period, ...]  # one range, or more when the work was interrupted
    description: str = ""
    name: str = ""
    created_at: datetime | None = None
    app_version: str = __version__
    #: up to 3, the main one first (PRD §6.2). Empty only in projects made before 2026-12-09.
    orientadores: tuple[Orientador, ...] = ()
    #: up to 2 more units; each needs its own extractions (MAX_UNITS in all)
    extra_units: tuple[Unidade, ...] = ()
    #: 01 Projeto › Definições avançadas: report code -> its months tolerance, only where the
    #: project changed the spec's default (Diogo, 2026-12-29)
    coverage: tuple[tuple[str, CoverageRule], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "periods", period.normalise(self.periods))
        object.__setattr__(self, "orientadores", normalise_orientadores(self.orientadores))
        object.__setattr__(self, "extra_units", normalise_units(self.unit, self.extra_units))

    @property
    def units(self) -> tuple[str, ...]:
        return (self.unit, *(u.name for u in self.extra_units))

    @property
    def orientador(self) -> str:
        """The main médico orientador ("" when not set)."""
        return self.orientadores[0].name if self.orientadores else ""

    @property
    def years(self) -> list[int]:
        return period.years(self.periods)

    @property
    def period_text(self) -> str:
        return period.text(self.periods)

    @property
    def title(self) -> str:
        return f"{self.unit} · {self.period_text}"


@dataclass(frozen=True)
class FileRecord:
    file_id: int
    report_code: str
    original_name: str
    sha256: str
    imported_at: datetime
    n_rows: int
    n_footer: int
    period: str
    slot_keys: tuple[str, ...]
    months: tuple[str, ...]
    status: Status
    format: str
    unit: str = ""  # the project unit the file belongs to ("" when unknown or single-unit)


@dataclass(frozen=True)
class FileHeader:
    """What a stored file had around its table (``Project.file_header``)."""

    lines: tuple[str, ...]  # the metadata block: title, filter, Páginas
    footer: tuple[str, ...]  # rows removed at import (e.g. "Total · 44"), cells joined


@dataclass(frozen=True)
class ImportOutcome:
    """What happened to one dropped file (shown in the log and the diagnostics pane)."""

    name: str
    code: str | None
    file_id: int | None  # None: not stored (unreadable, unknown, wrong report)
    status: Status
    issues: tuple[Issue, ...] = ()
    slots: tuple[str, ...] = ()  # slot labels the file filled


@dataclass(frozen=True)
class SlotState:
    slot: SlotDef
    status: Status
    file_ids: tuple[int, ...]


@dataclass(frozen=True)
class ReportState:
    code: str
    spec: ReportSpec
    status: Status
    skipped: bool
    acknowledged: bool  # a WARNING the user accepted ("Continuar mesmo assim")
    files: tuple[FileRecord, ...]
    slots: tuple[SlotState, ...]
    issues: tuple[Issue, ...]  # file and report issues, worst first

    @property
    def required_slots(self) -> tuple[SlotState, ...]:
        """The slots the report needs (optional ones, e.g. P10 Barthel, left out)."""
        return tuple(s for s in self.slots if not s.slot.optional)

    @property
    def optional_slots(self) -> tuple[SlotState, ...]:
        return tuple(s for s in self.slots if s.slot.optional)

    @property
    def filled(self) -> int:
        """Required slots with a file."""
        return sum(s.status not in (Status.PENDING, Status.SKIPPED) for s in self.required_slots)

    @property
    def available(self) -> bool:
        """False for a report the app can't import yet (SClínico, until its reader is ready)."""
        return isinstance(self.spec, MimufReportSpec) or sclinico_pdf.PDF_READER_READY

    @property
    def blocking(self) -> tuple[Issue, ...]:
        """Issues that must be fixed or acknowledged: all but the missing extractions and the
        notices (``Issue.blocks``)."""
        return tuple(i for i in self.issues if i.blocks)

    @property
    def acknowledgeable(self) -> tuple[Issue, ...]:
        """What «Continuar mesmo assim» accepts: the blocking issues and the notices (those never
        block, but the user may still accept them; Diogo, 2027-01-02)."""
        return tuple(i for i in self.issues if not i.missing)

    @property
    def missing(self) -> tuple[Issue, ...]:
        """Warnings about missing extractions (they never block, PRD §6.1)."""
        return tuple(i for i in self.issues if i.missing)

    @property
    def needs_ack(self) -> bool:
        """Warnings other than missing extractions, not yet acknowledged."""
        return self.status is Status.WARNING and bool(self.blocking) and not self.acknowledged

    @property
    def passes(self) -> bool:
        """Can phase 02 be left with this report as it is?"""
        if self.skipped:
            return True
        if self.status is Status.PENDING:
            return not self.spec.required or not self.available
        if self.status is Status.WARNING:
            return not self.needs_ack
        return self.status is Status.VALID


UNIT_COLUMN = "Unidade"
FILE_COLUMN = "Ficheiro"


def _unique(title: str, before: Sequence[str]) -> str:
    n = sum(1 for t in before if t == title)
    return f"{title} ({n + 1})" if n else title


def normalise_orientadores(items: Iterable[Orientador]) -> tuple[Orientador, ...]:
    """Trimmed names, blanks dropped, the main one always in the list analysis; at most 3."""
    kept = [Orientador(o.name.strip(), o.list_analysis) for o in items if o.name.strip()]
    if len(kept) > MAX_ORIENTADORES:
        raise ProjectError(f"No máximo {MAX_ORIENTADORES} médicos orientadores.")
    if kept:
        kept[0] = Orientador(kept[0].name, True)
    return tuple(kept)


def normalise_units(main: str, items: Iterable[Unidade]) -> tuple[Unidade, ...]:
    """Trimmed, blanks and repeats (of the main unit too) dropped; at most MAX_UNITS - 1."""
    seen = {_fold(main)}
    kept: list[Unidade] = []
    for u in items:
        name = u.name.strip()
        if name and _fold(name) not in seen:
            seen.add(_fold(name))
            kept.append(Unidade(name, u.analysis))
    if len(kept) > MAX_UNITS - 1:
        raise ProjectError(f"No máximo {MAX_UNITS} unidades.")
    return tuple(kept)


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def units_json(items: Sequence[Unidade]) -> str:
    return json.dumps([{"name": u.name, "analysis": u.analysis} for u in items],
                      ensure_ascii=False)  # fmt: skip


def units_from_json(text: str | None) -> tuple[Unidade, ...]:
    if not text:
        return ()
    return tuple(Unidade(str(u["name"]), bool(u.get("analysis", True))) for u in json.loads(text))


def orientadores_json(items: Sequence[Orientador]) -> str:
    return json.dumps([{"name": o.name, "list_analysis": o.list_analysis} for o in items],
                      ensure_ascii=False)  # fmt: skip


def coverage_json(items: Mapping[str, CoverageRule]) -> str:
    return json.dumps({code: rule.model_dump() for code, rule in sorted(items.items())})


def coverage_from_json(text: str | None) -> tuple[tuple[str, CoverageRule], ...]:
    if not text:
        return ()
    return tuple((code, CoverageRule(**rule)) for code, rule in json.loads(text).items())


def orientadores_from_json(text: str | None) -> tuple[Orientador, ...]:
    if not text:
        return ()
    return tuple(Orientador(str(o["name"]), bool(o.get("list_analysis", True)))
                 for o in json.loads(text))  # fmt: skip


def project_files(db_path: Path) -> list[Path]:
    """What "remove the project and its files" moves to the trash (PRD §6.2), existing only.

    Always the project database (and a DuckDB ``.wal`` left by a crash). The ``raw/``,
    ``exports/`` and ``logs/`` folders go too, unless another project lives in the same
    folder: they may hold that project's files, so they stay.
    """
    folder = db_path.parent
    paths = [db_path, db_path.with_name(db_path.name + ".wal")]
    others = [p for p in folder.glob(f"*{SUFFIX}") if p.name != db_path.name]
    if not others:
        paths += [folder / sub for sub in ("raw", "exports", "logs")]
    return [p for p in paths if p.exists()]


#: the professional number after a doctor's name: «NOME: M 00001» or «NOME M:00001»
_DOCTOR_NUMBER_RE = re.compile(r"[\s:]*\b[Mm]\s*:?\s*\d+\s*$")


def doctor_display(doctor: str) -> str:
    """The doctor's name without the professional number: «ANA SOUSA: M 01234» → «ANA SOUSA»."""
    return _DOCTOR_NUMBER_RE.sub("", doctor).strip(" :")


def default_name(unit: str, periods: Sequence[Period], doctor: str = "") -> str:
    """``ANA_SOUSA_USF_Exemplo_2024``: the doctor first, since several doctors of one unit
    each keep their own project; then the unit and the calendar years the periods touch."""
    parts = (doctor_display(doctor), unit, period.name_part(periods))
    base = re.sub(r"[^\w-]+", "_", "_".join(x for x in parts if x), flags=re.UNICODE)
    return base.strip("_") or "projeto"


def _table(code: str) -> str:
    return "raw_" + re.sub(r"\W", "_", code)


def _digest(issues: Iterable[Issue]) -> str:
    text = "\n".join(sorted(f"{i.check_id}|{i.file_id}|{i.message}" for i in issues))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Project:
    """An open project. Cheap to construct; all state lives in the database file."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.folder = db_path.parent
        self.raw_dir = self.folder / "raw"
        self.exports_dir = self.folder / "exports"
        self.logs_dir = self.folder / "logs"
        self._specs = active_specs()
        self._local = threading.local()
        self._connections: list[duckdb.DuckDBPyConnection] = []
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ create / open

    @classmethod
    def create(cls, folder: Path, info: ProjectInfo) -> Project:
        name = info.name or default_name(info.unit, info.periods, info.doctor)
        if not info.unit.strip():
            raise ProjectError("Indique a unidade.")
        folder = folder.expanduser()
        db_path = folder / f"{name}{SUFFIX}"
        if db_path.exists():
            raise ProjectError(f"Já existe um projeto nesta pasta: {db_path.name}.")
        try:
            for sub in ("raw", "exports", "logs"):
                (folder / sub).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ProjectError(
                f"Não foi possível criar a pasta do projeto ({exc.strerror})."
            ) from None
        project = cls(db_path)
        with project.connect() as con:
            con.execute(_SCHEMA)
            stamp = datetime.now().replace(microsecond=0)
            values = {
                "schema_version": SCHEMA_VERSION,
                "name": name,
                "unit": info.unit.strip(),
                "doctor": info.doctor.strip(),
                "orientadores": orientadores_json(info.orientadores),
                "extra_units": units_json(info.extra_units),
                "description": info.description.strip(),
                "periods": period.to_json(info.periods),
                "created_at": stamp.isoformat(),
                "app_version": __version__,
                "checks_digest": checks_digest(),
            }
            con.executemany("INSERT INTO meta VALUES (?, ?)", list(values.items()))
        log.info("project created (%d period(s))", len(info.periods))
        return project

    @classmethod
    def open(cls, path: Path) -> Project:
        path = path.expanduser()
        if path.is_dir():
            found = sorted(path.glob(f"*{SUFFIX}"))
            if not found:
                raise ProjectError("Esta pasta não tem nenhum projeto do mimufs.")
            path = found[0]
        if not path.is_file():
            raise ProjectError("O ficheiro do projeto não existe.")
        project = cls(path)
        try:
            with project.connect() as con:
                rows = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchall()
                con.execute(_SCHEMA)  # newer tables, if the project predates them
        except duckdb.Error:
            raise ProjectError("O ficheiro não é um projeto do mimufs válido.") from None
        if not rows:
            raise ProjectError("O ficheiro não é um projeto do mimufs válido.")
        project._refresh_issues()
        return project

    def _refresh_issues(self) -> None:
        """Check every report again when the stored issues came from other checks: a project
        last saved by another build, or issues stored before 2026-12-12 (they have no rule).
        Acknowledgements survive when the blocking issues come out the same."""
        digest = checks_digest()
        with self.connect() as con:
            stored = con.execute("SELECT value FROM meta WHERE key = 'checks_digest'").fetchall()
            unruled = con.execute("SELECT 1 FROM issues WHERE rule IS NULL LIMIT 1").fetchall()
        if stored and stored[0][0] == digest and not unruled:
            return
        for code in self.imported_codes():
            if code in self._specs:
                self.revalidate(code)
        with self.connect() as con:
            con.execute("INSERT OR REPLACE INTO meta VALUES ('checks_digest', ?)", [digest])

    @contextmanager
    def connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """This thread's connection to the project database (opened on first use)."""
        con: duckdb.DuckDBPyConnection | None = getattr(self._local, "con", None)
        if con is None:
            con = db.connect(self.db_path)
            self._local.con = con
            with self._lock:
                self._connections.append(con)
        yield con

    def close(self) -> None:
        """Close every connection (all threads). The project can be used again afterwards."""
        with self._lock:
            for con in self._connections:
                with suppress(duckdb.Error):
                    con.close()
            self._connections.clear()
        self._local = threading.local()

    # ------------------------------------------------------------------------ info

    @property
    def info(self) -> ProjectInfo:
        with self.connect() as con:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
        created = meta.get("created_at")
        return ProjectInfo(
            unit=meta["unit"],
            doctor=meta.get("doctor", ""),
            periods=_stored_periods(meta),
            description=meta.get("description", ""),
            name=meta.get("name", ""),
            created_at=datetime.fromisoformat(created) if created else None,
            app_version=meta.get("app_version", ""),
            orientadores=orientadores_from_json(meta.get("orientadores")),
            extra_units=units_from_json(meta.get("extra_units")),
            coverage=coverage_from_json(meta.get("coverage")),
        )

    @property
    def ctx(self) -> ProjectCtx:
        info = self.info
        return ProjectCtx(unit=info.unit, doctor=info.doctor, periods=info.periods,
                          orientadores=tuple(o.name for o in info.orientadores),
                          other_units=tuple(u.name for u in info.extra_units),
                          coverage=info.coverage)  # fmt: skip

    def adjustable_reports(self) -> list[MimufReportSpec]:
        """The reports whose months tolerance 01 Projeto › Definições avançadas may change."""
        return [s for s in self._specs.values()
                if isinstance(s, MimufReportSpec)
                and isinstance(s.slots, MonthCoverageSlots | YearSlots)
                and s.slots.adjustable]  # fmt: skip

    def coverage_rules(self) -> dict[str, CoverageRule]:
        """Every adjustable report's tolerance for this project (its own, else the spec's)."""
        ctx = self.ctx
        return {s.code: ctx.coverage_rule(s) for s in self.adjustable_reports()}

    def update_info(
        self,
        *,
        unit: str | None = None,
        doctor: str | None = None,
        description: str | None = None,
        periods: Sequence[Period] | None = None,
        orientadores: Sequence[Orientador] | None = None,
        extra_units: Sequence[Unidade] | None = None,
        coverage: Mapping[str, CoverageRule] | None = None,
        progress: Callable[[int, str], None] | None = None,
    ) -> list[str]:
        """Edit the project fields (phase 01). A changed unit, doctor, orientador or period
        re-runs every check of phase 02 (slots, V04…): the codes of the reports re-validated,
        in order (``progress`` gets each one's title). ``coverage``: the months tolerance of
        adjustable reports; a rule equal to the spec's default is not stored."""
        changes = {k: v.strip() for k, v in
                   {"unit": unit, "doctor": doctor, "description": description}.items()
                   if v is not None}  # fmt: skip
        if "unit" in changes and not changes["unit"]:
            raise ProjectError("Indique a unidade.")
        if periods is not None:
            try:
                changes["periods"] = period.to_json(period.normalise(periods))
            except PeriodError as exc:
                raise ProjectError(str(exc)) from None
        if orientadores is not None:
            changes["orientadores"] = orientadores_json(normalise_orientadores(orientadores))
        if extra_units is not None:
            main = changes.get("unit", self.info.unit)
            changes["extra_units"] = units_json(normalise_units(main, extra_units))
        if coverage is not None:
            defaults = {s.code: s.slots.coverage for s in self.adjustable_reports()
                        if isinstance(s.slots, MonthCoverageSlots | YearSlots)}  # fmt: skip
            own = {c: r for c, r in coverage.items() if c in defaults and r != defaults[c]}
            changes["coverage"] = coverage_json(own)
        with self.connect() as con:
            stored = {
                "coverage": "{}",
                **dict(con.execute("SELECT key, value FROM meta").fetchall()),
            }
            changes = {k: v for k, v in changes.items() if stored.get(k) != v}
            for key, value in changes.items():
                con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", [key, value])
        if not {"unit", "doctor", "periods", "orientadores", "extra_units", "coverage"} & set(
            changes
        ):
            return []
        log.info("project fields changed: re-validating phase 02")
        return self.revalidate_all(progress)

    # ------------------------------------------------------------------------ specs

    @property
    def specs(self) -> dict[str, ReportSpec]:
        return self._specs

    def report_codes(self) -> list[str]:
        return list(self._specs)

    # ---------------------------------------------------------------------- import

    def import_paths(
        self,
        paths: Iterable[Path],
        expected_code: str | None = None,
        progress: Callable[[int, str], None] | None = None,
        passwords: Mapping[Path, str] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> list[ImportOutcome]:
        """Import files, folders (recursively) and .zip/.7z archives. ``expected_code``: the
        report page they were dropped on (a file of another report is then refused with V02).
        ``passwords``: per encrypted archive; archives inside it try the same password.
        ``cancel`` is checked before each file: the files already stored stay, and their
        reports are re-validated as after a full import."""
        outcomes: list[ImportOutcome] = []
        touched: set[str] = set()
        with self._unpacked(paths, passwords or {}) as (files, refused):
            outcomes += refused
            for n, (path, name) in enumerate(files, start=1):
                if cancel is not None and cancel():
                    break
                if progress:
                    progress(int(100 * (n - 1) / max(len(files), 1)), name)
                outcome = self._import_one(path, expected_code, name)
                outcomes.append(outcome)
                if outcome.code and outcome.file_id is not None:
                    touched.add(outcome.code)
        report_issues: dict[str, list[Issue]] = {}
        for code in touched:
            issues = self.revalidate(code)
            report_issues[code] = [i for i in issues if i.file_id is None]
        final = [self._final_outcome(o) for o in outcomes]
        for o in final:
            self._log_outcome(o)
        for code, issues in report_issues.items():
            for issue in issues:
                self.log_event(issue.check_id, code, issue.message)
        if progress:
            progress(100, "")
        return final

    @contextmanager
    def _unpacked(
        self, paths: Iterable[Path], passwords: Mapping[Path, str]
    ) -> Iterator[tuple[list[tuple[Path, str]], list[ImportOutcome]]]:
        """The files to import as (path, name shown to the user), with archives unpacked into
        a hidden folder inside the project (deleted afterwards), and the refused archives."""
        work: Path | None = None
        files: list[tuple[Path, str]] = []
        refused: list[ImportOutcome] = []
        queue = [(p, p.name, 0, passwords.get(p)) for p in sorted(expand_paths(paths))]
        try:
            while queue:
                path, name, depth, password = queue.pop(0)
                if archive_kind(path) is None:
                    files.append((path, name))
                    continue
                if depth >= MAX_DEPTH:
                    refused.append(_rejected(name, None, "V01.archive_nested"))
                    continue
                if work is None:
                    work = Path(tempfile.mkdtemp(prefix=".a-importar-", dir=self.folder))
                dest = Path(tempfile.mkdtemp(dir=work))
                try:
                    inside = extract(path, dest, password)
                except ArchiveError as exc:
                    refused.append(_rejected(name, None, f"V01.archive_{exc.reason}"))
                    continue
                if not inside:
                    refused.append(_rejected(name, None, "V01.archive_empty"))
                for member in inside:
                    shown = f"{name} › {member.relative_to(dest).as_posix()}"
                    queue.append((member, shown, depth + 1, passwords.get(member, password)))
            files.sort(key=lambda item: item[1])
            yield files, refused
        finally:
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)

    def _import_one(self, path: Path, expected_code: str | None,
                    name: str | None = None) -> ImportOutcome:  # fmt: skip
        name = name or path.name
        try:
            data = path.read_bytes()
        except OSError:
            return _rejected(name, None, "V01.corrupt")
        if sclinico_pdf.is_pdf(data) or path.suffix.lower() == ".csv":
            return self._import_appointments(path, data, expected_code, name)
        try:
            raw = read_mimuf_file(path)
        except UnreadableFileError as exc:
            key = "V01.not_excel" if exc.reason == "not_excel" else "V01.corrupt"
            return _rejected(name, None, key)
        except HeaderParseError:
            return _rejected(name, None, "V01.no_header")
        spec = raw.spec
        if spec is None or raw.code is None:
            return _rejected(name, None, "V02.unknown", title=raw.title or raw.title_raw)
        if raw.code not in self._specs:  # a known report that projects don't use for now
            return _rejected(name, None, "V02.disabled", report=raw.code, title=spec.title)
        if expected_code and raw.code != expected_code:
            return _rejected(name, raw.code, "V02.wrong_report", found=raw.code,
                             found_title=spec.title, expected=expected_code)  # fmt: skip
        file_id = self._store(path, data, raw)
        return ImportOutcome(name, raw.code, file_id, Status.PENDING)

    def _sclinico_code(self) -> str | None:
        return next((c for c, s in self._specs.items() if isinstance(s, SclinicoReportSpec)), None)

    def _import_appointments(self, path: Path, data: bytes, expected_code: str | None,
                             name: str) -> ImportOutcome:  # fmt: skip
        """The SClínico list of appointments: a PDF (tabula, Diogo's script) or the CSV fallback."""
        code = self._sclinico_code()
        if code is None:
            return _rejected(name, None, "V02.unknown", title=path.name)
        if expected_code and expected_code != code:
            spec = self._specs[code]
            return _rejected(name, code, "V02.wrong_report", found=code,
                             found_title=spec.title, expected=expected_code)  # fmt: skip
        try:
            frame = sclinico_pdf.read_appointments(path)
        except java_runtime.JavaUnavailableError:
            return _rejected(name, code, "V01.java")
        except sclinico_pdf.SclinicoReadError as exc:
            if exc.reason == "missing_columns":
                return _rejected(name, code, "V01.appointments_csv", detail=exc.detail)
            if exc.reason == "no_table":
                return _rejected(name, code, "V01.pdf_no_table")
            return _rejected(name, code, "V01.pdf_unreadable")
        except Exception as exc:  # tabula errors; never log the message (it may quote the PDF)
            log.info("sclinico read failed (%s)", type(exc).__name__)
            return _rejected(name, code, "V01.pdf_unreadable")
        file_id = self._store_appointments(path, data, code, frame)
        return ImportOutcome(name, code, file_id, Status.PENDING)

    def _store_appointments(self, path: Path, data: bytes, code: str,
                            frame: pl.DataFrame) -> int:  # fmt: skip
        spec = self._specs[code]
        assert isinstance(spec, SclinicoReportSpec)
        copy = self._raw_copy(path, data)
        columns = list(sclinico_pdf.OUTPUT_COLUMNS)
        labels = [spec.column_labels.get(c, c) for c in columns]
        rows = frame.select(pl.col(c).cast(pl.Utf8) for c in columns).with_row_index(
            "_row", offset=1
        )
        fmt = "pdf" if sclinico_pdf.is_pdf(data) else "csv"
        with self.connect() as con:
            con.execute("BEGIN TRANSACTION")
            try:
                (file_id,) = con.execute("SELECT nextval('file_id_seq')").fetchall()[0]
                con.execute(
                    "INSERT INTO files (file_id, sha256, original_name, raw_path, report_code, "
                    "imported_at, format, code_source, title, header, columns, footer, n_rows, "
                    "max_row, status) VALUES (" + ", ".join(["?"] * 15) + ")",
                    [
                        file_id, hashlib.sha256(data).hexdigest(), path.name,
                        copy.relative_to(self.folder).as_posix(), code,
                        datetime.now().replace(microsecond=0), fmt, fmt, spec.title,
                        json.dumps(labels, ensure_ascii=False), json.dumps(columns), "[]",
                        frame.height, frame.height, int(Status.PENDING),
                    ],
                )  # fmt: skip
                self._store_rows(con, _table(code), file_id, rows, columns)
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        return int(file_id)

    def _raw_copy(self, path: Path, data: bytes) -> Path:
        sha = hashlib.sha256(data).hexdigest()
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        copy = self.raw_dir / f"{sha[:12]}__{path.name}"
        if not copy.exists():
            shutil.copyfile(path, copy)  # byte-identical (CLAUDE.md rule 4)
        return copy

    def _store(self, path: Path, data: bytes, raw: RawSheet) -> int:
        sha = hashlib.sha256(data).hexdigest()
        copy = self._raw_copy(path, data)
        assert raw.code is not None
        table = _table(raw.code)
        columns = [c for c in raw.rows.columns if c != "_row"]
        with self.connect() as con:
            con.execute("BEGIN TRANSACTION")
            try:
                (file_id,) = con.execute("SELECT nextval('file_id_seq')").fetchall()[0]
                con.execute(
                    "INSERT INTO files (file_id, sha256, original_name, raw_path, report_code, "
                    "imported_at, format, sheet_name, code_source, title, title_raw, filter_text, "
                    "pages, has_pages, header, header2, columns, footer, n_rows, max_row, "
                    "status) VALUES (" + ", ".join(["?"] * 21) + ")",
                    [
                        file_id, sha, path.name, copy.relative_to(self.folder).as_posix(),
                        raw.code, datetime.now().replace(microsecond=0), str(raw.format),
                        raw.sheet_name, raw.code_source, raw.title, raw.title_raw,
                        raw.filter_text, json.dumps(raw.pages, ensure_ascii=False),
                        raw.has_pages, json.dumps(raw.header, ensure_ascii=False),
                        json.dumps(raw.header2, ensure_ascii=False) if raw.header2 else None,
                        json.dumps(columns), json.dumps(raw.footer_rows, ensure_ascii=False),
                        raw.n_rows, raw.max_row, int(Status.PENDING),
                    ],
                )  # fmt: skip
                self._store_rows(con, table, file_id, raw.rows, columns)
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        return int(file_id)

    @staticmethod
    def _store_rows(con: duckdb.DuckDBPyConnection, table: str, file_id: int,
                    rows: pl.DataFrame, columns: list[str]) -> None:  # fmt: skip
        """Every source column as VARCHAR + file_id + row_num (TECH_SPECS §4.2 raw_<report>)."""
        con.execute(f'CREATE TABLE IF NOT EXISTS "{table}" (file_id INTEGER, row_num INTEGER)')
        existing = {r[0] for r in con.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?", [table]
        ).fetchall()}  # fmt: skip
        for col in columns:
            if col not in existing:
                con.execute(f'ALTER TABLE "{table}" ADD COLUMN "{col}" VARCHAR')
        frame = rows.select(
            pl.lit(file_id, pl.Int32).alias("file_id"),
            pl.col("_row").cast(pl.Int32).alias("row_num"),
            *[pl.col(c) for c in columns],
        )
        con.register("incoming", frame.to_arrow())
        try:
            con.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM incoming')
        finally:
            con.unregister("incoming")

    def remove_file(self, file_id: int) -> None:
        """Remove a file from the project (its byte copy stays in raw/)."""
        with self.connect() as con:
            row = con.execute(
                "SELECT report_code, original_name FROM files WHERE file_id = ?", [file_id]
            ).fetchall()
            if not row:
                return
            code, name = row[0]
            con.execute(f'DELETE FROM "{_table(code)}" WHERE file_id = ?', [file_id])
            con.execute("DELETE FROM files WHERE file_id = ?", [file_id])
        self.revalidate(code)
        self.log_event("OK", code, f"{name} removido do projeto.")

    # ------------------------------------------------------------------ validation

    def load_sheet(self, file_id: int) -> RawSheet:
        """Rebuild the parsed sheet of a stored file (for re-validation and staging)."""
        with self.connect() as con:
            cur = con.execute("SELECT * FROM files WHERE file_id = ?", [file_id])
            names = [d[0] for d in cur.description]
            rec = dict(zip(names, cur.fetchall()[0], strict=True))
            columns: list[str] = json.loads(rec["columns"])
            select = ", ".join(f'"{c}"' for c in columns)
            table = _table(rec["report_code"])
            sql = (
                f"SELECT {select + ', ' if select else ''}row_num AS _row "
                f'FROM "{table}" WHERE file_id = ? ORDER BY row_num'
            )
            frame = con.sql(sql, params=[file_id]).pl()  # relation → Polars, no extra copy
        frame = frame.with_columns(
            *[pl.col(c).cast(pl.Utf8) for c in columns], pl.col("_row").cast(pl.UInt32)
        )
        spec = self._specs.get(rec["report_code"])
        return RawSheet(
            code=rec["report_code"],
            code_source=rec["code_source"],
            title=rec["title"],
            title_raw=rec["title_raw"],
            filter_text=rec["filter_text"],
            filter=parse_filter(rec["filter_text"]),
            pages=json.loads(rec["pages"]),
            has_pages=bool(rec["has_pages"]),
            header=tuple(json.loads(rec["header"])),
            header2=tuple(json.loads(rec["header2"])) if rec["header2"] else None,
            rows=frame,
            footer_rows=tuple(tuple(r) for r in json.loads(rec["footer"] or "[]")),
            max_row=int(rec["max_row"]),
            format=FileFormat(rec["format"]),
            sheet_name=rec["sheet_name"] or "",
            source_sha256=rec["sha256"],
            spec=spec if isinstance(spec, MimufReportSpec) else None,
        )

    def file_header(self, file_id: int) -> FileHeader:
        """A stored MIM@UF file's metadata block, rebuilt line by line as the export shows it
        (title, filter, Páginas), and the footer rows removed at import. Empty for files
        without one (the SClínico list). The byte copy in ``raw/`` stays the original."""
        with self.connect() as con:
            rec = con.execute(
                "SELECT title_raw, filter_text, pages, has_pages, footer FROM files "
                "WHERE file_id = ?", [file_id]
            ).fetchall()  # fmt: skip
        if not rec or not rec[0][0]:
            return FileHeader((), ())
        title_raw, filter_text, pages_json, has_pages, footer_json = rec[0]
        lines = [html.unescape(title_raw)]
        if filter_text:
            lines += ["Filtro do relatório:", filter_text]
        if has_pages:
            pages: dict[str, str] = json.loads(pages_json or "{}")
            lines += ["Páginas:", *(f"{key}: {value}" for key, value in pages.items())]
        footer = tuple(
            " · ".join(str(cell) for cell in row if cell not in (None, ""))
            for row in json.loads(footer_json or "[]")
        )
        return FileHeader(tuple(lines), tuple(f for f in footer if f))

    def file_table(self, file_id: int) -> tuple[list[str], pl.DataFrame]:
        """The data rows of a stored file as imported (no metadata block, no footer), with a
        readable name per column: the table of a file shown on its report. Every value is
        text."""
        with self.connect() as con:
            rec = con.execute(
                "SELECT report_code, header, header2, columns FROM files WHERE file_id = ?",
                [file_id],
            ).fetchall()
            if not rec:
                return [], pl.DataFrame()
            code, header_json, header2_json, columns_json = rec[0]
            columns: list[str] = json.loads(columns_json)
            if not columns:
                return [], pl.DataFrame()
            select = ", ".join(f'"{c}"' for c in columns)
            frame = con.sql(
                f'SELECT {select} FROM "{_table(code)}" WHERE file_id = ? ORDER BY row_num',
                params=[file_id],
            ).pl()
        header: list[str] = json.loads(header_json or "[]")
        header2: list[str] = json.loads(header2_json) if header2_json else []
        labels = []
        for n, column in enumerate(columns):
            at = int(column[1:]) if re.fullmatch(r"c\d+", column) else n
            parts = [h[at] for h in (header, header2) if at < len(h) and h[at]]
            labels.append(" · ".join(dict.fromkeys(parts)) or column)
        return labels, frame.with_columns(pl.all().cast(pl.Utf8))

    def report_table(self, code: str) -> tuple[list[str], pl.DataFrame]:
        """Every file of a report joined into one table, as imported, each row with the
        ``Unidade`` it came from (and its file). Columns are matched by title; a column only
        some files have is empty in the others. This is what the later phases build on."""
        titles: list[str] = [UNIT_COLUMN, FILE_COLUMN]
        frames: list[pl.DataFrame] = []
        main = self.info.unit
        for f in self.files(code):
            labels, frame = self.file_table(f.file_id)
            if not labels:
                continue
            # titles repeat in some exports (two untitled columns…): keep them apart
            unique = [_unique(t, [UNIT_COLUMN, FILE_COLUMN, *labels[:n]])
                      for n, t in enumerate(labels)]  # fmt: skip
            frame = frame.rename(dict(zip(frame.columns, unique, strict=True)))
            frames.append(frame.select(
                pl.lit(f.unit or main).alias(UNIT_COLUMN),
                pl.lit(f.original_name).alias(FILE_COLUMN),
                pl.all(),
            ))  # fmt: skip
            titles += [t for t in unique if t not in titles]
        if not frames:
            return [], pl.DataFrame()
        joined = pl.concat(frames, how="diagonal")
        return titles, joined.select(titles)

    def load_appointments(self, file_id: int) -> pl.DataFrame:
        """A stored SClínico list, typed again (``data``/``data_nascimento`` as dates)."""
        _labels, frame = self.file_table(file_id)
        return sclinico_pdf.typed(frame)

    def revalidate(self, code: str) -> list[Issue]:
        """Run every check for one report and store the results."""
        spec = self._specs.get(code)
        ctx = self.ctx
        with self.connect() as con:
            rows = con.execute(
                "SELECT file_id, original_name, sha256 FROM files WHERE report_code = ? "
                "ORDER BY file_id", [code]
            ).fetchall()  # fmt: skip
        file_issues: list[Issue] = []
        report_files: list[ReportFile] = []
        placements: dict[int, Placement] = {}
        units: dict[int, str] = {}
        if isinstance(spec, MimufReportSpec):
            for file_id, name, sha in rows:
                raw = self.load_sheet(file_id)
                result = check_file(raw, spec, ctx, name, file_id)
                file_issues += result.issues
                placements[file_id] = result.placement
                units[file_id] = result.unit
                report_files.append(
                    ReportFile(file_id, name, sha, raw, result.placement, result.unit)
                )
            report_issues = check_report(spec, report_files, ctx)
        else:
            stored = [
                appointments.AppointmentFile(file_id, name, sha, self.load_appointments(file_id))
                for file_id, name, sha in rows
            ]
            for f in stored:
                found, placements[f.file_id] = appointments.check_file(f, ctx)
                file_issues += found
            report_issues = appointments.check_report(stored, placements, ctx)
        issues = file_issues + report_issues
        with self.connect() as con:
            con.execute("BEGIN TRANSACTION")
            con.execute("DELETE FROM issues WHERE report_code = ?", [code])
            for issue in issues:
                con.execute(
                    "INSERT INTO issues (issue_id, report_code, file_id, check_id, severity, "
                    "message, location, fix_hint, rule) "
                    "VALUES (nextval('issue_id_seq'), ?, ?, ?, ?, ?, ?, ?, ?)",
                    [code, issue.file_id, issue.check_id, int(issue.severity), issue.message,
                     issue.location, issue.fix_hint, issue.rule or None],
                )  # fmt: skip
            for file_id, placement in placements.items():
                own = [i for i in issues if i.file_id == file_id]
                con.execute(
                    "UPDATE files SET slot_keys = ?, months = ?, period = ?, status = ?, "
                    "unit = ? WHERE file_id = ?",
                    [json.dumps(placement.slot_keys), json.dumps(placement.months),
                     placement.period, int(status_of(own)), units.get(file_id) or None, file_id],
                )  # fmt: skip
            con.execute("COMMIT")
        return issues

    def revalidate_all(self, progress: Callable[[int, str], None] | None = None) -> list[str]:
        """Re-run every check of every imported report; their codes, in order."""
        codes = self.imported_codes()
        for n, code in enumerate(codes):
            if progress:
                spec = self._specs.get(code)
                progress(int(100 * n / len(codes)), spec.nav_title if spec else code)
            self.revalidate(code)
        if progress:
            progress(100, "")
        return codes

    def imported_codes(self) -> list[str]:
        with self.connect() as con:
            rows = con.execute("SELECT DISTINCT report_code FROM files").fetchall()
        return sorted(r[0] for r in rows)

    # ------------------------------------------------------------- user decisions

    def set_skipped(self, code: str, skipped: bool) -> None:
        """Skip an optional report (⚪ dashed); it then never blocks the gate."""
        spec = self._specs[code]
        if skipped and spec.required:
            raise ProjectError("Este relatório é obrigatório e não pode ser dispensado.")
        with self.connect() as con:
            con.execute(
                "INSERT INTO report_state (report_code, skipped) VALUES (?, ?) "
                "ON CONFLICT (report_code) DO UPDATE SET skipped = excluded.skipped",
                [code, skipped],
            )
        self.log_event("OK", code, "Relatório dispensado." if skipped else "Relatório retomado.")

    def acknowledge(self, code: str, note: str = "") -> None:
        """ "Continuar mesmo assim": accept the report's current warnings (recorded, PRD §6.1)."""
        state = self.report_state(code)
        if state.status is Status.ERROR:
            raise ProjectError("Há erros por corrigir: não é possível continuar mesmo assim.")
        digest = _digest(state.acknowledgeable)
        with self.connect() as con:
            con.execute(
                "INSERT INTO report_state (report_code, acknowledged_at, ack_digest, ack_note) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (report_code) DO UPDATE SET "
                "acknowledged_at = excluded.acknowledged_at, ack_digest = excluded.ack_digest, "
                "ack_note = excluded.ack_note",
                [code, datetime.now().replace(microsecond=0), digest, note],
            )
        n = len(state.acknowledgeable)
        self.log_event(
            "OK", code, f"Avisos confirmados pelo utilizador ({n}): continuar mesmo assim."
        )

    def family_doctors(self, code: str = "P01.01.L01") -> list[str]:
        """Every family doctor named in a doctor-list report's files, as MIM@UF writes them."""
        spec = self._specs.get(code)
        if not isinstance(spec, MimufReportSpec):
            return []
        files = [
            ReportFile(
                f.file_id,
                f.original_name,
                f.sha256,
                self.load_sheet(f.file_id),
                Placement(f.slot_keys, f.months, f.period),
                f.unit,
            )
            for f in self.files(code)
        ]
        return sorted(report_doctors(spec, files))

    def doctor_candidates(self, code: str = "P01.01.L01", n: int = 3) -> list[str]:
        """Doctors of a doctor-list report, most like the main orientador first (S05)."""
        return closest_doctors(self.info.orientador, self.family_doctors(code), n)

    # ------------------------------------------------------------------- read state

    def files(self, code: str | None = None) -> list[FileRecord]:
        sql = ("SELECT file_id, report_code, original_name, sha256, imported_at, n_rows, "
               "footer, period, slot_keys, months, status, format, unit FROM files")  # fmt: skip
        params: list[Any] = []
        if code:
            sql += " WHERE report_code = ?"
            params.append(code)
        with self.connect() as con:
            rows = con.execute(sql + " ORDER BY file_id", params).fetchall()
        return [
            FileRecord(
                file_id=r[0],
                report_code=r[1],
                original_name=r[2],
                sha256=r[3],
                imported_at=r[4],
                n_rows=r[5] or 0,
                n_footer=len(json.loads(r[6] or "[]")),
                period=r[7] or "",
                slot_keys=tuple(json.loads(r[8] or "[]")),
                months=tuple(json.loads(r[9] or "[]")),
                status=Status(r[10] or 0),
                format=r[11],
                unit=r[12] or "",
            )
            for r in rows
        ]

    def issues(self, code: str) -> list[Issue]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT check_id, severity, message, location, fix_hint, file_id, rule "
                "FROM issues WHERE report_code = ? ORDER BY severity DESC, issue_id", [code]
            ).fetchall()  # fmt: skip
        return [Issue(r[0], Status(r[1]), r[2], r[3], r[4], r[5], r[6] or "") for r in rows]

    def report_state(self, code: str) -> ReportState:
        spec = self._specs[code]
        files = tuple(self.files(code))
        issues = tuple(self.issues(code))
        with self.connect() as con:
            st = con.execute(
                "SELECT skipped, ack_digest FROM report_state WHERE report_code = ?", [code]
            ).fetchall()  # fmt: skip
        skipped = bool(st and st[0][0])
        ack_digest = st[0][1] if st else None
        slots = tuple(_slot_states(spec, files, self.ctx))
        if skipped and not files:
            status = Status.SKIPPED
        elif not files:
            status = Status.PENDING
        else:
            status = worst([*(f.status for f in files), status_of(issues)])
        # Acknowledgements cover the issues that are not missing extractions; some older ones
        # covered every issue, or only those that block. A notice-only report never counts as
        # acknowledged by the empty digest (it had no button before 2027-01-02).
        blocks = [i for i in issues if i.blocks]
        accepted = {_digest(i for i in issues if not i.missing), _digest(issues)}
        if blocks:
            accepted.add(_digest(blocks))
        acknowledged = status is Status.WARNING and ack_digest in accepted
        return ReportState(code, spec, status, skipped and not files, acknowledged, files,
                           slots, issues)  # fmt: skip

    def overview(self) -> dict[str, ReportState]:
        return {code: self.report_state(code) for code in self._specs}

    # ----------------------------------------------------------------------- event log

    def log_event(self, kind: str, code: str | None, message: str) -> None:
        with self.connect() as con:
            con.execute(
                "INSERT INTO event_log VALUES (?, ?, ?, ?)",
                [datetime.now().replace(microsecond=0), kind, code, message],
            )

    def events(self, limit: int = MAX_LOG_EVENTS) -> list[tuple[datetime, str, str | None, str]]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT ts, kind, report_code, message FROM event_log ORDER BY ts DESC, rowid DESC "
                "LIMIT ?", [limit]
            ).fetchall()  # fmt: skip
        return [(r[0], r[1], r[2], r[3]) for r in reversed(rows)]

    def _final_outcome(self, outcome: ImportOutcome) -> ImportOutcome:
        if outcome.file_id is None or outcome.code is None:
            return outcome
        state_issues = [i for i in self.issues(outcome.code) if i.file_id == outcome.file_id]
        rec = next((f for f in self.files(outcome.code) if f.file_id == outcome.file_id), None)
        spec = self._specs[outcome.code]
        labels: tuple[str, ...] = ()
        if rec is not None and isinstance(spec, MimufReportSpec):
            by_key = {
                s.key: f"{s.label} ({s.unit})" if s.unit else s.label
                for s in expected_slots(spec, self.ctx)
            }
            labels = tuple(by_key.get(k, k) for k in rec.slot_keys)
        status = rec.status if rec else Status.PENDING
        return ImportOutcome(outcome.name, outcome.code, outcome.file_id, status,
                             tuple(state_issues), labels)  # fmt: skip

    def _log_outcome(self, o: ImportOutcome) -> None:
        if o.status in (Status.VALID, Status.PENDING) and not o.issues:
            slots = f" · {', '.join(o.slots)}" if o.slots else ""
            self.log_event("OK", o.code, f"{o.name} importado{slots}.")
            return
        for issue in o.issues:
            self.log_event(issue.check_id, o.code, f"{o.name} · {issue.message}")


# ----------------------------------------------------------------------------- helpers


def _rejected(name: str, code: str | None, template: str, **values: object) -> ImportOutcome:
    message, hint = M.text(template, **values)
    issue = Issue(template.split(".")[0], Status.ERROR, message, name, hint, rule=template)
    return ImportOutcome(name, code, None, Status.ERROR, (issue,))


def _stored_periods(meta: dict[str, str]) -> tuple[Period, ...]:
    if "periods" in meta:
        return period.from_json(meta["periods"])
    # Projects made before periods existed stored calendar years.
    return tuple(Period.year(y) for y in json.loads(meta["years"]))


def _slot_states(spec: ReportSpec, files: Sequence[FileRecord], ctx: ProjectCtx) -> list[SlotState]:
    if not isinstance(spec, MimufReportSpec):
        ids = tuple(f.file_id for f in files)
        status = worst((f.status for f in files), Status.PENDING)
        text = ctx.period_text
        return [SlotState(SlotDef(text, text, ctx.years[0], tuple(ctx.months)), status, ids)]
    out = []
    coverage = is_coverage(spec)
    slots = expected_slots(spec, ctx)
    spared: set[tuple[str, str]] = set()  # (unit, month) no longer needed: min_months met
    if coverage:
        for unit in {s.unit for s in slots}:
            mine = [f for f in files if not unit or f.unit == unit]
            done = {m for f in mine for m in covered_months(spec, f.months, ctx)}
            in_unit = [s for s in slots if s.unit == unit]
            spared |= {(unit, m) for m in spared_months(spec, ctx, in_unit, done)}
    for slot in slots:
        if coverage:
            # quarters/months of a coverage report: filled by whichever files cover its months
            covering = [
                f for f in files
                if covered_months(spec, f.months, ctx) & set(slot.months)
                and (not slot.unit or f.unit == slot.unit)
            ]  # fmt: skip
            covered = {m for f in covering for m in covered_months(spec, f.months, ctx)}
            covered &= set(slot.months)
            status = worst((f.status for f in covering), Status.PENDING)
            rest = {m for m in slot.months if (slot.unit, m) not in spared}
            if covering and not rest <= covered:
                status = max(status, Status.WARNING)  # partly covered: "incompleto"
            if not covering and not rest:
                slot = replace(slot, optional=True)  # a month min_months spares
            out.append(SlotState(slot, status, tuple(f.file_id for f in covering)))
            continue
        in_slot = [f for f in files if slot.key in f.slot_keys]
        status = worst((f.status for f in in_slot), Status.PENDING)
        out.append(SlotState(slot, status, tuple(f.file_id for f in in_slot)))
    return out


__all__ = [
    "MAX_ORIENTADORES",
    "MAX_UNITS",
    "SUFFIX",
    "FileRecord",
    "ImportOutcome",
    "Orientador",
    "Project",
    "ProjectError",
    "ProjectInfo",
    "ReportState",
    "SlotState",
    "Unidade",
    "default_name",
    "doctor_display",
]
