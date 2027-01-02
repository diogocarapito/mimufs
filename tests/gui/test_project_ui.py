"""M1 "Done when": deliberately broken fixtures produce the right 🟢/🟠/🔴 and messages in the UI.

Every scenario of ``tests/fixtures/broken.py`` is imported through the project view (worker
thread included); the left bar's status, slot tiles and issue cards must match.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QLabel,
    QLineEdit,
    QMessageBox,
)
from pytestqt.qtbot import QtBot

from mimufs.core.dictionaries import Dictionaries
from mimufs.core.period import Period
from mimufs.core.project import Orientador, Project, ProjectInfo, Unidade
from mimufs.core.specs.models import CoverageRule
from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.dictionaries_dialog import DictionaryManager
from mimufs.gui.home import RecentCard, card_texts
from mimufs.gui.main_window import MainWindow, project_heading
from mimufs.gui.new_project import NewProjectPage, NewProjectView, StartDialog
from mimufs.gui.password_dialog import PasswordDialog
from mimufs.gui.project_view import ROLE, ProjectView
from mimufs.gui.remove_project import RemoveProjectDialog
from mimufs.gui.report_page import IssueCard, SlotTile
from mimufs.gui.settings_dialog import SettingsDialog
from mimufs.gui.status import look, severity_label
from mimufs.gui.widgets import DropZone
from mimufs.settings import RecentProject, SettingsStore
from tests.conftest import OTHER_UNIT
from tests.fixtures import archives as A
from tests.fixtures import make_fixtures as mf
from tests.fixtures.broken import Scenario

pytestmark = pytest.mark.gui
INFO = ProjectInfo(
    unit=mf.UNIT,
    doctor=mf.PROJECT_DOCTOR,
    orientadores=mf.ORIENTADORES,
    periods=(Period.year(mf.YEAR),),
    description="Teste",
)


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> MainWindow:
    store = SettingsStore(tmp_path / "settings.json")
    win = MainWindow(store, Dictionaries(tmp_path / "dicionarios"))
    qtbot.addWidget(win)
    win.show()
    return win


def open_project(window: MainWindow, folder: Path) -> ProjectView:
    return window.show_project(Project.create(folder, INFO))


def import_and_wait(qtbot: QtBot, view: ProjectView, paths: list[Path], code: str = "") -> None:
    view.import_paths(paths, code)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)


def page_texts(view: ProjectView, name: str | None = None) -> list[str]:
    """Label texts in the middle of the screen (where errors and warnings are shown)."""
    labels = view.report_page.findChildren(QLabel)
    return [w.text() for w in labels if name is None or w.objectName() == name]


def nav_status(view: ProjectView, code: str) -> str:
    """The status the left bar shows for a report (its tooltip: ``code · label``)."""
    return view.items[("report", code)].toolTip(0).split(" · ", 1)[1]


def tile_states(view: ProjectView) -> list[str]:
    return [str(t.property("state")) for t in view.report_page.findChildren(SlotTile)]


# ------------------------------------------------------------------- the M1 criterion


def test_broken_fixtures_show_the_right_status_and_messages(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    failures: dict[str, str] = {}
    for name, sc in broken_scenarios.items():
        if sc.code is None:
            continue
        view = open_project(window, tmp_path / name)
        import_and_wait(qtbot, view, list(sc.files), sc.code)
        view.select(("report", sc.code))
        expected = max((s for _, s in sc.expect), default=Status.VALID)
        problems = []
        if nav_status(view, sc.code) != look(expected).label:
            problems.append(f"left bar {nav_status(view, sc.code)!r}")
        where = " | ".join(page_texts(view, "IssueWhere"))
        for check_id, severity in sc.expect:
            if f"{severity_label(severity)} {check_id}" not in where:
                problems.append(f"no card for {check_id}")
        messages = " | ".join(page_texts(view, "IssueMessage"))
        problems += [f"missing text {t!r}" for t in sc.contains if t not in messages]
        if len(view.report_page.findChildren(IssueCard)) < len(sc.expect):
            problems.append("too few issue cards")
        states = tile_states(view)
        if any(cid.startswith("V") and sev is Status.ERROR for cid, sev in sc.expect) and (
            "err" not in states and not any(cid in ("V04", "V06") for cid, _ in sc.expect)
        ):
            problems.append(f"no red tile in {states}")
        if problems:
            failures[name] = "; ".join(problems)
    assert failures == {}


def test_refused_files_are_explained(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    view = open_project(window, tmp_path / "p")
    paths = [broken_scenarios[n].files[0] for n in ("V01_html", "V01_corrupt", "V02_unknown")]
    view.select(("report", "P01.01.L01"))
    import_and_wait(qtbot, view, paths, "P01.01.L01")  # shown where the import ended
    assert S.REFUSED_HEADER.format(n=3) in page_texts(view)
    messages = " | ".join(page_texts(view, "IssueMessage"))
    assert "não é um Excel verdadeiro" in messages
    assert "danificado" in messages
    assert "Relatório não reconhecido" in messages
    assert view.project.files() == []
    # moving on hides them from the reports (less noise); the gate keeps the list
    view.select(("report", "P01.01.L03"))
    assert S.REFUSED_HEADER.format(n=3) not in page_texts(view)
    view.select(("report", "P01.01.L01"))
    assert S.REFUSED_HEADER.format(n=3) not in page_texts(view)
    view.select(("gate",))
    gate_texts = [w.text() for w in view.gate_page.findChildren(QLabel)]
    assert S.REFUSED_HEADER.format(n=3) in gate_texts


# ------------------------------------------------------------------------- workflow


def test_gate_unlocks_after_a_complete_import(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    view = open_project(window, tmp_path / "p")
    view.select(("gate",))
    assert not view.next.isEnabled()
    valid = [f.path for f in synthetic_fixtures.values() if f.kind == "valid"]
    import_and_wait(qtbot, view, valid)  # "Importar tudo": sorted into reports by content
    assert view.gate_passes  # the SClínico list is optional (Diogo, 2027-01-02)
    assert view.states["SCLINICO.consultas"].status is Status.PENDING
    import_and_wait(qtbot, view, [synthetic_fixtures["sclinico/csv"].path])
    assert view.gate_passes
    assert view.next.isEnabled()
    view.next.click()
    assert view.current == ("aggregate", "build")
    assert view.can_build  # phase 03 opens: "Construir dataset"
    assert view.stepbar.items["03"].state == "pend"
    total = len(view.project.report_codes())
    assert view.progress == S.RECENT_PROGRESS.format(done=total, total=total)


def test_missing_extractions_warn_without_blocking(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    """A missing month: 🟠 with why complete files are better, but nothing to confirm."""
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, list(broken_scenarios["S01_missing_month"].files))
    view.select(("report", "P04.01.L05"))
    assert nav_status(view, "P04.01.L05") == S.STATUS_WARNING
    texts = page_texts(view)
    assert S.MISSING_HEADER in texts
    assert S.MISSING_WHY in texts
    assert view.report_page.ack_button is None
    assert view.states["P04.01.L05"].passes


def test_acknowledge_warnings_in_the_middle(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, list(broken_scenarios["V11_same_file"].files))
    view.select(("report", "P01.01.L03"))
    assert not view.states["P01.01.L03"].passes
    assert S.ACK_NOTE in page_texts(view)
    button = view.report_page.ack_button
    assert button is not None
    button.click()
    assert view.states["P01.01.L03"].acknowledged
    assert S.ACKNOWLEDGE_DONE in page_texts(view)
    assert "0 aviso" in view.counts.text()


@pytest.mark.parametrize(
    ("scenario", "code"),
    [("V06_nurse_value", "P01.01.L03"), ("V13_nurse_page", "P07.03.01.L01")],
)
def test_one_nurse_can_be_accepted(qtbot: QtBot, window: MainWindow, tmp_path: Path,
                                   broken_scenarios: dict[str, Scenario], scenario: str,
                                   code: str) -> None:  # fmt: skip
    """Enfermeiro de Família ≠ Total: never blocks, and «Continuar mesmo assim» accepts it, so
    the report counts as done (Diogo, 2027-01-02)."""
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, list(broken_scenarios[scenario].files))
    view.select(("report", code))
    assert nav_status(view, code) == S.STATUS_WARNING
    assert view.states[code].passes  # nothing to confirm to leave phase 02
    assert view.next.isEnabled()
    texts = page_texts(view)
    assert any("Os dados podem estar restringidos." in t for t in texts)
    assert any("um só enfermeiro acompanha a lista do médico" in t for t in texts)
    assert S.ACK_NOTE_NOTICE in texts
    assert "1 aviso" in view.counts.text()
    button = view.report_page.ack_button
    assert button is not None
    assert button.text() == S.ACKNOWLEDGE
    button.click()
    assert view.states[code].acknowledged
    assert S.ACKNOWLEDGE_DONE in page_texts(view)
    assert "0 aviso" in view.counts.text()
    assert view.report_page.ack_button is None


def test_pick_the_doctor_name_from_the_list(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """S05: an orientador typed differently from MIM@UF → 🟠 with the closest names to pick."""
    orientadores = (Orientador("Medico Sintetico Un"), Orientador("Outro", False))
    info = ProjectInfo(unit=mf.UNIT, doctor="Interno Teste", periods=(Period.year(mf.YEAR),),
                       orientadores=orientadores)  # fmt: skip
    view = window.show_project(Project.create(tmp_path / "p", info))
    paths = [
        f.path for f in synthetic_fixtures.values() if f.kind == "valid" and f.code == "P01.01.L01"
    ]
    import_and_wait(qtbot, view, paths)
    view.select(("report", "P01.01.L01"))
    assert nav_status(view, "P01.01.L01") == S.STATUS_WARNING
    first = view.report_page.doctor_buttons[0]
    assert first.text() == S.USE_DOCTOR.format(name="MEDICO SINTETICO UM: M 00001")
    first.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.project.info.orientadores == (
        Orientador("MEDICO SINTETICO UM: M 00001"),
        Orientador("Outro", False),
    )  # the others are kept
    assert view.project.info.doctor == "Interno Teste"
    assert nav_status(view, "P01.01.L01") == S.STATUS_VALID


def test_remove_a_duplicate(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, list(broken_scenarios["V11_same_file"].files))
    view.select(("report", "P01.01.L03"))
    assert nav_status(view, "P01.01.L03") == S.STATUS_WARNING
    duplicate = max(f.file_id for f in view.project.files("P01.01.L03"))
    view.report_page.remove_requested.emit(duplicate)
    assert nav_status(view, "P01.01.L03") == S.STATUS_VALID


def test_files_open_in_place_with_their_header(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """ "Ver ficheiro ▸" shows a file whole under its row: the metadata block as exported,
    then the table (first rows, all on request). The right pane only has Metadados."""
    view = open_project(window, tmp_path / "p")
    pane = view.pane
    assert [pane.tabs.tabText(i) for i in range(pane.tabs.count())] == [S.TAB_METADATA]
    fixture = synthetic_fixtures["valid/P01.01.L01/2024-12"]
    import_and_wait(qtbot, view, [fixture.path])
    import_and_wait(qtbot, view, [fixture.path])  # the same file again: V11
    view.select(("report", "P01.01.L01"))
    page = view.report_page
    first, second = (f.file_id for f in view.states["P01.01.L01"].files)
    assert page.file_views == {}
    assert page.file_buttons[first].text() == S.SHOW_FILE
    page.file_buttons[first].click()
    assert page.file_buttons[first].text() == S.HIDE_FILE
    file_view = page.file_views[first]
    texts = [w.text() for w in file_view.findChildren(QLabel)]
    assert S.FILE_HEADER_BLOCK in texts
    assert "P01.01.L01. Inscritos > Utente" in texts
    assert "Páginas:" in texts
    model = file_view.model
    raw = view.project.load_sheet(first)
    assert model.headerData(0, Qt.Orientation.Horizontal) == raw.header[0]
    assert model.data(model.index(0, 0)) == (raw.rows["c0"][0] or "")
    assert model.rowCount() == min(fixture.n_rows, 50)
    assert fixture.n_rows > 50
    resets: list[bool] = []
    model.modelReset.connect(lambda: resets.append(True))
    file_view.all_rows.click()  # rows are added, not reset (macOS accessibility follows that)
    assert model.rowCount() == fixture.n_rows
    assert not resets
    last = fixture.n_rows - 1
    assert model.data(model.index(last, 0)) == (raw.rows["c0"][last] or "")
    # issues stay under their file, in the middle; nothing in the right pane
    assert not pane.findChildren(IssueCard)
    assert any("V11" in t for t in page_texts(view, "IssueWhere"))
    # open files stay open when the page is rebuilt; another can be opened beside it
    view.refresh()
    assert set(view.report_page.file_views) == {first}
    view.report_page.file_buttons[second].click()
    assert set(view.report_page.file_views) == {first, second}
    view.report_page.file_buttons[first].click()
    assert set(view.report_page.file_views) == {second}


def test_sclinico_pdf_through_the_left_bar(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    pytest.importorskip("tabula")
    from mimufs.core.readers import java_runtime

    if java_runtime.find_java() is None:
        pytest.skip("no Java runtime on this machine")
    fixture = synthetic_fixtures["sclinico/pdf"]
    view = open_project(window, tmp_path / "p")
    view.drop.paths_dropped.emit([fixture.path])
    qtbot.waitUntil(lambda: not view.busy, timeout=120_000)
    view.select(("report", "SCLINICO.consultas"))
    assert nav_status(view, "SCLINICO.consultas") == S.STATUS_VALID
    (stored,) = view.states["SCLINICO.consultas"].files
    view.report_page.toggle_file(stored.file_id)
    file_view = view.report_page.file_views[stored.file_id]
    assert S.FILE_HEADER_BLOCK not in [w.text() for w in file_view.findChildren(QLabel)]
    file_view.show_all()
    model = file_view.model
    assert model.rowCount() == fixture.n_rows
    assert model.titles[:4] == ["Data", "Hora", "Tipo de consulta", "Nome"]


def test_clean_layout(window: MainWindow, tmp_path: Path) -> None:
    """One import point (the left bar), no status pill, the log starts collapsed."""
    view = open_project(window, tmp_path / "p")
    view.select(("report", "P01.01.L01"))
    assert view.findChildren(DropZone) == [view.drop]
    assert not hasattr(view, "pill")
    assert not view.log.text.isVisible()
    view.log.toggle.click()
    assert view.log.text.isVisible()
    assert "*.pdf" in S.IMPORT_FILTER


def test_report_page_follows_the_report_state(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """One sub-step per report: the tutorial until it has files, then the files and checks,
    with the tutorial folded behind "Como extrair"."""
    view = open_project(window, tmp_path / "p")
    assert view.current == view.substeps("02")[0]
    assert view.current[0] == "report"
    view.select(("report", "P01.01.L01"))
    texts = page_texts(view)
    assert S.NOT_IMPORTED_YET in texts
    assert S.HOW_TO_EXTRACT in texts
    assert S.EXPECTED_METADATA in texts  # what the import will check
    assert "P01.01.L01. Inscritos > Utente" in texts
    assert "Mês, Unidade Funcional / Polo Hospitalar" in texts
    assert any("sem título: Nome" in t for t in texts)
    assert view.report_page.how_button is None  # nothing to fold yet
    assert view.pane.isVisible()
    assert view.drop_box.isVisible()
    assert view.items[("report", "P01.01.L01")].text(1) == "0/1"
    # one of the 5 biometrics imported: its file, the missing ones, the tutorial folded
    import_and_wait(qtbot, view, [synthetic_fixtures["valid/P10.01.L01/peso"].path])
    view.select(("report", "P10.01.L01"))
    assert view.items[("report", "P10.01.L01")].text(1) == "1/5"
    texts = page_texts(view)
    assert S.FILES_HEADER.format(n=1) in texts
    assert S.MISSING_WHY in texts
    assert S.NOT_IMPORTED_YET not in texts
    page = view.report_page
    assert page.tutorial is not None
    assert page.how_button is not None
    assert not page.tutorial.isVisibleTo(page)
    assert page.how_button.text() == S.SHOW_HOW
    page.how_button.click()
    assert page.tutorial.isVisibleTo(page)
    assert page.how_button.text() == S.HIDE_HOW
    view.refresh()  # stays open for this report
    assert view.report_page.tutorial is not None
    assert view.report_page.tutorial.isVisibleTo(view.report_page)


def test_report_sections(window: MainWindow, tmp_path: Path) -> None:
    """P05 reports have their own section (Doenças); hidden reports are not listed."""
    view = open_project(window, tmp_path / "p")
    sections = [h.text(0) for h in view.headers if h.data(0, ROLE)[1] and h in view.rows["02"]]
    assert sections == [g.upper() for g in S.GROUP_ORDER]
    assert view.project.specs["P05.R01"].group == "Doenças"
    assert view.project.specs["P05.01.L02"].group == "Doenças"
    for hidden in ("P06.01.R02", "P07.01.01.L01", "P01.01.L04", "P02.01.R04"):
        assert ("report", hidden) not in view.items


def test_import_shows_incomplete_metadata(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    """V13: a file without its «Páginas» section is flagged under the file."""
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, list(broken_scenarios["V13_no_pages_section"].files))
    view.select(("report", "P07.03.01.L01"))
    assert nav_status(view, "P07.03.01.L01") == S.STATUS_WARNING
    assert any("Falta a secção «Páginas»" in t for t in page_texts(view, "IssueMessage"))


def test_footer_navigation(window: MainWindow, tmp_path: Path) -> None:
    view = open_project(window, tmp_path / "p")
    steps = view.substeps("02")
    assert view.current == steps[0]
    assert view.position.text() == S.SUBSTEP_OF.format(n=1, total=len(steps))
    view.next.click()
    assert view.current == steps[1]
    view.previous.click()
    view.previous.click()
    assert view.current == ("project",)


def test_step_bar_shows_each_phase_status(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    view = open_project(window, tmp_path / "p")
    items = view.stepbar.items
    assert [i.number for i in items.values()] == [n for n, _ in S.PHASES]
    assert [items[n].state for n in ("01", "02")] == ["ok", "pend"]
    assert all(items[n].state == "locked" for n in ("03", "04", "05", "06"))
    assert items["03"].state_label.text() == S.PHASE_STATE["locked"]
    assert items["02"].property("current") is True  # a new project opens on 02
    import_and_wait(qtbot, view, [next(f.path for f in synthetic_fixtures.values()
                                       if f.kind == "valid")])  # fmt: skip
    assert items["02"].state == "warn"
    assert items["02"].state_label.text().startswith(S.PHASE_STATE["warn"])
    assert not items["02"].icon.pixmap().isNull()  # icon + colour + label (rule 7)


def test_step_bar_scopes_the_left_bar(window: MainWindow, tmp_path: Path) -> None:
    view = open_project(window, tmp_path / "p")
    view.select(("report", "P04.01.L05"))
    visible = [k for k, item in view.items.items() if not item.isHidden()]
    assert visible == view.substeps("02")
    assert view.drop_box.isVisible()  # "Importar tudo" only in 02
    # no project header and no phase title: the left bar starts with «Importar tudo»
    side = view.drop_box.parentWidget()
    assert side is not None
    side_layout = side.layout()
    assert side_layout is not None
    assert side_layout.itemAt(0).widget() is view.drop_box
    assert view.drop_box.geometry().top() <= 12
    view.stepbar.items["03"].clicked.emit("03")
    assert view.current == view.substeps("03")[0]
    assert [k for k, item in view.items.items() if not item.isHidden()] == view.substeps("03")
    assert not view.drop_box.isVisible()
    assert view.stepbar.items["03"].property("current") is True
    view.stepbar.items["01"].clicked.emit("01")
    assert view.current == ("project",)
    view.stepbar.items["02"].clicked.emit("02")
    assert view.current == ("report", "P04.01.L05")  # back where it was left


def test_left_bar_drop_takes_encrypted_archives(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    valid = sorted((f.path for f in synthetic_fixtures.values() if f.kind == "valid"),
                   key=lambda p: p.name)[:4]  # fmt: skip
    first = A.aes_zip(tmp_path / "a.zip", {p.name: p.read_bytes() for p in valid[:2]}, "certa")
    second = A.seven_zip(tmp_path / "b.7z", {f"sub/{valid[2].name}": valid[2].read_bytes()},
                         "certa", header_encryption=True)  # fmt: skip
    skipped = A.zipcrypto_zip(tmp_path / "c.zip", {valid[3].name: valid[3].read_bytes()}, "outra")
    asked: list[tuple[str, bool]] = []
    answers = iter(["errada", "certa", None])

    def prompt(name: str, wrong: bool) -> str | None:
        asked.append((name, wrong))
        return next(answers)

    view = open_project(window, tmp_path / "p")
    view.ask_password = prompt
    view.drop.paths_dropped.emit([first, second, skipped])
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    # wrong, then right; b.7z reuses the password; c.zip is skipped
    assert asked == [("a.zip", False), ("a.zip", True), ("c.zip", False)]
    assert len(view.project.files()) == 3
    refused = [o for o in view.last_outcomes if o.file_id is None]
    assert [(o.name, o.issues[0].check_id) for o in refused] == [("c.zip", "V01")]
    assert "palavra-passe" in refused[0].issues[0].message


def test_password_dialog(qtbot: QtBot) -> None:
    dialog = PasswordDialog("a.zip", wrong=True)
    qtbot.addWidget(dialog)
    assert dialog.error.isVisibleTo(dialog)
    assert not dialog.open_button.isEnabled()
    dialog.field.setText("segredo")
    assert dialog.field.echoMode() == QLineEdit.EchoMode.Password
    dialog.show_box.setChecked(True)
    assert dialog.field.echoMode() == QLineEdit.EchoMode.Normal
    assert dialog.open_button.isEnabled()
    assert dialog.password == "segredo"


def test_icpc_codes_are_copied(window: MainWindow, tmp_path: Path) -> None:
    view = open_project(window, tmp_path / "p")
    view.select(("report", "P04.01.L01"))
    assert len(view.report_page.copy_buttons) == 3
    view.report_page.copy_buttons[2].click()
    text = QGuiApplication.clipboard().text()
    assert text.startswith("S74, S75")
    assert text.count(",") == 231
    assert view.report_page.copy_buttons[2].text() == S.COPIED


@pytest.mark.parametrize(
    ("doctor", "heading"),
    [
        ("ANA SOUSA: M 01234", "ANA SOUSA · USF Exemplo · 2024"),
        ("Ana Sousa", "Ana Sousa · USF Exemplo · 2024"),
        ("", "USF Exemplo · 2024"),
    ],
)
def test_project_heading(doctor: str, heading: str) -> None:
    info = ProjectInfo(unit="USF Exemplo", doctor=doctor, periods=(Period.year(2024),))
    assert project_heading(info) == heading


def test_title_bar_names_the_doctor_then_the_unit(
    qtbot: QtBot, window: MainWindow, tmp_path: Path
) -> None:
    view = open_project(window, tmp_path / "p")
    name = window.title_bar.project_name
    assert name.text() == f"MEDICO SINTETICO UM · {mf.UNIT} · {mf.YEAR}"
    assert mf.PROJECT_DOCTOR in name.toolTip()  # the whole name, and where the file is
    assert view.project.db_path.name in name.toolTip()
    name.resize(60, name.height())  # a long name shrinks (elided) instead of widening the bar
    assert name.minimumSizeHint().width() <= 80
    name.grab()  # paints the elided text
    view.select(("project",))
    view.project_page.doctor.setText("")
    view.project_page.save.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert name.text() == INFO.title  # no doctor: the unit and period only
    window.go_home()
    assert name.text() == S.NO_PROJECT
    assert name.toolTip() == ""


def test_edit_project_info_revalidates(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, [synthetic_fixtures["valid/P01.01.L03/2024-12"].path])
    view.select(("project",))
    view.project_page.units.main.setText("USF Outra")
    view.project_page.save.click()
    assert view.busy  # the checks of phase 02 re-run in a worker
    assert not view.project_page.save.isEnabled()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.states["P01.01.L03"].status is Status.ERROR
    assert view.project.info.unit == "USF Outra"
    assert view.project_page.saved.text() == S.SAVED_RECHECKED.format(n=1, s="")
    assert view.project_page.save.isEnabled()
    assert not view.import_holder.isVisible()
    view.project_page.description.setText("Só a descrição")
    view.project_page.save.click()  # nothing the checks use: no re-run
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.project_page.saved.text() == S.SAVED


def test_advanced_settings_change_the_drugs_tolerance(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """01 Projeto › Definições avançadas: months after the end accepted, with a warning."""
    period = Period(date(mf.YEAR - 1, 11, 1), date(mf.YEAR, 10, 31))
    info = ProjectInfo(unit=mf.UNIT, doctor=mf.PROJECT_DOCTOR, orientadores=mf.ORIENTADORES,
                       periods=(period,))  # fmt: skip
    view = window.show_project(Project.create(tmp_path / "p", info))
    paths = [
        synthetic_fixtures[f"valid/P06.01.01.L03/{mf.YEAR}-{m:02d}"].path for m in range(1, 13)
    ]
    import_and_wait(qtbot, view, paths)
    assert view.states["P06.01.01.L03"].status is Status.ERROR  # Nov, Dez: after the end
    view.select(("project",))
    editor = view.project_page.coverage
    assert not editor.body.isVisibleTo(editor)  # folded by default
    editor.toggle.click()
    assert editor.toggle.text() == S.ADVANCED_HIDE
    boxes = editor.boxes["P06.01.01.L03"]
    assert {f: b.value() for f, b in boxes.items()} == {
        "before": 12,
        "optional_last": 3,
        "after": 0,
    }
    # P05.R01 only says how many months suffice; P05.01.L02 adds it to the three tolerances
    assert {f: b.value() for f, b in editor.boxes["P05.R01"].items()} == {"min_months": 6}
    assert list(editor.boxes["P05.01.L02"]) == ["before", "optional_last", "after", "min_months"]
    editor.boxes["P05.R01"]["min_months"].setValue(0)
    assert editor.boxes["P05.R01"]["min_months"].text() == S.COVERAGE_MIN_ALL
    editor.boxes["P05.R01"]["min_months"].setValue(6)
    boxes["after"].setValue(3)
    view.project_page.save.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.project.info.coverage == (
        ("P06.01.01.L03", CoverageRule(before=12, optional_last=3, after=3)),
    )
    state = view.states["P06.01.01.L03"]
    assert state.status is Status.WARNING
    assert {i.rule for i in state.issues} == {"V04.after_period"}
    assert view.project_page.saved.text() == S.SAVED_RECHECKED.format(n=1, s="")
    assert editor.opened  # still open once saved (the page is rebuilt)
    boxes = editor.boxes["P06.01.01.L03"]
    assert boxes["after"].value() == 3
    editor.reset_buttons["P06.01.01.L03"].click()
    assert boxes["after"].value() == 0
    view.project_page.save.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.project.info.coverage == ()


def test_project_page_edits_units_and_orientadores(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """Phase 01: a second unit doubles the slots; the family doctors are suggested."""
    view = open_project(window, tmp_path / "p")
    import_and_wait(qtbot, view, [synthetic_fixtures[f"valid/P01.01.L01/{mf.YEAR}-12"].path])
    view.select(("project",))
    page = view.project_page
    completer = page.orientadores.main.completer()
    assert completer is not None
    assert completer.model().rowCount() == len(mf.DOCTORS)
    assert page.orientadores.entries() == [(mf.PROJECT_DOCTOR, True)]
    page.units.add_button.click()
    page.units.rows[1].field.setText(OTHER_UNIT)
    page.orientadores.add_button.click()
    page.orientadores.rows[1].field.setText(mf.DOCTORS[1])
    assert page.orientadores.rows[1].check is not None
    page.orientadores.rows[1].check.setChecked(False)
    page.save.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    info = view.project.info
    assert info.units == (mf.UNIT, OTHER_UNIT)
    assert info.orientadores == (Orientador(mf.PROJECT_DOCTOR), Orientador(mf.DOCTORS[1], False))
    # each unit needs its own extractions, shown under the unit's name
    view.select(("report", "P01.01.L03"))
    state = view.states["P01.01.L03"]
    assert {s.slot.unit for s in state.slots} == {mf.UNIT, OTHER_UNIT}
    headings = [w.text() for w in view.report_page.findChildren(QLabel)]
    assert mf.UNIT in headings
    assert OTHER_UNIT in headings
    steps = page_texts(view)  # no files yet: the tutorial is open
    assert S.EXTRACT_PER_UNIT.format(units=f"{mf.UNIT} · {OTHER_UNIT}") in steps


# ------------------------------------------------------- home, new project and dialogs


def test_new_project_dialog_validates(qtbot: QtBot, tmp_path: Path) -> None:
    view = NewProjectView("ANA SOUSA: M 01234")
    qtbot.addWidget(view)
    dialog = view.page
    dialog.doctor.clear()
    assert not dialog.validate()
    assert dialog.unit_error.text() == S.FIELD_UNIT_REQUIRED
    assert dialog.doctor_error.text() == S.FIELD_DOCTOR_REQUIRED
    assert dialog.orientador_error.text() == S.FIELD_ORIENTADOR_REQUIRED
    dialog.unit.setText("USF Exemplo")
    dialog.doctor.setText("ANA SOUSA: M 01234")
    dialog.orientador.setText("RUI COSTA: M 04321")
    dialog.folder.setText(str(tmp_path / "USF_Exemplo"))
    view.create_button.click()
    assert dialog.result_info is not None
    assert dialog.result_info.unit == "USF Exemplo"
    assert dialog.result_info.orientador == "RUI COSTA: M 04321"
    assert dialog.result_info.extra_units == ()
    assert dialog.result_folder == tmp_path / "USF_Exemplo"
    assert len(dialog.result_info.periods) == 1
    assert dialog.result_info.periods[0].is_calendar_year  # default: the previous year


def test_recent_projects(qtbot: QtBot, window: MainWindow, tmp_path: Path) -> None:
    view = open_project(window, tmp_path / "p")
    window.go_home()
    (card,) = window.home.findChildren(RecentCard)
    assert card.entry.name == INFO.title
    assert card.entry.progress == view.progress
    texts = [w.text() for w in card.findChildren(QLabel)]
    title = card.findChild(QLabel, "RecentTitle")
    assert title is not None
    assert title.text() == INFO.doctor  # the doctor heads the card, the unit goes below
    assert f"{INFO.title} · Teste" in texts
    card.clicked.emit(card.entry.path)
    assert window.pages.currentWidget() is window.view
    assert window.title_bar.project_name.text() == f"MEDICO SINTETICO UM · {INFO.title}"


@pytest.mark.parametrize(
    ("doctor", "description", "title", "subtitle"),
    [
        ("ANA SOUSA: M 01234", "Teste", "ANA SOUSA: M 01234", "USF Exemplo · 2024 · Teste"),
        ("ANA SOUSA: M 01234", "", "ANA SOUSA: M 01234", "USF Exemplo · 2024"),
        ("", "Teste", "USF Exemplo · 2024", "Teste"),
        ("", "", "USF Exemplo · 2024", ""),
    ],
)
def test_recent_card_title_is_the_doctor(doctor: str, description: str, title: str,
                                         subtitle: str) -> None:  # fmt: skip
    entry = RecentProject(path="/x/p.mimufs", name="USF Exemplo · 2024", doctor=doctor,
                          description=description)  # fmt: skip
    assert card_texts(entry) == (title, subtitle)


def test_click_on_recent_card_text_opens_project(qtbot: QtBot, window: MainWindow,
                                                 tmp_path: Path) -> None:  # fmt: skip
    """A click on the card's title (not only on its empty space) opens the project."""
    open_project(window, tmp_path / "p")
    window.close_project()
    (card,) = window.home.findChildren(RecentCard)
    title = card.findChild(QLabel, "RecentTitle")
    assert title is not None
    qtbot.mouseClick(title, Qt.MouseButton.LeftButton)
    assert window.pages.currentWidget() is window.view


