"""A report's two sub-steps (PRD §6.3): how to extract it (phase 02 Extração, ``ExtractPage``)
and its imported files (phase 03 Importação, ``ReportPage``)."""

from __future__ import annotations

from PySide6.QtCore import QTimer, Signal, SignalInstance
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
from mimufs.core.project import ProjectInfo, ReportState, SlotState
from mimufs.core.specs.loader import load_icpc_batches
from mimufs.core.specs.models import IcpcSetsSlots, MetadataExpect, MimufReportSpec
from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import icon
from mimufs.gui.status import color, look, status_pixmap
from mimufs.gui.widgets import StatusLine, clear, label, restyle

TILE_COLUMNS = 6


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


def slot_grids(lay: QVBoxLayout, state: ReportState, *, extraction: bool = False) -> None:
    """The required extractions; multi-unit projects get one grid per unit, under its name.

    ``extraction``: each tile says only whether a file is there (phase 02), not its checks."""
    filled = sum(bool(s.file_ids) for s in state.slots) if extraction else state.filled
    lay.addWidget(label(S.REQUIRED_SLOTS.format(filled=filled, total=len(state.slots)),
                        "section"))  # fmt: skip
    by_unit: dict[str, list[SlotState]] = {}
    for slot in state.slots:
        by_unit.setdefault(slot.slot.unit, []).append(slot)
    for unit, unit_slots in by_unit.items():
        if unit:
            lay.addWidget(label(unit, "h3"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for n, slot in enumerate(unit_slots):
            if extraction:
                status = Status.VALID if slot.file_ids else Status.PENDING
                text = S.EXTRACT_STATE_TEXT[status.name]
                tile = SlotTile(slot.slot.label, status, slot.slot.detail, text)
            else:
                tile = SlotTile(slot.slot.label, slot.status, slot.slot.detail)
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


class ExtractPage(QWidget):
    """Phase 02: how to get one report out of MIM@UF (or SClínico); nothing is imported here."""

    skip_requested = Signal(str, bool)
    import_requested = Signal(str)  # code: open its Importação sub-step

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.code = ""
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(24, 20, 24, 24)
        self.layout_.setSpacing(10)
        self.copy_buttons: list[QPushButton] = []

    def show_report(self, state: ReportState, info: ProjectInfo) -> None:
        self.code = state.code
        spec = state.spec
        clear(self.layout_)
        self.copy_buttons = []
        lay = self.layout_
        report_heading(lay, state)
        if not state.available:
            lay.addWidget(StatusLine(Status.PENDING, S.NOT_AVAILABLE))
        row = skip_row(state, self.skip_requested)
        if row is not None:
            lay.addLayout(row)

        lay.addSpacing(8)
        slot_grids(lay, state, extraction=True)

        lay.addSpacing(8)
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

        nxt = QHBoxLayout()
        nxt.addWidget(label(S.EXTRACT_NEXT, "small", wrap=True), 1)
        go = QPushButton(S.GO_IMPORT)
        go.clicked.connect(lambda: self.import_requested.emit(state.code))
        self.go_import = go
        nxt.addWidget(go)
        lay.addLayout(nxt)
        lay.addStretch(1)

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


class ReportPage(QWidget):
    """Phase 03: a report's imported files and slots. Files are imported only from the left
    bar's "Importar tudo" (no drop zone here); how to extract is in phase 02."""

    remove_requested = Signal(int)
    skip_requested = Signal(str, bool)
    table_requested = Signal(int)  # file_id: show it on the right pane's Tabela tab
    extract_requested = Signal(str)  # code: open its Extração sub-step

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.code = ""
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(24, 20, 24, 24)
        self.layout_.setSpacing(10)

    def show_report(self, state: ReportState, info: ProjectInfo) -> None:
        self.code = state.code
        clear(self.layout_)
        lay = self.layout_
        report_heading(lay, state)
        if not state.available:
            lay.addWidget(StatusLine(Status.PENDING, S.NOT_AVAILABLE))
        row = skip_row(state, self.skip_requested)
        if row is not None:
            lay.addLayout(row)

        lay.addSpacing(8)
        slot_grids(lay, state)

        hint = QHBoxLayout()
        hint.addWidget(label(S.IMPORT_HINT, "small", wrap=True), 1)
        how = QPushButton(S.HOW_TO_EXTRACT_LINK)
        how.setProperty("variant", "link")
        how.clicked.connect(lambda: self.extract_requested.emit(state.code))
        self.how_button = how
        hint.addWidget(how)
        lay.addLayout(hint)

        if state.files:
            lay.addSpacing(6)
            lay.addWidget(label(S.FILES_HEADER.format(n=len(state.files)), "section"))
            labels = {s.slot.key: s.slot.label for s in state.slots}
            for f in state.files:
                row = QHBoxLayout()
                slots = ", ".join(labels.get(k, k) for k in f.slot_keys) or f.period or "—"
                text = f"{f.original_name} · " + S.FILE_LINE.format(slots=slots, rows=f.n_rows)
                if len(info.units) > 1 and f.unit:
                    text += f" · {f.unit}"
                row.addWidget(StatusLine(f.status, text), 1)
                show = QPushButton(S.SHOW_TABLE)
                show.setProperty("variant", "link")
                show.clicked.connect(lambda _=False, i=f.file_id: self.table_requested.emit(i))
                row.addWidget(show)
                remove = QPushButton(S.REMOVE_FILE)
                remove.setIcon(icon("trash", color("muted"), 14))
                remove.clicked.connect(
                    lambda _=False, f=f: self._confirm_remove(f.file_id, f.original_name)
                )
                row.addWidget(remove)
                lay.addLayout(row)
        lay.addStretch(1)

    def _confirm_remove(self, file_id: int, name: str) -> None:
        answer = QMessageBox.question(self, S.REMOVE_FILE, S.REMOVE_CONFIRM.format(name=name))
        if answer == QMessageBox.StandardButton.Yes:
            self.remove_requested.emit(file_id)
