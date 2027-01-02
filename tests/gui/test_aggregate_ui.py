"""Phase 03 Agregação in the project view (PRD §6.4): locked until the gate passes, then
"Construir dataset" (build in a worker, progress, cancel, the tables, summary, J01–J04, export)
and the "Tipos de consulta" placeholder.

The core is replaced by a fake here (``FakeCore``), so these tests check the GUI only; the real
build is covered by the core tests and by ``test_gate_unlocks_after_a_complete_import``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest
from PySide6.QtWidgets import QLabel, QWidget
from pytestqt.qtbot import QtBot

from mimufs.core import aggregate as agg
from mimufs.core.dictionaries import Dictionaries
from mimufs.core.period import Period
from mimufs.core.project import Project, ProjectInfo
from mimufs.core.validation.result import Issue, Status
from mimufs.gui import strings_pt as S
from mimufs.gui.aggregate_page import BuildPage, build_status
from mimufs.gui.main_window import MainWindow
from mimufs.gui.project_view import ProjectView
from mimufs.gui.report_page import IssueCard
from mimufs.settings import SettingsStore
from tests.fixtures import make_fixtures as mf

pytestmark = pytest.mark.gui
INFO = ProjectInfo(
    unit=mf.UNIT,
    doctor=mf.PROJECT_DOCTOR,
    orientadores=mf.ORIENTADORES,
    periods=(Period.year(mf.YEAR),),
)
BUILD = ("aggregate", "build")
TYPES = ("aggregate", "types")
TABLES = (
    agg.TableSummary("utentes", "Utentes", "patients", 120, 9),
    agg.TableSummary("problemas", "Problemas", "event", 300, 5),
    agg.TableSummary("indicadores", "Indicadores", "aggregate", 12, 6),
)
RESULT = agg.BuildResult(
    built_at=datetime(2026, 12, 18, 9, 30),
    tables=TABLES,
    column_groups={"dem": 5, "icpc": 4},
    missing_pct={"dem": 0.0, "icpc": 12.5},
    issues=(
        Issue(
            "J02",
            Status.WARNING,
            "3 utentes não estão na lista de inscritos.",
            fix_hint="Confirme a extração de Inscritos › Utente.",
        ),
    ),
    status=Status.WARNING,
    stale=False,
)


class FakeCore:
    """Stands in for ``core.aggregate``: what the GUI calls, and with what."""

    def __init__(self) -> None:
        self.ready = True
        self.reasons: list[str] = []
        self.last: agg.BuildResult | None = None
        self.result = RESULT
        self.wait_for_cancel = False
        self.exports: list[bool] = []
        self.csv_exports: list[tuple[Path | None, bool]] = []
        self.frames: list[tuple[str, int | None]] = []

    def can_build(self, _project: Project) -> tuple[bool, list[str]]:
        return self.ready, self.reasons

    def last_build(self, _project: Project) -> agg.BuildResult | None:
        return self.last

    def build_dataset(
        self,
        _project: Project,
        progress: Callable[[float, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> agg.BuildResult:
        assert progress is not None
        assert cancel is not None
        progress(0.5, "A juntar os relatórios…")
        deadline = time.monotonic() + 10
        while self.wait_for_cancel and time.monotonic() < deadline:
            if cancel():
                raise agg.BuildCancelled
            time.sleep(0.01)
        self.last = self.result
        return self.result

    def table_frame(self, _project: Project, name: str, limit: int | None = None) -> pl.DataFrame:
        self.frames.append((name, limit))
        return pl.DataFrame({"utente": [str(n) for n in range(60)], "dem_idade": list(range(60))})

    def export_xlsx(
        self,
        project: Project,
        path: Path | None = None,
        include_names: bool = False,
        progress: Callable[[float, str], None] | None = None,
    ) -> Path:
        self.exports.append(include_names)
        if progress is not None:
            progress(1.0, "")
        return path or project.folder / "exports" / "agregacao.xlsx"

    def export_csv(
        self,
        project: Project,
        folder: Path | None = None,
        include_names: bool = False,
        progress: Callable[[float, str], None] | None = None,
    ) -> Path:
        self.csv_exports.append((folder, include_names))
        if progress is not None:
            progress(1.0, "")
        target = folder or project.folder / "exports" / "agregacao_csv"
        target.mkdir(parents=True, exist_ok=True)
        return target


@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> FakeCore:
    fake = FakeCore()
    for name in ("can_build", "last_build", "build_dataset", "table_frame", "export_xlsx",
                 "export_csv"):  # fmt: skip
        monkeypatch.setattr(agg, name, getattr(fake, name))
    return fake


@pytest.fixture
def view(qtbot: QtBot, tmp_path: Path, core: FakeCore) -> ProjectView:
    win = MainWindow(SettingsStore(tmp_path / "settings.json"), Dictionaries(tmp_path / "dic"))
    qtbot.addWidget(win)
    win.show()
    return win.show_project(Project.create(tmp_path / "p", INFO))


def texts(widget: QWidget) -> list[str]:
    return [w.text() for w in widget.findChildren(QLabel)]


def build_and_wait(qtbot: QtBot, page: BuildPage) -> None:
    assert page.build_button is not None
    page.build_button.click()
    qtbot.waitUntil(lambda: page.running is None, timeout=10_000)


def current_page(view: ProjectView) -> QWidget | None:
    return view.stack.currentWidget().widget()  # type: ignore[attr-defined, no-any-return]


# ------------------------------------------------------------------------------ lock


def test_phase_03_is_locked_until_the_gate_passes(view: ProjectView, core: FakeCore) -> None:
    core.ready = False
    core.reasons = ["Inscritos › Utente: por importar."]
    view.refresh()
    items = view.stepbar.items
    assert items["03"].state == "locked"
    assert view.substeps("03") == [BUILD, TYPES]  # "Saídas da lista" is on hold
    view.select(BUILD)
    assert current_page(view) is view.locked_page
    shown = texts(view.locked_page)
    assert S.PHASE_LOCKED_AGGREGATE in shown
    assert "Inscritos › Utente: por importar." in shown
    assert view.items[BUILD].toolTip(0).endswith(S.STATUS_LOCKED)
    # the gate passes: 03 opens on "Construir dataset", never built
    core.ready, core.reasons = True, []
    view.refresh()
    assert items["03"].state == "pend"
    assert items["03"].state_label.text() == S.PHASE_STATE["pend"]
    assert not items["03"].icon.pixmap().isNull()  # icon + colour + label (rule 7)
    assert current_page(view) is view.build_page
    page = view.build_page
    assert page.build_button is not None
    assert page.build_button.text() == S.AGG_BUILD
    assert S.AGG_WHAT in texts(page)
    assert not view.pane.isVisible()
    # later phases stay locked, with their own message
    view.select(("locked", "04", "0"))
    assert S.PHASE_LOCKED_SOON in texts(view.locked_page)


def test_types_placeholder_blocks_nothing(view: ProjectView) -> None:
    view.select(TYPES)
    assert current_page(view) is view.types_page
    shown = texts(view.types_page)
    assert S.AGG_TYPES_TITLE in shown
    assert S.AGG_TYPES_SOON in shown
    assert view.items[TYPES].toolTip(0).endswith(S.PHASE_STATE["pend"])
    assert view.next.isEnabled()
    assert view.position.text() == S.SUBSTEP_OF.format(n=2, total=2)


# ----------------------------------------------------------------------------- build


def test_without_the_appointments_list_the_page_says_what_is_left_out(
    qtbot: QtBot, view: ProjectView, core: FakeCore
) -> None:
    view.select(BUILD)
    page = view.build_page
    assert S.AGG_NO_APPOINTMENTS_BEFORE in texts(page)  # no Lista de consultas imported
    core.result = replace(RESULT, skipped=("appointments",))
    build_and_wait(qtbot, page)
    shown = texts(page)
    assert S.AGG_NO_APPOINTMENTS in shown
    assert S.AGG_NO_APPOINTMENTS_BEFORE not in shown
    core.result = RESULT  # with the list: no note
    build_and_wait(qtbot, page)
    assert S.AGG_NO_APPOINTMENTS not in texts(page)


def test_build_shows_the_tables_summary_and_diagnostics(
    qtbot: QtBot, view: ProjectView, core: FakeCore
) -> None:
    view.select(BUILD)
    page = view.build_page
    progress: list[int] = []
    page.progress.valueChanged.connect(progress.append)
    build_and_wait(qtbot, page)
    assert 50 in progress
    assert view.build is RESULT
    assert not view.busy
    items = view.stepbar.items
    assert items["03"].state == "warn"  # the build's own status (a J02 warning)
    assert view.items[BUILD].toolTip(0).endswith(S.PHASE_STATE["warn"])
    shown = texts(page)
    assert f"{S.STATUS_WARNING} · {S.AGG_BUILT_AT.format(date='18/12/2026', time='09:30')}" in shown
    assert S.AGG_STALE not in shown
    assert S.AGG_TABLES.format(n=3) in shown
    table = page.table_list
    assert table is not None
    assert table.rowCount() == 3
    assert [table.item(r, 0).text() for r in range(3)] == ["Utentes", "Problemas", "Indicadores"]
    assert table.item(0, 1).text() == S.AGG_KINDS["patients"]
    assert table.item(1, 2).text() == "300"
    # summary: columns and % missing by group
    assert S.AGG_SUMMARY_PATIENTS.format(rows="120", cols="9") in shown
    assert S.AGG_GROUPS["icpc"] in shown
    assert "12,5 %" in shown
    # join diagnostics, like the report pages' issue lists
    (card,) = page.findChildren(IssueCard)
    assert "3 utentes não estão na lista de inscritos." in texts(card)
    assert f"{S.SEVERITY_WARNING} J02" in texts(card)
    # a table opens as a preview (first rows only)
    assert page.preview is None
    table.selectRow(1)
    assert core.frames == [("problemas", 50)]
    assert page.preview is not None
    assert page.preview.model.rowCount() == 60
    assert S.TABLE_PREVIEW.format(shown=60, rows="300", cols=5) in texts(page.preview)
    # it stays open when the page is shown again
    view.refresh()
    assert view.build_page.preview is not None
    assert view.build_page.build_button is not None
    assert view.build_page.build_button.text() == S.AGG_REBUILD


def test_last_build_is_shown_when_the_project_opens(
    qtbot: QtBot, tmp_path: Path, core: FakeCore
) -> None:
    core.last = replace(RESULT, status=Status.VALID, issues=())
    win = MainWindow(SettingsStore(tmp_path / "settings.json"), Dictionaries(tmp_path / "dic"))
    qtbot.addWidget(win)
    view = win.show_project(Project.create(tmp_path / "p", INFO))
    assert view.stepbar.items["03"].state == "ok"
    view.select(BUILD)
    page = view.build_page
    assert page.table_list is not None
    assert page.table_list.rowCount() == 3
    assert S.AGG_DIAGNOSTICS_OK in texts(page)


def test_stale_build_is_flagged_in_amber(view: ProjectView, core: FakeCore) -> None:
    core.last = replace(RESULT, status=Status.VALID, issues=(), stale=True)
    view.refresh()
    assert build_status(core.last) is Status.WARNING
    item = view.stepbar.items["03"]
    assert item.state == "warn"
    assert item.state_label.text() == f"{S.PHASE_STATE['warn']} · {S.AGG_STALE_SHORT}"
    view.select(BUILD)
    assert S.AGG_STALE in texts(view.build_page)
    assert view.build_page.build_button is not None
    assert view.build_page.build_button.text() == S.AGG_REBUILD


def test_cancel_keeps_the_previous_state(qtbot: QtBot, view: ProjectView, core: FakeCore) -> None:
    core.wait_for_cancel = True
    view.select(BUILD)
    page = view.build_page
    assert page.build_button is not None
    page.build_button.click()
    assert page.running == "build"
    assert page.busy_box.isVisible()
    assert view.busy  # no import while building
    assert not view.drop.button.isEnabled()
    assert not page.build_button.isEnabled()
    qtbot.waitUntil(lambda: page.busy_label.text() == "A juntar os relatórios…", timeout=5000)
    page.cancel_button.click()
    qtbot.waitUntil(lambda: page.running is None, timeout=10_000)
    assert not page.busy_box.isVisible()
    assert not view.busy
    assert view.drop.button.isEnabled()
    assert view.build is None
    assert S.AGG_CANCELLED in texts(page)
    assert page.build_button is not None
    assert page.build_button.text() == S.AGG_BUILD
    assert view.stepbar.items["03"].state == "pend"


def test_build_failure_is_explained(
    qtbot: QtBot, view: ProjectView, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> agg.BuildResult:
        raise RuntimeError("boom")

    monkeypatch.setattr(agg, "build_dataset", broken)
    view.select(BUILD)
    build_and_wait(qtbot, view.build_page)
    assert S.AGG_FAILED_BODY.format(error="RuntimeError") in texts(view.build_page)
    assert not view.busy


# ---------------------------------------------------------------------------- export


def test_export_writes_the_workbook_and_shows_it(
    qtbot: QtBot, view: ProjectView, core: FakeCore
) -> None:
    core.last = RESULT
    view.refresh()
    view.select(BUILD)
    page = view.build_page
    assert page.names_box is not None
    assert not page.names_box.isChecked()  # names stay out by default
    assert page.export_button is not None
    page.export_button.click()
    qtbot.waitUntil(lambda: page.running is None, timeout=10_000)
    assert core.exports == [False]
    expected = view.project.folder / "exports" / "agregacao.xlsx"
    assert page.exported == expected
    assert S.AGG_EXPORTED.format(path=expected) in texts(page)
    opened: list[Path] = []
    page.open_folder = opened.append
    assert page.folder_button is not None
    page.folder_button.click()
    assert opened == [expected.parent]
    # with the names, on request
    assert page.names_box is not None
    page.names_box.setChecked(True)
    assert page.export_button is not None
    page.export_button.click()
    qtbot.waitUntil(lambda: page.running is None, timeout=10_000)
    assert core.exports == [False, True]


def test_developer_options_export_csv_and_xlsx_where_asked(
    qtbot: QtBot, view: ProjectView, core: FakeCore, tmp_path: Path
) -> None:
    core.last = RESULT
    view.refresh()
    view.select(BUILD)
    page = view.build_page
    assert page.dev_toggle is not None
    assert page.dev_toggle.text() == S.AGG_DEV_SHOW
    assert not page.dev_buttons  # folded by default
    page.dev_toggle.click()
    assert page.dev_toggle is not None
    assert page.dev_toggle.text() == S.AGG_DEV_HIDE
    assert {k: b.text() for k, b in page.dev_buttons.items()} == {
        "csv": S.AGG_DEV_CSV, "xlsx": S.AGG_DEV_XLSX}  # fmt: skip
    asked: list[tuple[str, Path]] = []
    answers = {"csv": tmp_path / "out" / agg.CSV_FOLDER, "xlsx": tmp_path / "out" / "d.xlsx"}

    def ask(_parent: QWidget, kind: str, suggested: Path) -> Path | None:
        asked.append((kind, suggested))
        return answers.get(kind)

    page.ask_path = ask
    page.dev_buttons["csv"].click()
    qtbot.waitUntil(lambda: page.running is None, timeout=10_000)
    exports = view.project.folder / "exports"
    assert asked == [("csv", exports / agg.CSV_FOLDER)]
    assert core.csv_exports == [(answers["csv"], False)]
    assert page.exported == answers["csv"]
    assert S.AGG_EXPORTED.format(path=answers["csv"]) in texts(page)
    opened: list[Path] = []
    page.open_folder = opened.append
    assert page.folder_button is not None
    page.folder_button.click()
    assert opened == [answers["csv"]]  # the csv folder itself
    assert page.dev_buttons  # still unfolded after the rebuild
    page.dev_buttons["xlsx"].click()
    qtbot.waitUntil(lambda: page.running is None, timeout=10_000)
    assert asked[-1] == ("xlsx", exports / agg.EXPORT_NAME)
    assert core.exports == [False]
    assert page.exported == answers["xlsx"]
    # a cancelled dialog exports nothing
    answers.clear()
    page.dev_buttons["csv"].click()
    assert page.running is None
    assert len(core.csv_exports) == 1


# ------------------------------------------------------------------------- real core


def test_real_build_and_export(
    qtbot: QtBot, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """No fake: a complete synthetic import, "Construir dataset", a preview and the export."""
    win = MainWindow(SettingsStore(tmp_path / "settings.json"), Dictionaries(tmp_path / "dic"))
    qtbot.addWidget(win)
    view = win.show_project(Project.create(tmp_path / "p", INFO))
    paths = [f.path for f in synthetic_fixtures.values() if f.kind == "valid"]
    view.import_paths([*paths, synthetic_fixtures["sclinico/csv"].path])
    qtbot.waitUntil(lambda: not view.busy, timeout=120_000)
    assert view.can_build
    view.select(BUILD)
    page = view.build_page
    build_and_wait(qtbot, page)
    assert view.build is not None
    assert view.stepbar.items["03"].state in ("ok", "warn", "err")
    table = page.table_list
    assert table is not None
    assert table.rowCount() == len(view.build.tables) > 0
    table.selectRow(0)
    assert page.preview is not None
    assert page.preview.model.rowCount() <= 50
    assert page.export_button is not None
    page.export_button.click()
    qtbot.waitUntil(lambda: page.running is None, timeout=120_000)
    assert page.exported == view.project.folder / "exports" / "agregacao.xlsx"
    assert page.exported.is_file()
    page.dev_open = True
    page.show_result(page.result)
    page.ask_path = lambda _p, _k, suggested: suggested
    page.dev_buttons["csv"].click()
    qtbot.waitUntil(lambda: page.running is None, timeout=120_000)
    assert page.exported == view.project.folder / "exports" / agg.CSV_FOLDER
    assert (page.exported / "patients.csv").is_file()
