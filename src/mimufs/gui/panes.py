"""Right-hand metadata pane, the "Rever e continuar" gate, phase 01 and locked phases."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mimufs.core.project import (
    MAX_ORIENTADORES,
    MAX_UNITS,
    ImportOutcome,
    ProjectInfo,
    ReportState,
)
from mimufs.core.specs.models import CoverageRule, MimufReportSpec
from mimufs.core.validation.info import InfoCard
from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.coverage_editor import CoverageEditor
from mimufs.gui.iconset import pixmap
from mimufs.gui.member_list import MemberList
from mimufs.gui.new_project import extra_units_of, orientadores_of
from mimufs.gui.periods_editor import PeriodsEditor
from mimufs.gui.report_page import IssueCard
from mimufs.gui.status import color, look
from mimufs.gui.widgets import FitScrollArea, StatusLine, clear, label


class ValidationPane(QWidget):
    """The right pane: Metadados (the info card). Errors, warnings and the files themselves
    are shown in the middle, under each file (``ReportPage``); here only what the files are."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ValidationPane")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("PaneTabs")
        self.tabs.setDocumentMode(True)
        self.metadata = QWidget()
        self.metadata_layout = QVBoxLayout(self.metadata)
        self.metadata_layout.setContentsMargins(20, 16, 20, 20)
        self.metadata_layout.setSpacing(10)
        self.scroll_area = FitScrollArea(self.metadata)
        self.tabs.addTab(self.scroll_area, S.TAB_METADATA)
        root.addWidget(self.tabs)
        self.summary = ""
        self.copy_button: QPushButton | None = None

    # ------------------------------------------------------------------------ tabs

    def refit_later(self) -> None:
        self.scroll_area.refit_later()

    # --------------------------------------------------------------------- content

    def show_report(self, card: InfoCard) -> None:
        clear(self.metadata_layout)
        meta = self.metadata_layout
        head = QHBoxLayout()
        head.addWidget(label(S.METADATA, "section"))
        head.addStretch(1)
        self.copy_button = QPushButton(S.COPY_SUMMARY)
        self.copy_button.setProperty("variant", "link")
        self.summary = card.markdown()
        self.copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.summary))
        head.addWidget(self.copy_button)
        meta.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        for n, (name, value) in enumerate(card.rows):
            grid.addWidget(label(name, name="InfoLabel"), n, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(label(value, "body", wrap=True), n, 1)
        grid.setColumnStretch(1, 1)
        meta.addLayout(grid)
        meta.addStretch(1)
        self.refit_later()

    def show_message(self, title: str, text: str) -> None:
        clear(self.metadata_layout)
        self.metadata_layout.addWidget(label(title, "section"))
        self.metadata_layout.addWidget(label(text, "muted", wrap=True))
        self.metadata_layout.addStretch(1)
        self.refit_later()


class GatePage(QWidget):
    """Phase 02's last sub-step: every report at a glance, refused files, acknowledgements."""

    open_report = Signal(str)
    acknowledge_requested = Signal(str)
    skip_requested = Signal(str, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(24, 20, 24, 24)
        self.layout_.setSpacing(10)
        self.passes = False

    def show_overview(
        self, states: Sequence[ReportState], rejected: Sequence[ImportOutcome] = ()
    ) -> None:
        """``rejected``: files of the last import that weren't stored (whatever their report)."""
        clear(self.layout_)
        lay = self.layout_
        lay.addWidget(label(S.GATE_TITLE, "title"))
        lay.addWidget(label(S.GATE_BODY, "muted", wrap=True))
        blocking = [s for s in states if not s.passes]
        self.passes = not blocking
        status = Status.VALID if self.passes else Status.WARNING
        text = S.GATE_READY if self.passes else S.GATE_BLOCKED.format(n=len(blocking))
        lay.addWidget(StatusLine(status, text))
        lay.addWidget(label(S.IMPORT_HINT, "small", wrap=True))
        lay.addSpacing(6)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        headers = (S.COL_REPORT, S.COL_STATUS, S.COL_SLOTS, S.COL_REQUIRED)
        for col, title in enumerate(headers):
            grid.addWidget(label(title.upper(), "section"), 0, col)
        link = color("accent_text")
        for row, state in enumerate(states, start=1):
            name = QLabel(f'<a href="{state.code}" style="color:{link}">{state.spec.nav_title}</a>')
            name.setTextFormat(Qt.TextFormat.RichText)
            name.linkActivated.connect(self.open_report)
            cell = QVBoxLayout()
            cell.setSpacing(0)
            cell.addWidget(name)
            cell.addWidget(label(state.code, "mono-muted"))
            grid.addLayout(cell, row, 0)
            lk = look(state.status)
            status_text = lk.label + (f" · {S.STATUS_ACKNOWLEDGED}" if state.acknowledged else "")
            status_line = StatusLine(state.status, status_text)
            status_line.setMinimumWidth(130)
            grid.addWidget(status_line, row, 1)
            grid.addWidget(
                label(f"{state.filled}/{len(state.required_slots)}", "mono-muted"), row, 2
            )
            grid.addWidget(label(S.YES if state.spec.required else S.NO, "small"), row, 3)
            actions = QHBoxLayout()
            if state.needs_ack:
                ack = QPushButton(S.ACKNOWLEDGE)
                ack.clicked.connect(
                    lambda _=False, c=state.code: self.acknowledge_requested.emit(c)
                )
                actions.addWidget(ack)
            if not state.spec.required and not state.files:
                skip = QPushButton(S.UNSKIP_REPORT if state.skipped else S.SKIP_REPORT)
                skip.clicked.connect(
                    lambda _=False, c=state.code, s=state.skipped: self.skip_requested.emit(
                        c, not s
                    )
                )
                actions.addWidget(skip)
            actions.addStretch(1)
            grid.addLayout(actions, row, 4)
        grid.setColumnStretch(4, 1)
        grid.setVerticalSpacing(10)
        lay.addLayout(grid)
        refused = [issue for outcome in rejected for issue in outcome.issues]
        if refused:
            lay.addSpacing(10)
            lay.addWidget(label(S.REFUSED_HEADER.format(n=len(rejected)), "section"))
            lay.addWidget(label(S.REFUSED_NOTE, "small", wrap=True))
            for issue in refused:
                lay.addWidget(IssueCard(issue))
        lay.addStretch(1)


class ProjectPage(QWidget):
    """Phase 01: the project's fields stay editable (PRD §6.2)."""

    save_requested = Signal(object)  # dict of Project.update_info keyword arguments

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(8)
        lay.addWidget(label(S.PROJECT_PAGE_TITLE, "title"))
        lay.addWidget(label(S.PROJECT_PAGE_BODY, "muted", wrap=True))
        lay.addSpacing(8)
        self.units = MemberList(S.UNIT_INCLUDE, S.UNIT_ADD, maximum=MAX_UNITS)
        self.doctor = QLineEdit()
        self.orientadores = MemberList(
            S.ORIENTADOR_INCLUDE,
            S.ORIENTADOR_ADD,
            maximum=MAX_ORIENTADORES,
            placeholder="NOME: M 00000",
        )
        self.description = QLineEdit()
        for title, widget, help_text in (
            (S.FIELD_UNIT, self.units, S.FIELD_UNIT_HELP),
            (S.FIELD_DOCTOR, self.doctor, None),
            (S.FIELD_ORIENTADOR, self.orientadores, S.FIELD_ORIENTADOR_HELP),
            (S.FIELD_DESCRIPTION, self.description, None),
        ):  # fmt: skip
            lay.addWidget(label(title, "h3"))
            lay.addWidget(widget)
            if help_text:
                lay.addWidget(label(help_text, "small", wrap=True))
        self.periods = PeriodsEditor()
        self.folder = label("", "mono-muted", wrap=True)
        lay.addWidget(label(S.FIELD_PERIOD, "h3"))
        lay.addWidget(self.periods)
        lay.addWidget(label(S.FIELD_PERIOD_HELP, "small", wrap=True))
        lay.addWidget(self.folder)
        lay.addSpacing(4)
        self.coverage = CoverageEditor()
        lay.addWidget(self.coverage)
        row = QHBoxLayout()
        self.save = QPushButton(S.SAVE)
        self.save.setProperty("variant", "primary")
        self.save.clicked.connect(lambda: self.save_requested.emit(self.changes()))
        self.saved = label("", "small")
        row.addWidget(self.save)
        row.addWidget(self.saved)
        row.addStretch(1)
        lay.addSpacing(8)
        lay.addLayout(row)
        lay.addStretch(1)

    def changes(self) -> dict[str, object]:
        """What "Guardar" sends to ``Project.update_info`` (periods None when invalid)."""
        return {
            "unit": self.units.main.text(),
            "doctor": self.doctor.text(),
            "description": self.description.text(),
            "periods": self.periods.validate(),
            "orientadores": orientadores_of(self.orientadores),
            "extra_units": extra_units_of(self.units),
            "coverage": self.coverage.rules(),
        }

    def show_info(
        self,
        info: ProjectInfo,
        folder: Path,
        doctors: Sequence[str] = (),
        coverage: tuple[Sequence[MimufReportSpec], Mapping[str, CoverageRule]] = ((), {}),
    ) -> None:
        """``doctors``: the family doctors found in P01.01.L01, suggested while typing.
        ``coverage``: the adjustable reports and the project's tolerance of each (Definições
        avançadas, open when the project changed one or it was open already)."""
        extra = [(u.name, u.analysis) for u in info.extra_units]
        self.units.set_entries([(info.unit, True), *extra])
        self.doctor.setText(info.doctor)
        self.orientadores.set_entries([(o.name, o.list_analysis) for o in info.orientadores])
        self.orientadores.set_completions(doctors)
        self.description.setText(info.description)
        self.periods.set_periods(info.periods)
        self.folder.setText(S.PROJECT_FOLDER.format(path=folder))
        opened = self.coverage.opened or bool(info.coverage)
        self.coverage.set_rules(*coverage, opened=opened)
        self.saved.setText("")


class LockedPage(QWidget):
    """A sub-step that can't be used yet: why, and (phase 03) what is still missing."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.icon = QLabel()
        head.addWidget(self.icon)
        self.title = label("", "title")
        head.addWidget(self.title, 1)
        lay.addLayout(head)
        lay.addWidget(label(S.PHASE_LOCKED_TITLE, "h3"))
        self.body = label("", "muted", wrap=True)
        lay.addWidget(self.body)
        self.reasons = QVBoxLayout()
        self.reasons.setSpacing(6)
        lay.addLayout(self.reasons)
        lay.addStretch(1)

    def show_phase(self, title: str, body: str = S.PHASE_LOCKED_SOON,
                   reasons: Sequence[str] = ()) -> None:  # fmt: skip
        self.title.setText(title)
        self.icon.setPixmap(pixmap("lock", color("muted"), 22))
        self.body.setText(body)
        clear(self.reasons)
        if reasons:
            self.reasons.addSpacing(6)
            self.reasons.addWidget(label(S.PHASE_LOCKED_REASONS, "section"))
            for reason in reasons:
                self.reasons.addWidget(StatusLine(Status.PENDING, reason))
