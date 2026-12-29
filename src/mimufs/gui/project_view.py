"""The project screen (TECH_SPECS §14.1): the 6 phases in a step bar across the top, the current
phase's sub-steps on the left (in 02 Extração & Importação, under a drop zone for everything at
once), the step in the middle (with its errors and warnings), metadata on the right, the
validation log and the footer below.

In phase 02 every report is one sub-step: how to extract it until it has files, then its files
and checks. The phase ends with the "Rever e continuar" gate. Phase 03 Agregação opens once the
gate passes (``core.aggregate.can_build``): "Construir dataset" and "Tipos de consulta".
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mimufs.core import aggregate as agg
from mimufs.core.archives import check_password, encrypted_archives
from mimufs.core.project import ImportOutcome, Orientador, Project, ProjectError, ReportState
from mimufs.core.validation.info import build_card
from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.aggregate_page import BuildPage, TypesPage, build_status
from mimufs.gui.panes import GatePage, LockedPage, ProjectPage, ValidationPane
from mimufs.gui.password_dialog import ask_password
from mimufs.gui.report_page import ReportPage
from mimufs.gui.status import color, locked_icon, look, status_icon
from mimufs.gui.stepper import StepBar
from mimufs.gui.widgets import DropZone, FitScrollArea, LogPanel, ProgressCard, label
from mimufs.gui.workers import Worker, WorkerPool

ROLE = Qt.ItemDataRole.UserRole
#: ("project",) ("report", code) ("gate",) ("aggregate", "build"|"types") ("locked", "04", n)
Key = tuple[str, ...]
IMPORT = S.IMPORT_PHASE
AGGREGATE = "03"
AGGREGATE_STEPS = ("build", "types")  # in the order of S.PHASE_SUBSTEPS["03"]
#: (archive name, the previous try was wrong) -> the password, or None to skip the archive
PasswordPrompt = Callable[[str, bool], "str | None"]


def phase_status(states: Sequence[ReportState]) -> Status:
    """Phase 02: 🟢 when every report passes; 🔴 on any error; ⚪ before the first import."""
    if all(s.passes for s in states) and any(s.files for s in states):
        return Status.VALID
    if any(s.status is Status.ERROR for s in states):
        return Status.ERROR
    if any(s.files for s in states):
        return Status.WARNING
    return Status.PENDING


def is_done(state: ReportState) -> bool:
    return state.status in (Status.VALID, Status.SKIPPED) or state.acknowledged


def progress_text(states: Sequence[ReportState]) -> str:
    return S.RECENT_PROGRESS.format(done=sum(is_done(s) for s in states), total=len(states))


class ProjectView(QWidget):
    progress_changed = Signal(str)

    def __init__(self, project: Project, workers: WorkerPool | None = None,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.project = project
        self.workers = workers or WorkerPool()
        self.states: dict[str, ReportState] = {}
        self.items: dict[Key, QTreeWidgetItem] = {}
        self.steps: dict[str, list[Key]] = {}  # phase number -> its sub-steps, in order
        self.headers: list[QTreeWidgetItem] = []  # group titles in phase 02
        self.rows: dict[str, list[QTreeWidgetItem]] = {}  # phase -> its rows in the left bar
        self.last_in_phase: dict[str, Key] = {}  # reopen a phase where it was left
        self.current: Key = ("project",)
        self.phase = ""
        self.ask_password: PasswordPrompt = lambda name, wrong: ask_password(name, wrong, self)
        self.last_outcomes: list[ImportOutcome] = []
        # the step open when the last import ended: the only report page that shows the files
        # it refused without a report (moving on hides them; the gate keeps the list)
        self.refused_on: Key | None = None
        self.busy = False
        self.import_cancel = threading.Event()
        self.after_import: Key | None = None  # the step to open when the import ends
        self.gate_passes = False
        self.can_build = False  # phase 03 is open
        self.build_reasons: list[str] = []  # why not, in PT-PT
        self.build: agg.BuildResult | None = None  # the last dataset built

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stepbar = StepBar()
        self.stepbar.phase_selected.connect(self.open_phase)
        root.addWidget(self.stepbar)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())
        body.addWidget(self._build_main(), 1)
        root.addLayout(body, 1)
        self._build_nav()
        self.refresh()
        self.select(self._first_report_key())

    # ------------------------------------------------------------------------ layout

    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(296)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        header = QFrame()
        header.setObjectName("ProjectHeader")
        head = QVBoxLayout(header)
        head.setContentsMargins(16, 16, 16, 14)
        head.setSpacing(2)
        head.addWidget(label(S.PROJECT_KICKER, "kicker"))
        self.title = label("", "h3")
        self.units = label("", "small", wrap=True)
        self.doctor = label("", "small")
        self.orientador = label("", "small", wrap=True)
        self.description = label("", "small", wrap=True)
        for widget in (self.title, self.units, self.doctor, self.orientador, self.description):
            head.addWidget(widget)
        lay.addWidget(header)
        self.phase_label = label("", name="SidebarPhase")
        self.phase_label.setContentsMargins(16, 14, 16, 6)
        lay.addWidget(self.phase_label)
        self.drop = DropZone(S.SIDEBAR_DROP_TITLE, S.SIDEBAR_DROP_SUBTITLE, compact=True)
        self.drop.paths_dropped.connect(lambda paths: self.import_paths(paths, ""))
        drop_box = QWidget()
        drop_lay = QVBoxLayout(drop_box)
        drop_lay.setContentsMargins(12, 0, 12, 8)
        drop_lay.addWidget(self.drop)
        self.drop_box = drop_box
        lay.addWidget(drop_box)
        self.nav = QTreeWidget()
        self.nav.setObjectName("PhaseNav")
        self.nav.setColumnCount(2)
        self.nav.setHeaderHidden(True)
        self.nav.setIndentation(0)
        self.nav.setRootIsDecorated(False)
        self.nav.setUniformRowHeights(True)
        self.nav.itemSelectionChanged.connect(self._nav_selected)
        lay.addWidget(self.nav, 1)
        self.counts = label("", name="NavCounts")
        self.counts.setContentsMargins(16, 8, 16, 10)
        lay.addWidget(self.counts)
        return side

    def _build_main(self) -> QWidget:
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QFrame()
        top.setObjectName("TopBar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(20, 10, 20, 10)
        # no status pill: the left bar and the step bar already show each status
        self.breadcrumb = label("", name="Breadcrumb")
        top_layout.addWidget(self.breadcrumb, 1)
        lay.addWidget(top)
        # an import in progress: the same card as the dataset build (03)
        self.import_card = ProgressCard(S.IMPORT_BUSY)
        self.import_card.cancelled.connect(self.cancel_import)
        holder = QWidget()
        hold = QVBoxLayout(holder)
        hold.setContentsMargins(20, 12, 20, 0)
        hold.addWidget(self.import_card)
        holder.setVisible(False)
        self.import_holder = holder
        lay.addWidget(holder)

        self.stack = QStackedWidget()
        self.project_page = ProjectPage()
        self.project_page.save_requested.connect(self._save_info)
        self.report_page = ReportPage(self.project.file_table, self.project.file_header)
        self.report_page.remove_requested.connect(self._remove_file)
        self.report_page.skip_requested.connect(self._skip)
        self.report_page.acknowledge_requested.connect(self._acknowledge)
        self.report_page.doctor_chosen.connect(self._choose_doctor)
        self.gate_page = GatePage()
        self.gate_page.open_report.connect(lambda code: self.select(("report", code)))
        self.gate_page.acknowledge_requested.connect(self._acknowledge)
        self.gate_page.skip_requested.connect(self._skip)
        self.locked_page = LockedPage()
        self.build_page = BuildPage(self.project, self.workers, is_busy=lambda: self.busy)
        self.build_page.busy_changed.connect(self._build_busy)
        self.build_page.finished.connect(self.refresh)
        self.types_page = TypesPage()
        self.scrolls: dict[QWidget, FitScrollArea] = {}
        pages = (self.project_page, self.report_page, self.gate_page, self.locked_page,
                 self.build_page, self.types_page)  # fmt: skip
        for page in pages:
            area = FitScrollArea(page)
            self.scrolls[page] = area
            self.stack.addWidget(area)
        # phase 01: added or removed rows change the page's height
        refit = self.scrolls[self.project_page].refit_later
        for rows in (self.project_page.units.rows_changed,
                     self.project_page.orientadores.rows_changed,
                     self.project_page.periods.changed,
                     self.project_page.coverage.changed):  # fmt: skip
            rows.connect(refit)
        self.report_page.layout_changed.connect(self.scrolls[self.report_page].refit_later)
        self.build_page.layout_changed.connect(self.scrolls[self.build_page].refit_later)
        content = self.stack

        self.pane = ValidationPane()
        self.pane.setMinimumWidth(340)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(content)
        splitter.addWidget(self.pane)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([680, 420])
        splitter.setChildrenCollapsible(False)
        lay.addWidget(splitter, 1)

        self.log = LogPanel()
        lay.addWidget(self.log)
        footer = QFrame()
        footer.setObjectName("Footer")
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(20, 10, 20, 10)
        self.previous = QPushButton(S.PREVIOUS)
        self.previous.clicked.connect(lambda: self._step(-1))
        self.position = label("", name="FooterText")
        self.next = QPushButton(S.NEXT)
        self.next.setProperty("variant", "primary")
        self.next.clicked.connect(lambda: self._step(+1))
        foot.addWidget(self.previous)
        foot.addWidget(self.position)
        foot.addStretch(1)
        foot.addWidget(self.next)
        lay.addWidget(footer)
        return main

    def _build_nav(self) -> None:
        """Every phase's rows, flat; only the current phase's are visible (``_show_phase``)."""
        self.nav.clear()
        self.items = {}
        self.steps = {}
        self.headers = []
        self.rows = {}
        groups: dict[str, list[str]] = {}
        for code, spec in self.project.specs.items():
            groups.setdefault(spec.group, []).append(code)
        order = [g for g in S.GROUP_ORDER if g in groups] + [
            g for g in groups if g not in S.GROUP_ORDER
        ]
        for number, _name in S.PHASES:
            if number == "01":
                self._leaf(("project",), S.PHASE_SUBSTEPS["01"][0])
            elif number == IMPORT:
                for group in order:
                    header = QTreeWidgetItem(self.nav, [group.upper(), ""])
                    header.setFlags(Qt.ItemFlag.NoItemFlags)
                    small = QFont()
                    small.setPointSizeF(max(small.pointSizeF() - 2, 7))
                    small.setBold(True)
                    header.setFont(0, small)
                    header.setData(0, ROLE, ("header", group))
                    self.headers.append(header)
                    self.rows.setdefault(number, []).append(header)
                    for code in groups[group]:
                        self._leaf(("report", code), self.project.specs[code].nav_title)
                self._leaf(("gate",), S.GATE)
            elif number == AGGREGATE:
                for step, title in zip(AGGREGATE_STEPS, S.PHASE_SUBSTEPS[number], strict=True):
                    self._leaf(("aggregate", step), title)
            else:
                for n, sub in enumerate(S.PHASE_SUBSTEPS.get(number, ())):
                    self._leaf(("locked", number, str(n)), sub)
        columns = self.nav.header()
        columns.setStretchLastSection(False)
        columns.setSectionResizeMode(0, columns.ResizeMode.Stretch)
        columns.setSectionResizeMode(1, columns.ResizeMode.ResizeToContents)

    def _leaf(self, key: Key, text: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self.nav, [text, ""])
        item.setData(0, ROLE, key)
        item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.items[key] = item
        phase = self.phase_of(key)
        self.steps.setdefault(phase, []).append(key)
        self.rows.setdefault(phase, []).append(item)
        return item

    # ------------------------------------------------------------------------ state

    def substeps(self, phase: str) -> list[Key]:
        return self.steps.get(phase, [])

    def phase_of(self, key: Key) -> str:
        if key[0] == "project":
            return "01"
        if key[0] in ("report", "gate"):
            return IMPORT
        if key[0] == "aggregate":
            return AGGREGATE
        return key[1]

    def _first_report_key(self) -> Key:
        return self.substeps(IMPORT)[0]

    def refresh(self) -> None:
        """Re-read the project and update every visible part."""
        info = self.project.info
        self.title.setText(info.title)
        self.doctor.setText(S.PROJECT_DOCTOR.format(doctor=info.doctor) if info.doctor else "")
        self.orientador.setText(
            S.PROJECT_ORIENTADOR.format(name=info.orientador) if info.orientador else ""
        )
        others = " · ".join(u.name for u in info.extra_units)
        self.units.setText(S.PROJECT_UNITS.format(others=others) if others else "")
        self.units.setVisible(bool(others))
        self.description.setText(info.description)
        self.states = self.project.overview()
        states = list(self.states.values())
        self.gate_passes = all(s.passes for s in states) and any(s.files for s in states)
        ready, reasons = agg.can_build(self.project)
        self.can_build, self.build_reasons = ready, list(reasons)
        self.build = agg.last_build(self.project) if ready else None
        built = build_status(self.build)
        muted = QBrush(QColor(color("muted")))
        for key, item in self.items.items():
            if key[0] == "report":
                state = self.states[key[1]]
                item.setIcon(0, status_icon(state.status))
                item.setText(1, f"{state.filled}/{len(state.required_slots)}")
                item.setToolTip(0, f"{state.code} · {look(state.status).label}")
            elif key[0] == "gate":
                item.setIcon(0, status_icon(Status.VALID if self.gate_passes else Status.PENDING))
            elif key[0] == "project":
                item.setIcon(0, status_icon(Status.VALID))
            elif key[0] == "aggregate":
                self._aggregate_item(item, key[1], built, muted)
            elif key[0] == "locked":
                item.setIcon(0, locked_icon())
                item.setForeground(0, muted)
        done = f"{sum(is_done(s) for s in states)}/{len(states)}"
        for number, _name in S.PHASES:
            if number == "01":
                self.stepbar.set_status(number, Status.VALID)
            elif number == IMPORT:
                self.stepbar.set_status(number, phase_status(states), done)
            elif number == AGGREGATE and self.can_build:
                stale = self.build is not None and self.build.stale
                self.stepbar.set_status(number, built, S.AGG_STALE_SHORT if stale else "")
            else:
                self.stepbar.set_status(number, None)
        for header in self.headers:
            header.setForeground(0, muted)
        counts = dict.fromkeys(("ok", "warn", "err", "pending"), 0)
        for s in states:
            if s.status is Status.ERROR:
                counts["err"] += 1
            elif s.status is Status.WARNING and not s.acknowledged:
                counts["warn"] += 1
            elif is_done(s):
                counts["ok"] += 1
            else:
                counts["pending"] += 1
        self.counts.setText(S.COUNTS_FOOTER.format(**counts))
        self.log.set_events(self.project.events())
        self.log.refresh_theme()
        self.progress_changed.emit(progress_text(states))
        self.show_step(self.current)

    def _aggregate_item(self, item: QTreeWidgetItem, step: str, built: Status,
                        muted: QBrush) -> None:  # fmt: skip
        """Phase 03 in the left bar: 🔒 until the gate passes; then the build's status, and
        "Tipos de consulta" ⚪ (not built yet, it blocks nothing)."""
        title = item.text(0)
        if not self.can_build:
            item.setIcon(0, locked_icon())
            item.setForeground(0, muted)
            item.setToolTip(0, f"{title} · {S.STATUS_LOCKED}")
            return
        status = built if step == "build" else Status.PENDING
        item.setIcon(0, status_icon(status))
        item.setData(0, Qt.ItemDataRole.ForegroundRole, None)
        item.setToolTip(0, f"{title} · {S.PHASE_STATE[look(status).state]}")

    # --------------------------------------------------------------------- navigation

    def select(self, key: Key) -> None:
        item = self.items.get(key)
        if item is None:
            return
        self.current = key
        self._show_phase(self.phase_of(key))
        self.nav.blockSignals(True)
        self.nav.setCurrentItem(item)
        self.nav.blockSignals(False)
        self.show_step(key)

    def _nav_selected(self) -> None:
        items = self.nav.selectedItems()
        if items:
            key = cast(Key, items[0].data(0, ROLE))
            if key and key[0] != "header":
                self.current = key
                self.show_step(key)

    def open_phase(self, number: str) -> None:
        """A click on the step bar: the phase where it was left, else its first sub-step."""
        steps = self.substeps(number)
        if steps:
            self.select(self.last_in_phase.get(number, steps[0]))

    def _show_phase(self, number: str) -> None:
        if number == self.phase:
            return
        self.phase = number
        for phase, rows in self.rows.items():
            for row in rows:
                row.setHidden(phase != number)
        self.stepbar.set_current(number)
        self.phase_label.setText(f"{number} · {dict(S.PHASES)[number]}".upper())
        self.drop_box.setVisible(number == IMPORT)
        self.counts.setVisible(number == IMPORT)

    def show_step(self, key: Key) -> None:
        info = self.project.info
        phase = self.phase_of(key)
        self.last_in_phase[phase] = key
        phase_name = dict(S.PHASES)[phase]
        crumbs = [f"{phase} {phase_name}"]
        rejected = [o for o in self.last_outcomes if o.file_id is None]
        if key != self.refused_on:
            self.refused_on = None
        # the gate is a table of every report, phase 03 has wide tables too
        self.pane.setVisible(key[0] != "gate" and not (key[0] == "aggregate" and self.can_build))
        if key[0] == "project":
            coverage = (self.project.adjustable_reports(), self.project.coverage_rules())
            self.project_page.show_info(info, self.project.folder, self.project.family_doctors(),
                                        coverage)  # fmt: skip
            self._show_page(self.project_page)
            self.pane.show_message(S.METADATA, str(self.project.db_path))
            crumbs.append(S.PHASE_SUBSTEPS["01"][0])
        elif key[0] == "report":
            state = self.states[key[1]]
            mine = [o for o in rejected if o.code == state.code
                    or (o.code is None and key == self.refused_on)]  # fmt: skip
            doctors = (
                self.project.doctor_candidates(state.code)
                if any(i.check_id == "S05" for i in state.issues)
                else []
            )
            self.report_page.show_report(state, info, mine, doctors)
            self._show_page(self.report_page)
            self.pane.show_report(build_card(self.project, state))
            crumbs += [state.spec.group, state.code]
        elif key[0] == "gate":
            self.gate_page.show_overview(list(self.states.values()), rejected)
            self._show_page(self.gate_page)
            crumbs.append(S.GATE)
        elif key[0] == "aggregate":
            title = S.PHASE_SUBSTEPS[AGGREGATE][AGGREGATE_STEPS.index(key[1])]
            if not self.can_build:
                self.locked_page.show_phase(title, S.PHASE_LOCKED_AGGREGATE, self.build_reasons)
                self._show_page(self.locked_page)
                self.pane.show_message(S.PHASE_LOCKED_TITLE, S.PHASE_LOCKED_AGGREGATE)
            elif key[1] == "build":
                self.build_page.show_result(self.build)
                self._show_page(self.build_page)
            else:
                self._show_page(self.types_page)
            crumbs.append(title)
        else:
            title = S.PHASE_SUBSTEPS.get(phase, ("",))[int(key[2])] if len(key) > 2 else phase_name
            self.locked_page.show_phase(title, S.PHASE_LOCKED_SOON)
            self._show_page(self.locked_page)
            self.pane.show_message(S.PHASE_LOCKED_TITLE, S.PHASE_LOCKED_SOON)
            crumbs.append(title)
        self.breadcrumb.setText("  ›  ".join(crumbs))
        self.pane.refit_later()
        self._update_footer()

    def _show_page(self, page: QWidget) -> None:
        area = self.scrolls[page]
        self.stack.setCurrentWidget(area)
        area.refit_later()

    def _update_footer(self) -> None:
        phase = self.phase_of(self.current)
        steps = self.substeps(phase)
        index = steps.index(self.current) if self.current in steps else 0
        self.position.setText(S.SUBSTEP_OF.format(n=index + 1, total=len(steps)))
        self.previous.setEnabled(index > 0 or phase != "01")
        at_end = index == len(steps) - 1
        if phase == IMPORT and at_end:
            self.next.setEnabled(self.gate_passes)
        else:
            self.next.setEnabled(not (at_end and phase == S.LAST_PHASE))

    def _step(self, delta: int) -> None:
        phase = self.phase_of(self.current)
        steps = self.substeps(phase)
        index = steps.index(self.current) if self.current in steps else 0
        target = index + delta
        if 0 <= target < len(steps):
            self.select(steps[target])
            return
        numbers = [n for n, _ in S.PHASES]
        neighbour = numbers.index(phase) + (1 if delta > 0 else -1)
        if 0 <= neighbour < len(numbers):
            other = self.substeps(numbers[neighbour])
            self.select(other[0] if delta > 0 else other[-1])

    # --------------------------------------------------------------------- actions

    def import_paths(self, paths: list[Path], code: str = "", then: Key | None = None) -> None:
        """Import in a worker. ``then``: the step to open once done (e.g. the gate after a new
        project's folder import); else the current step stays."""
        if self.busy or not paths:
            return
        self.after_import = then
        passwords = self._passwords(paths)
        self.busy = True
        self.import_cancel = threading.Event()
        self._set_busy(S.DROP_BUSY.format(name=paths[0].name))
        self.import_card.start(S.IMPORT_BUSY, cancellable=True)
        self.import_holder.setVisible(True)
        started = time.perf_counter()
        worker = Worker(self.project.import_paths, paths, code or None, with_progress=True,
                        passwords=passwords, cancel=self.import_cancel.is_set)  # fmt: skip
        worker.signals.progress.connect(self._import_progress)
        self.workers.start(
            worker,
            on_finished=lambda outcomes: self._imported(outcomes, time.perf_counter() - started),
            on_failed=self._import_failed,
        )

    def _passwords(self, paths: list[Path]) -> dict[Path, str]:
        """Ask for the password of each encrypted archive dropped (in memory only, never saved).

        A password that opened an earlier archive of the same drop is tried first. A skipped
        archive is still passed on, so the import explains it (V01.archive_password).
        """
        found: dict[Path, str] = {}
        for archive in encrypted_archives(paths):
            known = next((pw for pw in found.values() if check_password(archive, pw)), None)
            wrong = False
            while known is None:
                typed = self.ask_password(archive.name, wrong)
                if typed is None:
                    break
                if check_password(archive, typed):
                    known = typed
                wrong = True
            if known is not None:
                found[archive] = known
        return found

    def _import_progress(self, pct: int, name: str) -> None:
        text = S.DROP_BUSY.format(name=name) if name else ""
        if text and not self.import_cancel.is_set():
            self._set_busy(text)
        self.import_card.set_progress(pct, text)

    def cancel_import(self) -> None:
        """Stop before the next file: the files already imported stay (and are validated)."""
        if not self.busy or self.import_cancel.is_set():
            return
        self.import_cancel.set()
        self.import_card.set_cancelling(S.IMPORT_CANCELLING)

    def _end_import(self) -> None:
        self.busy = False
        self._set_busy(None)
        self.import_card.stop()
        self.import_holder.setVisible(False)

    def _set_busy(self, text: str | None) -> None:
        self.drop.set_busy(text)

    def _build_busy(self, busy: bool) -> None:
        """A build or export runs: no import meanwhile (the drop zone says why)."""
        self.busy = busy
        self._set_busy(self.build_page.busy_label.text() if busy else None)

    def stop(self) -> None:
        """Before the project closes: ask a running build or import to stop (the build keeps the
        old dataset; the files imported so far stay)."""
        self.build_page.cancel()
        self.cancel_import()

    def _imported(self, outcomes: Any, seconds: float) -> None:
        cancelled = self.import_cancel.is_set()
        self._end_import()
        self.last_outcomes = list(outcomes)
        if cancelled:
            box = QMessageBox(QMessageBox.Icon.Information, S.IMPORT_DIALOG,
                              S.IMPORT_CANCELLED.format(n=len(self.last_outcomes)),
                              parent=self)  # fmt: skip
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.open()
        then, self.after_import = self.after_import, None
        if then is not None:
            self.select(then)
        self.refused_on = self.current
        files = len(self.last_outcomes)
        self.log.set_summary(
            S.LOG_SUMMARY.format(files=files, seconds=f"{seconds:.1f}".replace(".", ","))
        )
        self.refresh()

    def _import_failed(self, exc: BaseException) -> None:
        self.after_import = None
        self._end_import()
        QMessageBox.warning(self, S.IMPORT_DIALOG, f"{type(exc).__name__}")
        self.refresh()

    def _remove_file(self, file_id: int) -> None:
        self.project.remove_file(file_id)
        self.last_outcomes = []
        self.refresh()

    def _acknowledge(self, code: str) -> None:
        try:
            self.project.acknowledge(code)
        except ProjectError as exc:
            QMessageBox.warning(self, S.ACKNOWLEDGE, str(exc))
        self.refresh()

    def _skip(self, code: str, skipped: bool) -> None:
        try:
            self.project.set_skipped(code, skipped)
        except ProjectError as exc:
            QMessageBox.warning(self, S.SKIP_REPORT, str(exc))
        self.refresh()

    def _choose_doctor(self, name: str) -> None:
        """S05: use the main orientador's name exactly as MIM@UF writes it."""
        others = self.project.info.orientadores[1:]
        self._update_info({"orientadores": (Orientador(name), *others)})

    def _save_info(self, changes: dict[str, Any]) -> None:
        if changes.get("periods") is None:  # the periods editor already shows what is wrong
            return
        self._update_info(changes, from_page=True)

    def _update_info(self, changes: dict[str, Any], *, from_page: bool = False) -> None:
        """Save phase 01's fields in a worker. A changed unit, orientador or period re-runs
        every check of phase 02, with the import's progress card."""
        if self.busy:
            QMessageBox.information(self, S.PROJECT_PAGE_TITLE, S.SAVE_WHILE_BUSY)
            return
        self.busy = True
        self.project_page.save.setEnabled(False)
        self.project_page.saved.setText("")
        worker = Worker(self.project.update_info, with_progress=True, **changes)
        worker.signals.progress.connect(self._recheck_progress)
        self.workers.start(
            worker,
            on_finished=lambda codes: self._info_saved(codes, from_page),
            on_failed=self._info_failed,
        )

    def _recheck_progress(self, pct: int, name: str) -> None:
        if not self.import_card.isVisible():  # only once checks re-run: a plain save is quick
            self._set_busy(S.RECHECK_BUSY)
            self.import_card.start(S.RECHECK_BUSY)
            self.import_holder.setVisible(True)
        self.import_card.set_progress(pct, S.RECHECK_REPORT.format(name=name) if name else "")

    def _info_saved(self, codes: Any, from_page: bool) -> None:
        self._end_import()
        self.project_page.save.setEnabled(True)
        self.refresh()
        if from_page:
            n = len(codes)
            text = S.SAVED_RECHECKED.format(n=n, s="" if n == 1 else "s") if n else S.SAVED
            self.project_page.saved.setText(text)

    def _info_failed(self, exc: BaseException) -> None:
        self._end_import()
        self.project_page.save.setEnabled(True)
        text = str(exc) if isinstance(exc, ProjectError) else type(exc).__name__
        QMessageBox.warning(self, S.PROJECT_PAGE_TITLE, text)
        self.refresh()

    @property
    def progress(self) -> str:
        return progress_text(list(self.states.values()))

    def refresh_theme(self) -> None:
        self.drop.refresh_theme()
        self.refresh()