def remove_dialog(window: MainWindow) -> RemoveProjectDialog:
    (card,) = window.home.findChildren(RecentCard)
    card.remove_button.click()
    (dialog,) = [d for d in window.findChildren(RemoveProjectDialog) if d.isVisible()]
    return dialog


def test_remove_recent_keeps_files_by_default(qtbot: QtBot, window: MainWindow,
                                              tmp_path: Path) -> None:  # fmt: skip
    view = open_project(window, tmp_path / "p")
    db_path = view.project.db_path
    window.go_home()
    dialog = remove_dialog(window)
    assert not dialog.trash_box.isChecked()
    body = S.REMOVE_PROJECT_BODY.format(name=f"{INFO.doctor} · {INFO.title}")
    assert body in [w.text() for w in dialog.findChildren(QLabel)]
    assert dialog.remove_button.text() == S.RECENT_REMOVE
    dialog.cancel_button.click()
    assert len(window.home.findChildren(RecentCard)) == 1

    dialog = remove_dialog(window)
    dialog.remove_button.click()
    assert window.store.load().recent_projects == []
    assert not window.home.findChildren(RecentCard)
    assert db_path.is_file()
    assert (db_path.parent / "raw").is_dir()


def test_remove_recent_moves_files_to_trash(qtbot: QtBot, window: MainWindow,
                                            tmp_path: Path) -> None:  # fmt: skip
    trash = tmp_path / "trash"
    trash.mkdir()
    window.trash = lambda p: bool(p.rename(trash / p.name))
    view = open_project(window, tmp_path / "p")
    folder = view.project.folder
    window.go_home()  # the project stays open behind the home page
    dialog = remove_dialog(window)
    dialog.trash_box.setChecked(True)
    assert dialog.remove_button.text() == S.REMOVE_PROJECT_CONFIRM_TRASH.format(trash=dialog.trash)
    assert dialog.trash_note.isVisible()
    assert not dialog.shared_note.isVisible()
    dialog.remove_button.click()
    assert window.project is None
    assert window.view is None
    assert window.pages.currentWidget() is window.home
    assert {p.name for p in trash.iterdir()} == {view.project.db_path.name, "raw", "exports",
                                                 "logs"}  # fmt: skip
    assert not folder.exists()  # the empty folder is gone too
    assert window.store.load().recent_projects == []


