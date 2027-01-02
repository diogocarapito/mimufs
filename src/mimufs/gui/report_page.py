"""A report's sub-step in phase 02 Extração & Importação (PRD §6.3), in the middle of the screen.

What it shows follows the report's state:

* nothing imported yet: how to extract it (the tutorial), open;
* files imported: each file with its own errors and warnings under it, then the missing
  extractions (a warning that never blocks, and why complete files are still better), the
  report's other warnings and "Continuar mesmo assim"; the tutorial folds behind "Como extrair".

Each file opens in place ("Ver ficheiro ▸"): its metadata block and table. The right pane only
shows the report's metadata.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, QTimer, Signal, SignalInstance
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from mimufs.core.period import month_key
from mimufs.core.project import FileRecord, ImportOutcome, ProjectInfo, ReportState, SlotState
from mimufs.core.specs.loader import load_icpc_batches
from mimufs.core.specs.models import IcpcSetsSlots, MetadataExpect, MimufReportSpec
from mimufs.core.validation.result import Issue, Status
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import icon
from mimufs.gui.status import color, look, severity_label, status_pixmap
from mimufs.gui.table_view import FileView, HeaderLoader, TableLoader
from mimufs.gui.widgets import StatusLine, clear, label, restyle

TILE_COLUMNS = 6


class IssueCard(QFrame):
    """What (bold), where (mono), how to fix it (→ hint)."""

    def __init__(self, issue: Issue) -> None:
        super().__init__()
        self.setObjectName("IssueCard")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(status_pixmap(issue.severity, 16))
        layout.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(label(issue.message, wrap=True, name="IssueMessage"))
        where = f"{severity_label(issue.severity)} {issue.check_id}"
        if issue.location:
            where += f" · {issue.location}"
        texts.addWidget(label(where, wrap=True, name="IssueWhere"))
        if issue.fix_hint:
            texts.addWidget(label(f"→ {issue.fix_hint}", "body", wrap=True))
        layout.addLayout(texts, 1)


class SlotTile(QFrame):
    def __init__(self, title: str, status: Status, tooltip: str = "", text: str = "") -> None:
        super().__init__()
        self.setObjectName("SlotTile")
        self.setMinimumWidth(96)
        lk = look(status)
        self.setProperty("state", lk.state)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(3)
        ic = QLabel()
        ic.setPixmap(status_pixmap(status, 16))
        layout.addWidget(ic)
        layout.addWidget(label(title, name="SlotTileLabel"))
        state = label(text or lk.label, name="SlotTileState")
        state.setProperty("state", lk.state)
        layout.addWidget(state)
        if tooltip:
            self.setToolTip(tooltip)
        restyle(self)


def report_heading(lay: QVBoxLayout, state: ReportState) -> None:
    """Code line, title and purpose (both pages)."""
    spec = state.spec
    source = S.SOURCE_MIMUF if isinstance(spec, MimufReportSpec) else S.SOURCE_SCLINICO
    lay.addWidget(label(S.REPORT_CODE_LINE.format(code=spec.code, source=source,
                                                 level=S.LEVELS.get(spec.level, spec.level)),
                        "code"))  # fmt: skip
    lay.addWidget(label(spec.title, "title", wrap=True))
    lay.addWidget(label(spec.purpose, "muted", wrap=True))


def skip_row(state: ReportState, emit: SignalInstance) -> QHBoxLayout | None:
    """ "Relatório opcional." + Dispensar / Retomar, for optional reports."""
    if state.spec.required:
        return None
    row = QHBoxLayout()
    row.addWidget(label(S.OPTIONAL_REPORT, "small"))
    skip = QPushButton(S.UNSKIP_REPORT if state.skipped else S.SKIP_REPORT)
    skip.setProperty("variant", "link")
    skip.clicked.connect(lambda: emit.emit(state.code, not state.skipped))
    skip.setEnabled(not state.files)
    row.addWidget(skip)
    row.addStretch(1)
    return row


def slot_grids(lay: QVBoxLayout, state: ReportState) -> None:
    """The required extractions, then the optional ones; multi-unit projects get one grid per
    unit, under its name."""
    lay.addWidget(label(S.REQUIRED_SLOTS.format(filled=state.filled,
                                                total=len(state.required_slots)),
                        "section"))  # fmt: skip
    _unit_grids(lay, state.required_slots)
    if state.optional_slots:
        lay.addWidget(label(S.OPTIONAL_SLOTS, "section"))
        _unit_grids(lay, state.optional_slots, pending_text=S.SLOT_OPTIONAL)


def _unit_grids(lay: QVBoxLayout, slots: Sequence[SlotState], pending_text: str = "") -> None:
    by_unit: dict[str, list[SlotState]] = {}
    for slot in slots:
        by_unit.setdefault(slot.slot.unit, []).append(slot)
    for unit, unit_slots in by_unit.items():
        if unit:
            lay.addWidget(label(unit, "h3"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for n, slot in enumerate(unit_slots):
            text = pending_text if slot.status is Status.PENDING else ""
            tile = SlotTile(slot.slot.label, slot.status, slot.slot.detail, text)
            grid.addWidget(tile, n // TILE_COLUMNS, n % TILE_COLUMNS)
        grid.setColumnStretch(TILE_COLUMNS, 1)
        lay.addLayout(grid)


def card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("StepsCard")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)
    layout.addWidget(label(title, "section"))
    return frame, layout


def expected_metadata(spec: MimufReportSpec) -> list[tuple[str, str]]:
    """What a complete export of the report shows: what checks V13 and V07 confirm."""
    expect = spec.metadata
    columns = [c.header or S.EXPECTED_UNTITLED.format(name=c.name)
               for c in spec.header.columns if c.type != "ignore"]  # fmt: skip
    pages = ", ".join(MetadataExpect.label(k) for k in expect.pages) or S.EXPECTED_NO_PAGES
    return [
        (S.EXPECTED_TITLE, f"{spec.code}. {spec.title}"),
        (S.EXPECTED_FILTER, ", ".join(MetadataExpect.label(k) for k in expect.filter)),
        (S.EXPECTED_PAGES, pages),
        (S.EXPECTED_COLUMNS, " · ".join(dict.fromkeys(columns))),
    ]


class ReportPage(QWidget):
    """One report of phase 02: the tutorial until it has files, then its files and checks.

    Files are imported only from the left bar's "Importar tudo" (no drop zone here)."""

    remove_requested = Signal(int)
    skip_requested = Signal(str, bool)
    acknowledge_requested = Signal(str)
    doctor_chosen = Signal(str)  # S05: use this name as the main orientador
    layout_changed = Signal()  # the tutorial or a file opened or closed

    def __init__(self, loader: TableLoader | None = None, header: HeaderLoader | None = None,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        """``loader`` / ``header``: a stored file's table and metadata block (the project's)."""
        super().__init__(parent)
        self.loader = loader
        self.header = header
        self.code = ""
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(24, 20, 24, 24)
        self.layout_.setSpacing(10)
        self.copy_buttons: list[QPushButton] = []
        self.doctor_buttons: list[QPushButton] = []
        self.ack_button: QPushButton | None = None
        self.how_button: QPushButton | None = None
        self.tutorial: QWidget | None = None
        self.open_tutorials: set[str] = set()  # reports whose folded tutorial was opened
        self.open_files: set[int] = set()  # files shown whole under their row
        self.file_views: dict[int, FileView] = {}
        self.file_buttons: dict[int, QPushButton] = {}
        self.file_holders: dict[int, QVBoxLayout] = {}

    def show_report(
        self,
        state: ReportState,
        info: ProjectInfo,
        rejected: Sequence[ImportOutcome] = (),
        doctors: Sequence[str] = (),
    ) -> None:
        """``rejected``: files of the last import that weren't stored; ``doctors``: names to
        offer when the main orientador isn't among the family doctors (S05)."""
        self.code = state.code
        clear(self.layout_)
        self.copy_buttons = []
        self.doctor_buttons = []
        self.file_views = {}
        self.file_buttons = {}
        self.file_holders = {}
        self.ack_button = self.how_button = self.tutorial = None
        lay = self.layout_
        report_heading(lay, state)
        if not state.available:
            lay.addWidget(StatusLine(Status.PENDING, S.NOT_AVAILABLE))
        row = skip_row(state, self.skip_requested)
        if row is not None:
            lay.addLayout(row)
        lay.addSpacing(8)
        slot_grids(lay, state)

        refused = [issue for outcome in rejected for issue in outcome.issues]
        if refused:
            lay.addSpacing(6)
            lay.addWidget(label(S.REFUSED_HEADER.format(n=len(rejected)), "section"))
            lay.addWidget(label(S.REFUSED_NOTE, "small", wrap=True))
            for issue in refused:
                lay.addWidget(IssueCard(issue))

        if not state.files:
            lay.addSpacing(6)
            lay.addWidget(label(S.NOT_IMPORTED_YET, "body", wrap=True))
            self.tutorial = self._tutorial(state, info)
            lay.addWidget(self.tutorial)
            lay.addStretch(1)
            return

        self._files(state, info)
        self._missing(state)
        self._report_issues(state, doctors)
        self._acknowledgement(state)

        lay.addSpacing(6)
        opened = state.code in self.open_tutorials
        how = QPushButton(S.HIDE_HOW if opened else S.SHOW_HOW)
        how.setProperty("variant", "link")
        how.clicked.connect(self._toggle_tutorial)
        self.how_button = how
        row = QHBoxLayout()
        row.addWidget(how)
        row.addStretch(1)
        lay.addLayout(row)
        self.tutorial = self._tutorial(state, info)
        lay.addWidget(self.tutorial)
        self.tutorial.setVisible(opened)  # after it has a parent: never a window of its own
        lay.addStretch(1)

    # ------------------------------------------------------------------ the parts

    def _files(self, state: ReportState, info: ProjectInfo) -> None:
        """Each file, with its own errors and warnings right under it, and the file itself
        (header block and table) when opened."""
        lay = self.layout_
        broken = sum(f.status is Status.ERROR for f in state.files)
        lay.addSpacing(6)
        if broken:
            lay.addWidget(StatusLine(Status.ERROR, S.FILES_WITH_ERRORS.format(n=broken)))
        lay.addWidget(label(S.FILES_HEADER.format(n=len(state.files)), "section"))
        labels = {s.slot.key: s.slot.label for s in state.slots}
        for f in state.files:
            lay.addLayout(self._file_row(f, labels, multi_unit=len(info.units) > 1))
            box = QVBoxLayout()
            box.setContentsMargins(26, 0, 0, 6)
            box.setSpacing(6)
            for issue in state.issues:
                if issue.file_id == f.file_id:
                    box.addWidget(IssueCard(issue))
            holder = QVBoxLayout()
            holder.setContentsMargins(0, 0, 0, 0)
            box.addLayout(holder)
            self.file_holders[f.file_id] = holder
            lay.addLayout(box)
            if f.file_id in self.open_files:
                self._open_file(f.file_id)

    def _file_row(self, f: FileRecord, labels: dict[str, str], *, multi_unit: bool) -> QHBoxLayout:
        row = QHBoxLayout()
        slots = ", ".join(labels.get(k, k) for k in f.slot_keys) or f.period or "—"
        text = f"{f.original_name} · " + S.FILE_LINE.format(slots=slots, rows=f.n_rows)
        if multi_unit and f.unit:
            text += f" · {f.unit}"
        row.addWidget(StatusLine(f.status, text), 1)
        show = QPushButton(S.HIDE_FILE if f.file_id in self.open_files else S.SHOW_FILE)
        show.setProperty("variant", "link")
        show.setEnabled(self.loader is not None and self.header is not None)
        show.clicked.connect(lambda _=False, i=f.file_id: self.toggle_file(i))
        self.file_buttons[f.file_id] = show
        row.addWidget(show)
        remove = QPushButton(S.REMOVE_FILE)
        remove.setIcon(icon("trash", color("muted"), 14))
        remove.clicked.connect(lambda _=False: self._confirm_remove(f.file_id, f.original_name))
        row.addWidget(remove)
        return row

    def _missing(self, state: ReportState) -> None:
        """Missing extractions: 🟠, never blocking, with why complete files are better."""
        if not state.missing:
            return
        frame, layout = card(S.MISSING_HEADER)
        frame.setObjectName("MissingCard")
        layout.addWidget(label(S.MISSING_WHY, "small", wrap=True))
        for issue in state.missing:
            layout.addWidget(IssueCard(issue))
        self.layout_.addSpacing(6)
        self.layout_.addWidget(frame)

    def _report_issues(self, state: ReportState, doctors: Sequence[str]) -> None:
        """The report's own issues (S02–S05…): not about one file, not a missing extraction."""
        ids = {f.file_id for f in state.files}
        issues = [i for i in state.blocking if i.file_id not in ids]
        if not issues:
            return
        lay = self.layout_
        lay.addSpacing(6)
        lay.addWidget(label(S.REPORT_ISSUES, "section"))
        for issue in issues:
            lay.addWidget(IssueCard(issue))
            if issue.check_id == "S05":
                for name in doctors:
                    button = QPushButton(S.USE_DOCTOR.format(name=name))
                    button.clicked.connect(lambda _=False, n=name: self.doctor_chosen.emit(n))
                    self.doctor_buttons.append(button)
                    row = QHBoxLayout()
                    row.addWidget(button)
                    row.addStretch(1)
                    lay.addLayout(row)

    def _acknowledgement(self, state: ReportState) -> None:
        """ "Continuar mesmo assim" for warnings other than missing extractions, the notices
        included (they never block, but accepting them marks the report as done)."""
        if state.status is not Status.WARNING or not state.acknowledgeable:
            return
        lay = self.layout_
        if state.acknowledged:
            lay.addWidget(StatusLine(Status.VALID, S.ACKNOWLEDGE_DONE))
            return
        lay.addWidget(
            label(S.ACK_NOTE if state.blocking else S.ACK_NOTE_NOTICE, "small", wrap=True)
        )
        button = QPushButton(S.ACKNOWLEDGE)
        button.clicked.connect(lambda: self.acknowledge_requested.emit(state.code))
        self.ack_button = button
        row = QHBoxLayout()
        row.addWidget(button)
        row.addStretch(1)
        lay.addLayout(row)

    def toggle_file(self, file_id: int) -> None:
        """ "Ver ficheiro ▸": the file whole, under its row; again to close it."""
        if file_id in self.open_files:
            self.open_files.discard(file_id)
            view = self.file_views.pop(file_id, None)
            if view is not None:
                view.setParent(None)
                view.deleteLater()
        else:
            self.open_files.add(file_id)
            self._open_file(file_id)
        button = self.file_buttons.get(file_id)
        if button is not None:
            button.setText(S.HIDE_FILE if file_id in self.open_files else S.SHOW_FILE)
        self.layout_changed.emit()

    def _open_file(self, file_id: int) -> None:
        holder = self.file_holders.get(file_id)
        if holder is None or self.loader is None or self.header is None:
            return
        view = FileView(file_id, self.loader, self.header)
        holder.addWidget(view)
        self.file_views[file_id] = view

    def _toggle_tutorial(self) -> None:
        if self.tutorial is None or self.how_button is None:
            return
        opened = not self.tutorial.isVisible()
        self.tutorial.setVisible(opened)
        self.how_button.setText(S.HIDE_HOW if opened else S.SHOW_HOW)
        if opened:
            self.open_tutorials.add(self.code)
        else:
            self.open_tutorials.discard(self.code)
        self.layout_changed.emit()

    # --------------------------------------------------------------- the tutorial

    def _tutorial(self, state: ReportState, info: ProjectInfo) -> QWidget:
        """How to extract the report, and what the exported file must contain."""
        spec = state.spec
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        how = S.HOW_TO_EXTRACT if isinstance(spec, MimufReportSpec) else S.HOW_TO_EXTRACT_SCLINICO
        steps, steps_layout = card(how)
        lines = spec.render_instructions(
            ano=" e ".join(str(y) for y in info.years),
            unidade=" / ".join(info.units),
            inicio=month_key(info.periods[0].start),
            fim=month_key(info.periods[-1].end),
            periodo=info.period_text,
        )
        if len(info.units) > 1 and isinstance(spec, MimufReportSpec):
            lines = [*lines, S.EXTRACT_PER_UNIT.format(units=" · ".join(info.units))]
        for n, line in enumerate(lines, start=1):
            step = QHBoxLayout()
            step.setSpacing(14)
            step.addWidget(label(str(n), name="StepNumber"))
            step.addWidget(label(line, "body", wrap=True), 1)
            steps_layout.addLayout(step)
        lay.addWidget(steps)

        if isinstance(spec, MimufReportSpec) and isinstance(spec.slots, IcpcSetsSlots):
            lay.addWidget(self._icpc_helper(spec.slots.sets_file))

        if isinstance(spec, MimufReportSpec):
            frame, layout = card(S.EXPECTED_METADATA)
            for title, value in expected_metadata(spec):
                layout.addWidget(label(title, "h3"))
                layout.addWidget(label(value, "body", wrap=True))
            layout.addWidget(label(S.EXPECTED_NOTE, "small", wrap=True))
            lay.addWidget(frame)
        return box

    def _icpc_helper(self, sets_file: str) -> QFrame:
        frame, layout = card(S.ICPC_HELPER)
        layout.setSpacing(8)
        for batch in load_icpc_batches(sets_file).batches:
            row = QHBoxLayout()
            text = S.ICPC_BATCH.format(
                n=batch.n, first=batch.first, last=batch.last, count=batch.unique
            )
            texts = QVBoxLayout()
            texts.setSpacing(0)
            texts.addWidget(label(text, "body"))
            preview = ", ".join(batch.codes[:12]) + ", …"
            texts.addWidget(label(preview, "mono-muted"))
            row.addLayout(texts, 1)
            button = QPushButton(S.COPY_CODES)
            button.setIcon(icon("copy", color("text"), 14))
            paste = batch.paste_text()
            button.clicked.connect(lambda _=False, b=button, p=paste: self._copy(b, p))
            self.copy_buttons.append(button)
            row.addWidget(button)
            layout.addLayout(row)
        return frame

    def _copy(self, button: QPushButton, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        button.setText(S.COPIED)
        QTimer.singleShot(1800, lambda: self._restore(button))

    @staticmethod
    def _restore(button: QPushButton) -> None:
        if isValid(button):  # the page may have been rebuilt meanwhile
            button.setText(S.COPY_CODES)

    def _confirm_remove(self, file_id: int, name: str) -> None:
        answer = QMessageBox.question(self, S.REMOVE_FILE, S.REMOVE_CONFIRM.format(name=name))
        if answer == QMessageBox.StandardButton.Yes:
            self.remove_requested.emit(file_id)