def test_remove_recent_when_trash_fails(qtbot: QtBot, window: MainWindow, tmp_path: Path,
                                        monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, body: warnings.append(body))
    window.trash = lambda p: False
    view = open_project(window, tmp_path / "p")
    window.go_home()
    dialog = remove_dialog(window)
    dialog.trash_box.setChecked(True)
    dialog.remove_button.click()
    assert len(warnings) == 1
    assert view.project.db_path.name in warnings[0]
    assert len(window.store.load().recent_projects) == 1  # still listed: nothing was lost


def test_remove_recent_spares_a_shared_folder(qtbot: QtBot, window: MainWindow,
                                              tmp_path: Path) -> None:  # fmt: skip
    folder = tmp_path / "p"
    Project.create(folder, ProjectInfo(unit="USF Outra", doctor="", periods=INFO.periods)).close()
    view = open_project(window, folder)
    window.go_home()
    dialog = remove_dialog(window)
    assert {p.name for p in dialog.files} <= {
        view.project.db_path.name,
        f"{view.project.db_path.name}.wal",
    }
    assert dialog.keep_note.isVisible()
    dialog.trash_box.setChecked(True)
    assert not dialog.keep_note.isVisible()
    assert dialog.shared_note.isVisible()
    dialog.cancel_button.click()


def test_remove_missing_recent_project(qtbot: QtBot, window: MainWindow, tmp_path: Path) -> None:
    view = open_project(window, tmp_path / "p")
    window.close_project()
    view.project.db_path.unlink()
    window.refresh_home()
    (card,) = window.home.findChildren(RecentCard)
    assert not card.exists
    assert card.remove_button.isEnabled()
    dialog = remove_dialog(window)
    assert dialog.files == []
    assert not dialog.move_files
    dialog.remove_button.click()
    assert window.store.load().recent_projects == []


def test_settings_dialog(qtbot: QtBot, tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    dialog = SettingsDialog(store, check=lambda: None)
    qtbot.addWidget(dialog)
    dialog.check_now.click()
    qtbot.waitUntil(lambda: dialog.check_result.text() == S.UPDATE_NONE, timeout=5000)

    def offline() -> None:
        raise OSError("offline")

    failing = SettingsDialog(store, check=offline)  # type: ignore[arg-type]
    qtbot.addWidget(failing)
    failing.check_now.click()
    qtbot.waitUntil(lambda: failing.check_result.text() == S.UPDATE_FAILED, timeout=5000)
    dialog.doctor.setText("ANA SOUSA: M 01234")
    dialog.theme.setCurrentIndex(2)  # light
    dialog.updates.setChecked(False)
    with qtbot.waitSignal(dialog.theme_changed):
        dialog._save()
    saved = store.load()
    assert (saved.doctor_name, saved.theme, saved.update_check) == (
        "ANA SOUSA: M 01234",
        "light",
        False,
    )


def test_dictionary_manager_edits_medication(qtbot: QtBot, tmp_path: Path) -> None:
    dictionaries = Dictionaries(tmp_path / "dicionarios")
    dialog = DictionaryManager(dictionaries)
    qtbot.addWidget(dialog)
    tab = dialog.pages["medicamentos"]
    tab._add()
    row = tab.table.rowCount() - 1
    for col, value in enumerate(("tirzepatido", "analogo de GLP-1", "diabetes")):
        item = tab.table.item(row, col)
        assert item is not None
        item.setText(value)
    tab._save()
    assert dictionaries.medication_edited()
    assert dictionaries.table("medicamentos").height == 76
    assert not dialog.pages["icpc2"].editable
    tab.search.setText("tirzepatido")
    assert tab.count.text() == S.DICT_ROWS.format(shown=1, total=76)


def test_new_project_folder_is_shown_whole(qtbot: QtBot) -> None:
    view = NewProjectView("")
    qtbot.addWidget(view)
    dialog = view.page
    dialog.unit.setText("USF Exemplo")
    text = dialog.folder.text()
    assert text.startswith("~/")
    assert text.endswith(f"/mimufs/USF_Exemplo_{date.today().year - 1}")
    assert dialog.folder.cursorPosition() == 0  # the start of the path is visible
    dialog.doctor.setText("ANA SOUSA: M 01234")  # the doctor leads: one folder per doctor
    assert dialog.folder.text().endswith(f"/mimufs/ANA_SOUSA_USF_Exemplo_{date.today().year - 1}")
    dialog.orientador.setText("Y")
    view.create_button.click()
    assert dialog.result_folder is not None
    assert dialog.result_folder.is_absolute()  # "~" expanded when the project is created


def test_periods_editor_with_an_interruption(qtbot: QtBot, tmp_path: Path) -> None:
    from mimufs.core.period import Period
    from mimufs.gui.periods_editor import PeriodsEditor

    editor = PeriodsEditor((Period.year(2024),))
    qtbot.addWidget(editor)
    editor.add_period()  # splits the year around a one-month gap
    assert len(editor.rows) == 2
    assert editor.rows[1].remove.isVisibleTo(editor)
    assert not editor.rows[0].remove.isVisibleTo(editor)
    periods = editor.validate()
    assert periods is not None
    assert periods[0].start == date(2024, 1, 1)
    assert periods[1].end == date(2024, 12, 31)
    assert (periods[1].start - periods[0].end).days > 28  # the interruption
    editor.rows[1].start.setDate(editor.rows[0].start.date())  # overlap
    assert editor.validate() is None
    assert "sobrepor" in editor.error.text()
    editor.rows[1].remove.click()
    assert len(editor.rows) == 1
    assert editor.validate() is not None


def test_new_project_with_two_periods(qtbot: QtBot, tmp_path: Path) -> None:
    view = NewProjectView("ANA SOUSA: M 01234")
    qtbot.addWidget(view)
    dialog = view.page
    dialog.unit.setText("USF Exemplo")
    dialog.orientador.setText("RUI COSTA: M 04321")
    dialog.periods.add_period()
    dialog.folder.setText(str(tmp_path / "x"))
    view.create_button.click()
    assert dialog.result_info is not None
    assert len(dialog.result_info.periods) == 2


def test_new_project_with_more_units_and_orientadores(qtbot: QtBot, tmp_path: Path) -> None:
    view = NewProjectView("ANA SOUSA: M 01234")
    qtbot.addWidget(view)
    dialog = view.page
    dialog.unit.setText("USF Exemplo")
    dialog.orientador.setText("RUI COSTA: M 04321")
    for _ in range(5):  # at most 3 rows each
        dialog.units.add_button.click()
        dialog.orientadores.add_button.click()
    assert len(dialog.units.rows) == 3
    assert not dialog.units.add_button.isVisibleTo(dialog)
    dialog.units.rows[1].field.setText("UCSP Exemplo")
    dialog.units.rows[1].check.setChecked(False)  # type: ignore[union-attr]
    dialog.units.rows[2].remove_requested.emit(dialog.units.rows[2])
    assert len(dialog.units.rows) == 2
    dialog.orientadores.rows[1].field.setText("EVA LIMA: M 05555")
    dialog.folder.setText(str(tmp_path / "x"))
    view.create_button.click()
    info = dialog.result_info
    assert info is not None
    assert info.extra_units == (Unidade("UCSP Exemplo", analysis=False),)
    assert info.orientadores == (Orientador("RUI COSTA: M 04321"), Orientador("EVA LIMA: M 05555"))


def _assert_laid_out(page: NewProjectPage) -> None:
    """No field squashed below its natural height, and no two form rows overlapping."""
    QApplication.processEvents()
    QApplication.processEvents()
    # the fields themselves: a date field's inner text box is sized by the date field, and on
    # Linux/Windows it is 1 px shorter than its own size hint (CI, 2026-12-12)
    fields = [w for w in page.findChildren(QLineEdit)
              if not isinstance(w.parentWidget(), QAbstractSpinBox)]  # fmt: skip
    for field in [*fields, *page.findChildren(QAbstractSpinBox)]:
        if field.isVisibleTo(page):
            assert field.height() >= field.sizeHint().height(), field.objectName()
    form = page.layout()
    assert form is not None
    items = [form.itemAt(i) for i in range(form.count())]
    boxes = [item.geometry() for item in items
             if item.geometry().height() > 0
             and ((w := item.widget()) is None or w.isVisibleTo(page))]  # fmt: skip
    for above, below in itertools.pairwise(boxes):
        assert above.bottom() < below.top() + 1, (above, below)


@pytest.mark.parametrize("height", [380, 560, 1000])
def test_new_project_page_keeps_its_layout(qtbot: QtBot, height: int) -> None:
    """Titles never sit on the field above and fields keep their height, whatever the window
    size and however many units/orientadores/periods are added (the page scrolls instead)."""
    view = NewProjectView("ANA SOUSA: M 01234")
    qtbot.addWidget(view)
    view.show()
    view.resize(1100, height)
    _assert_laid_out(view.page)
    for _ in range(2):
        view.page.units.add_button.click()
        view.page.orientadores.add_button.click()
    view.page.periods.add_period()
    view.page.unit.clear()
    view.page.validate()  # error lines appear
    _assert_laid_out(view.page)


def test_new_project_opens_on_the_project_screen(
    qtbot: QtBot, window: MainWindow, tmp_path: Path
) -> None:
    """ "+ Novo projeto" goes straight to 01 Projeto (no dialog); the project is written only
    on "Criar projeto", which then opens 02 Extração & Importação. Cancelar leaves nothing on
    disk."""
    new = window.open_new_view()
    assert new is not None
    assert window.pages.currentWidget() is new
    assert window.title_bar.project_name.text() == S.NEW_PROJECT_TITLE
    items = new.stepbar.items
    assert items["01"].property("current") is True
    assert items["01"].state == "pend"
    assert all(items[n].state == "locked" for n in ("02", "03", "04", "05", "06"))
    new.cancel_button.click()
    assert window.pages.currentWidget() is window.home
    assert window.new_view is None

    new = window.open_new_view()
    assert new is not None
    page = new.page
    folder = tmp_path / "USF_Exemplo"
    page.unit.setText("USF Exemplo")
    page.doctor.setText("Interno Teste")
    page.orientador.setText("RUI COSTA: M 04321")
    page.folder.setText(str(folder))
    new.create_button.click()
    assert window.view is not None
    assert window.pages.currentWidget() is window.view
    assert window.view.current == window.view.substeps("02")[0]
    assert window.view.project.info.orientador == "RUI COSTA: M 04321"
    assert [f.name for f in folder.glob("*.mimufs")] == [window.view.project.db_path.name]
    assert window.new_view is None


def start_dialog(window: MainWindow) -> StartDialog:
    window.home.new_button.click()
    (dialog,) = [d for d in window.findChildren(StartDialog) if d.isVisible()]
    return dialog


def test_new_project_asks_how_to_start(qtbot: QtBot, window: MainWindow) -> None:
    dialog = start_dialog(window)
    assert dialog.windowTitle() == S.NEW_PROJECT_TITLE
    dialog.cancel_button.click()
    assert window.new_view is None
    assert window.pages.currentWidget() is window.home


def test_new_project_from_scratch_asks_unit_and_period_then_opens_the_tutorial(
    qtbot: QtBot, window: MainWindow, tmp_path: Path
) -> None:
    """ "Começar do zero": only the unit and the period (and the folder); the doctor comes
    from Definições, the orientador later. The project opens at the first report's tutorial."""
    window.store.update(doctor_name="Interno Teste")
    dialog = start_dialog(window)
    qtbot.mouseClick(dialog.scratch_button, Qt.MouseButton.LeftButton)
    new = window.new_view
    assert new is not None
    assert new.page.mode == "scratch"
    page = new.page
    assert page.units.isVisible()
    assert page.periods.isVisible()
    assert not page.orientadores.isVisible()
    assert not page.doctor.isVisible()
    assert not page.description.isVisible()
    page.unit.setText(mf.UNIT)
    page.folder.setText(str(tmp_path / "zero"))
    new.create_button.click()
    view = window.view
    assert view is not None
    assert view.current == view.substeps("02")[0]
    info = view.project.info
    assert (info.unit, info.doctor, info.orientadores) == (mf.UNIT, "Interno Teste", ())
    assert S.NOT_IMPORTED_YET in page_texts(view)  # the tutorial is open


def test_new_project_from_a_folder_fills_the_form_and_imports_it(
    qtbot: QtBot, window: MainWindow, tmp_path: Path,
    synthetic_fixtures: dict[str, mf.Fixture],
) -> None:  # fmt: skip
    exports = synthetic_fixtures["valid/P01.01.L01/2024-12"].path.parents[1]
    window.ask_source_folder = lambda: exports
    dialog = start_dialog(window)
    dialog.folder_button.clicked.emit()
    qtbot.waitUntil(lambda: window.new_view is not None and not window.discovering, timeout=60_000)
    new = window.new_view
    assert new is not None
    assert new.page.mode == "folder"
    page = new.page
    assert page.unit.text() == mf.UNIT
    assert page.orientador.text() == mf.PROJECT_DOCTOR
    assert page.periods.periods_or_none() == (Period.year(mf.YEAR),)
    assert page.found_notes["unit"].text() == S.FOUND_IN_FILES
    assert page.found_notes["period"].text() == S.FOUND_IN_FILES
    assert page.doctor.text() == mf.PROJECT_DOCTOR  # from Médico de Registo / Consulta
    assert page.found_notes["doctor"].text() == S.FOUND_IN_FILES
    page.doctor.setText("Interno Teste")
    page.folder.setText(str(tmp_path / "pasta"))
    new.create_button.click()
    view = window.view
    assert view is not None
    qtbot.waitUntil(lambda: not view.busy, timeout=120_000)
    assert view.current == ("gate",)
    assert len(view.last_outcomes) == sum(1 for _ in exports.rglob("*.xls*"))  # every file
    assert view.project.files()
    state = view.states["P01.01.L01"]
    assert state.filled == len(state.slots)


def test_a_folder_without_exports_opens_the_plain_form(
    qtbot: QtBot, window: MainWindow, tmp_path: Path
) -> None:
    empty = tmp_path / "vazia"
    empty.mkdir()
    window.ask_source_folder = lambda: empty
    window.new_from_folder()
    qtbot.waitUntil(lambda: window.new_view is not None and not window.discovering, timeout=10_000)
    new = window.new_view
    assert new is not None
    assert new.page.mode == "full"
    assert new.page.source is None
    for box in window.findChildren(QMessageBox):
        box.close()


def test_folder_doctor_falls_back_to_settings(
    qtbot: QtBot, window: MainWindow, tmp_path: Path,
    synthetic_fixtures: dict[str, mf.Fixture],
) -> None:  # fmt: skip
    """A folder whose exports name no doctor: the Médico comes from Definições, and says so."""
    window.store.update(doctor_name="Interno Teste")
    only = tmp_path / "so_inscritos"
    only.mkdir()
    src = synthetic_fixtures[f"valid/P01.01.L03/{mf.YEAR}-12"].path
    (only / src.name).write_bytes(src.read_bytes())  # Médico Familia: Total, no work pages
    window.ask_source_folder = lambda: only
    window.new_from_folder()
    qtbot.waitUntil(lambda: window.new_view is not None and not window.discovering, timeout=30_000)
    page = window.new_view.page  # type: ignore[union-attr]
    assert page.doctor.text() == "Interno Teste"
    assert page.found_notes["doctor"].text() == S.FROM_SETTINGS


# ------------------------------------------------------- progress while files are read


def test_reading_a_folder_shows_its_progress_then_the_form(
    qtbot: QtBot, window: MainWindow, synthetic_fixtures: dict[str, mf.Fixture],
) -> None:  # fmt: skip
    """«Abrir pasta com extrações» opens the screen at once with the progress card used in 03."""
    exports = synthetic_fixtures["valid/P01.01.L01/2024-12"].path.parents[1]
    window.ask_source_folder = lambda: exports
    window.new_from_folder()
    loading = window.new_view
    assert loading is not None
    assert loading.loading_card is not None
    assert loading.loading_card.isVisible()
    assert loading.loading_card.cancel_button.isVisible()
    assert not loading.create_button.isEnabled()  # nothing to create until the form is filled
    qtbot.waitUntil(lambda: not window.discovering, timeout=60_000)
    new = window.new_view
    assert new is not None
    assert new is not loading
    assert new.loading_card is None
    assert new.page.mode == "folder"
    assert new.create_button.isEnabled()


def test_reading_a_folder_can_be_cancelled(
    qtbot: QtBot, window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    import mimufs.gui.main_window as mw
    from mimufs.core.discover import DiscoveryCancelled

    def slow(paths: object, progress: Callable[[float, str], None],
             cancel: Callable[[], bool]) -> object:  # fmt: skip
        progress(0.5, "P01.01.L01.xlsx")
        while not cancel():
            time.sleep(0.01)
        raise DiscoveryCancelled

    monkeypatch.setattr(mw, "discover", slow)
    window.ask_source_folder = lambda: tmp_path
    window.new_from_folder()
    loading = window.new_view
    assert loading is not None
    assert loading.loading_card is not None
    card = loading.loading_card
    qtbot.waitUntil(lambda: card.bar.value() == 50, timeout=5000)
    assert card.label.text() == S.DISCOVER_FILE.format(name="P01.01.L01.xlsx")
    assert card.percent.text() == "50 %"
    card.cancel_button.click()
    assert window.new_view is None  # back on the landing page, nothing written
    assert window.pages.currentWidget() is window.home
    qtbot.waitUntil(lambda: not window.discovering, timeout=5000)
    assert window.new_view is None
    assert not list(tmp_path.glob("*.mimufs"))


def test_an_import_shows_its_progress_and_can_stop(
    qtbot: QtBot, window: MainWindow, tmp_path: Path,
    synthetic_fixtures: dict[str, mf.Fixture], monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    view = open_project(window, tmp_path / "p")
    real = view.project.import_paths

    def held(
        paths: list[Path],
        code: str | None,
        progress: Callable[[int, str], None],
        passwords: object = None,
        cancel: Callable[[], bool] | None = None,
    ) -> object:
        def report(pct: int, name: str) -> None:
            progress(pct, name)
            view.import_cancel.wait(5)  # the first file waits for «Cancelar»

        return real(paths, code, progress=report, passwords=passwords, cancel=cancel)  # type: ignore[arg-type]

    monkeypatch.setattr(view.project, "import_paths", held)
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "open", lambda box: shown.append(box.text()))
    folder = synthetic_fixtures["valid/P04.01.L05/2024-01"].path.parent
    view.import_paths([folder])
    assert view.import_card.isVisible()
    assert view.import_card.cancel_button.isVisible()
    qtbot.waitUntil(lambda: view.import_card.percent.text() == "0 %", timeout=5000)
    assert view.import_card.label.text().startswith("A importar ")  # the file, by name
    view.import_card.cancel_button.click()
    qtbot.waitUntil(lambda: not view.busy, timeout=30_000)
    assert not view.import_card.isVisible()
    assert len(view.project.files("P04.01.L05")) == 1  # the file under way, then stop
    assert shown == [S.IMPORT_CANCELLED.format(n=1)]
