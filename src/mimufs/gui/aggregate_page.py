"""Phase 03 Agregação (PRD §6.4): the "Construir dataset" page and the "Tipos de consulta"
placeholder (PRD §6.6.1, not built yet).

"Construir dataset" runs ``core.aggregate.build_dataset`` in a worker (progress bar, cooperative
"Cancelar"), then shows the build: when it was made (and whether files changed since), the
tables built (one opens as a preview), the dataset summary, the join diagnostics (J01–J04) and
"Exportar para Excel…" (also in a worker). «Opções de programador ▸», folded, exports to a
place of the user's choice as .xlsx or as one .csv per table (``core.aggregate.export_csv``).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mimufs.core import aggregate as agg
from mimufs.core.project import Project
from mimufs.core.validation.info import number
from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.report_page import IssueCard, card
from mimufs.gui.status import look
from mimufs.gui.table_view import PREVIEW_ROWS, ROW_HEIGHT, FramePreview
from mimufs.gui.widgets import ProgressCard, StatusLine, clear, label
from mimufs.gui.workers import Worker, WorkerPool

#: opens a folder in the system's file manager (a local action, no network)
FolderOpener = Callable[[Path], object]
#: asks where a developer export goes: (kind "csv" or "xlsx", suggested path) -> path or None
PathAsker = Callable[[QWidget, str, Path], Path | None]
ROLE_NAME = Qt.ItemDataRole.UserRole  # the table's name, on each cell of the tables list


def build_status(result: agg.BuildResult | None) -> Status:
    """Phase 03's status: ⚪ never built; else the build's own, at least 🟠 when stale."""
    if result is None:
        return Status.PENDING
    if result.stale:
        return max(result.status, Status.WARNING)
    return result.status


def built_at_text(result: agg.BuildResult) -> str:
    when = result.built_at
    return S.AGG_BUILT_AT.format(date=f"{when:%d/%m/%Y}", time=f"{when:%H:%M}")


def percent(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + " %"


def ask_export_path(parent: QWidget, kind: str, suggested: Path) -> Path | None:
    """The save dialog of a developer export. CSV: a folder, the files go in its
    ``agregacao_csv/``; XLSX: the workbook's file name."""
    if kind == "csv":
        chosen = QFileDialog.getExistingDirectory(parent, S.AGG_DEV_CSV_DIALOG,
                                                  str(suggested.parent))  # fmt: skip
        return Path(chosen) / agg.CSV_FOLDER if chosen else None
    chosen, _ = QFileDialog.getSaveFileName(parent, S.AGG_DEV_XLSX_DIALOG, str(suggested),
                                            S.AGG_DEV_XLSX_FILTER)  # fmt: skip
    if not chosen:
        return None
    path = Path(chosen)
    return path if path.suffix.lower() == ".xlsx" else path.with_name(path.name + ".xlsx")


def open_folder(folder: Path) -> bool:
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class BuildPage(QWidget):
    """ "Construir dataset": what will be built, the build in progress, then the result."""

    busy_changed = Signal(bool)  # a build or an export started (True) or ended (False)
    finished = Signal()  # a build ended (built, cancelled or failed): the project view refreshes
    layout_changed = Signal()  # a preview opened: the scroll area refits

    def __init__(self, project: Project, workers: WorkerPool, is_busy: Callable[[], bool],
                 parent: QWidget | None = None) -> None:  # fmt: skip
        """``workers``: the view's ``WorkerPool``; ``is_busy``: another job (an import) runs."""
        super().__init__(parent)
        self.project = project
        self.workers = workers
        self.is_busy = is_busy
        self.open_folder: FolderOpener = open_folder
        self.ask_path: PathAsker = ask_export_path
        self.dev_open = False  # «Opções de programador» unfolded (kept across rebuilds)
        self.dev_toggle: QPushButton | None = None
        self.dev_buttons: dict[str, QPushButton] = {}
        self.result: agg.BuildResult | None = None
        self.running: str | None = None  # "build" or "export"
        self.cancel_event = threading.Event()
        self.note: tuple[Status, str] | None = None  # cancelled or failed, until the next show
        self.selected: str | None = None  # the table shown as a preview
        self.exported: Path | None = None
        self.include_names = False
        self.build_button: QPushButton | None = None
        self.export_button: QPushButton | None = None
        self.names_box: QCheckBox | None = None
        self.folder_button: QPushButton | None = None
        self.table_list: QTableWidget | None = None
        self.preview: FramePreview | None = None
        self.preview_holder: QVBoxLayout | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(10)
        root.addWidget(label(S.AGG_TITLE, "title"))
        root.addWidget(label(S.AGG_BODY, "muted", wrap=True))

        self.busy_box = ProgressCard(S.AGG_BUSY)
        self.busy_box.cancelled.connect(self.cancel)
        # the card's parts, by the names the page (and its tests) use
        self.busy_label = self.busy_box.label
        self.progress = self.busy_box.bar
        self.percent = self.busy_box.percent
        self.cancel_button = self.busy_box.cancel_button
        root.addWidget(self.busy_box)

        self.content = QVBoxLayout()
        self.content.setSpacing(10)
        root.addLayout(self.content)
        root.addStretch(1)

    # ------------------------------------------------------------------------- show

    def show_result(self, result: agg.BuildResult | None) -> None:
        """Before a build: what it makes and "Construir dataset"; after: the build."""
        if result is None or self.result is None or result.built_at != self.result.built_at:
            self.exported = None  # an export belongs to the build it was made from
        self.result = result
        clear(self.content)
        self.build_button = self.export_button = self.folder_button = None
        self.names_box = None
        self.dev_toggle = None
        self.dev_buttons = {}
        self.table_list = None
        self.preview = None
        self.preview_holder = None
        lay = self.content
        if self.note is not None:
            lay.addWidget(StatusLine(*self.note))
        if result is None:
            self._explain()
        else:
            self._result(result)
        self._enable()

    def _explain(self) -> None:
        frame, box = card(S.AGG_WHAT)
        for title, text in S.AGG_WHAT_ITEMS:
            box.addWidget(label(title, "h3"))
            box.addWidget(label(text, "body", wrap=True))
        box.addWidget(label(S.AGG_WHAT_NOTE, "small", wrap=True))
        self.content.addWidget(frame)
        if not agg.has_appointments(self.project):
            self.content.addWidget(StatusLine(Status.PENDING, S.AGG_NO_APPOINTMENTS_BEFORE))
        self.build_button = QPushButton(S.AGG_BUILD)
        self.build_button.setProperty("variant", "primary")
        self.build_button.clicked.connect(self.start_build)
        row = QHBoxLayout()
        row.addWidget(self.build_button)
        row.addStretch(1)
        self.content.addLayout(row)

    def _result(self, result: agg.BuildResult) -> None:
        lay = self.content
        status = build_status(result)
        lay.addWidget(StatusLine(status, f"{look(status).label} · {built_at_text(result)}"))
        if result.stale:
            frame = QFrame()
            frame.setObjectName("MissingCard")  # the amber card of missing extractions
            box = QVBoxLayout(frame)
            box.setContentsMargins(14, 10, 14, 10)
            box.addWidget(StatusLine(Status.WARNING, S.AGG_STALE))
            lay.addWidget(frame)
        if "appointments" in result.skipped:
            lay.addWidget(StatusLine(Status.PENDING, S.AGG_NO_APPOINTMENTS))
        actions = QHBoxLayout()
        self.build_button = QPushButton(S.AGG_REBUILD)
        if result.stale:
            self.build_button.setProperty("variant", "primary")
        self.build_button.clicked.connect(self.start_build)
        actions.addWidget(self.build_button)
        self.export_button = QPushButton(S.AGG_EXPORT)
        self.export_button.clicked.connect(self.start_export)
        actions.addWidget(self.export_button)
        self.names_box = QCheckBox(S.AGG_EXPORT_NAMES)
        self.names_box.setChecked(self.include_names)
        self.names_box.toggled.connect(self._names_toggled)
        actions.addWidget(self.names_box)
        actions.addStretch(1)
        lay.addLayout(actions)
        lay.addWidget(label(S.AGG_EXPORT_NAMES_HELP, "small", wrap=True))
        if self.exported is not None:
            row = QHBoxLayout()
            row.addWidget(StatusLine(Status.VALID, S.AGG_EXPORTED.format(path=self.exported)), 1)
            self.folder_button = QPushButton(S.AGG_SHOW_IN_FOLDER)
            self.folder_button.setProperty("variant", "link")
            self.folder_button.clicked.connect(self.show_in_folder)
            row.addWidget(self.folder_button)
            lay.addLayout(row)
        self._developer()
        self._tables(result)
        self._summary(result)
        self._diagnostics(result)

    def _developer(self) -> None:
        """«Opções de programador ▸»: the dataset as .csv (one file per table) or .xlsx, saved
        where the user chooses. Folded by default."""
        self.dev_toggle = QPushButton(S.AGG_DEV_HIDE if self.dev_open else S.AGG_DEV_SHOW)
        self.dev_toggle.setProperty("variant", "link")
        self.dev_toggle.clicked.connect(self._toggle_developer)
        row = QHBoxLayout()
        row.addWidget(self.dev_toggle)
        row.addStretch(1)
        self.content.addLayout(row)
        if not self.dev_open:
            return
        self.content.addWidget(label(S.AGG_DEV_BODY, "small", wrap=True))
        buttons = QHBoxLayout()
        for kind, text in (("csv", S.AGG_DEV_CSV), ("xlsx", S.AGG_DEV_XLSX)):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, k=kind: self.start_dev_export(k))
            buttons.addWidget(button)
            self.dev_buttons[kind] = button
        buttons.addStretch(1)
        self.content.addLayout(buttons)

    def _toggle_developer(self) -> None:
        self.dev_open = not self.dev_open
        self.show_result(self.result)
        self.layout_changed.emit()

    def _tables(self, result: agg.BuildResult) -> None:
        lay = self.content
        lay.addSpacing(6)
        lay.addWidget(label(S.AGG_TABLES.format(n=len(result.tables)), "section"))
        lay.addWidget(label(S.AGG_TABLES_HINT, "small", wrap=True))
        heads = (S.AGG_COL_TABLE, S.AGG_COL_KIND, S.AGG_COL_ROWS, S.AGG_COL_COLS)
        table = QTableWidget(len(result.tables), len(heads))
        table.setObjectName("BuiltTables")
        table.setHorizontalHeaderLabels([h.upper() for h in heads])
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT + 4)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        for row, summary in enumerate(result.tables):
            cells = (
                summary.title,
                S.AGG_KINDS.get(summary.kind, summary.kind),
                number(summary.n_rows),
                number(summary.n_cols),
            )
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(ROLE_NAME, summary.name)
                table.setItem(row, col, item)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, header.ResizeMode.Stretch)
        for col in (1, 2, 3):
            header.setSectionResizeMode(col, header.ResizeMode.ResizeToContents)
        rows = max(1, len(result.tables))
        table.setFixedHeight(header.sizeHint().height() + rows * (ROW_HEIGHT + 4) + 4)
        self.table_list = table
        lay.addWidget(table)
        holder = QVBoxLayout()
        holder.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(holder)
        self.preview_holder = holder
        names = [t.name for t in result.tables]
        selected = self.selected
        if selected is not None and selected in names:
            table.selectRow(names.index(selected))
            self._show_preview(selected)
        table.itemSelectionChanged.connect(self._table_selected)

    def _summary(self, result: agg.BuildResult) -> None:
        lay = self.content
        lay.addSpacing(6)
        lay.addWidget(label(S.AGG_SUMMARY, "section"))
        patients = next((t for t in result.tables if t.kind == "patients"), None)
        if patients is not None:
            lay.addWidget(label(S.AGG_SUMMARY_PATIENTS.format(rows=number(patients.n_rows),
                                                             cols=number(patients.n_cols)),
                                "body"))  # fmt: skip
        if not result.column_groups:
            return
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        for col, title in enumerate((S.AGG_COL_GROUP, S.AGG_COL_COLS, S.AGG_COL_MISSING)):
            grid.addWidget(label(title.upper(), "section"), 0, col)
        for row, (prefix, n_cols) in enumerate(result.column_groups.items(), start=1):
            name = S.AGG_GROUPS.get(prefix.rstrip("_"), prefix)
            cell = QHBoxLayout()
            cell.setSpacing(8)
            cell.addWidget(label(name, "body"))
            cell.addWidget(label(f"{prefix.rstrip('_')}_", "mono-muted"))
            cell.addStretch(1)
            grid.addLayout(cell, row, 0)
            grid.addWidget(label(number(n_cols), "mono"), row, 1)
            missing = result.missing_pct.get(prefix)
            grid.addWidget(label("—" if missing is None else percent(missing), "mono"), row, 2)
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)

    def _diagnostics(self, result: agg.BuildResult) -> None:
        lay = self.content
        lay.addSpacing(6)
        lay.addWidget(label(S.AGG_DIAGNOSTICS, "section"))
        if not result.issues:
            lay.addWidget(StatusLine(Status.VALID, S.AGG_DIAGNOSTICS_OK))
            return
        for issue in sorted(result.issues, key=lambda i: (-i.severity, i.check_id)):
            lay.addWidget(IssueCard(issue))

    # ---------------------------------------------------------------------- preview

    def _table_selected(self) -> None:
        if self.table_list is None:
            return
        items = self.table_list.selectedItems()
        if not items:
            return
        name = str(items[0].data(ROLE_NAME))
        if name != self.selected or self.preview is None:
            self.selected = name
            self._show_preview(name)
            self.layout_changed.emit()

    def _show_preview(self, name: str) -> None:
        holder = self.preview_holder
        if holder is None or self.result is None:
            return
        clear(holder)
        self.preview = None
        summary = next(t for t in self.result.tables if t.name == name)
        try:
            frame = agg.table_frame(self.project, name, limit=PREVIEW_ROWS)
        except Exception as exc:  # a table the build wrote but can't be read back
            text = S.AGG_PREVIEW_FAILED.format(error=type(exc).__name__)
            holder.addWidget(StatusLine(Status.ERROR, text))
            return
        title = S.AGG_PREVIEW.format(title=summary.title.upper())
        self.preview = FramePreview(title, frame, summary.n_rows, summary.n_cols)
        holder.addWidget(self.preview)

    # ------------------------------------------------------------------------ build

    def start_build(self) -> None:
        if self.running is not None or self.is_busy():
            return
        self.note = None
        self.cancel_event = threading.Event()
        worker = Worker(agg.build_dataset, self.project, with_progress=True, fraction=True,
                        cancel=self.cancel_event.is_set)  # fmt: skip
        worker.signals.progress.connect(self._progress)
        self._start("build", S.AGG_BUSY)
        self.workers.start(worker, on_finished=self._built, on_failed=self._build_failed)

    def cancel(self) -> None:
        """Cooperative: the build stops at its next check and keeps the previous dataset."""
        if self.running != "build":
            return
        self.cancel_event.set()
        self.busy_box.set_cancelling(S.AGG_CANCELLING)

    def _built(self, _result: object) -> None:
        self._stop()
        self.finished.emit()

    def _build_failed(self, exc: BaseException) -> None:
        self._stop()
        if isinstance(exc, agg.BuildCancelled):
            self.note = (Status.PENDING, S.AGG_CANCELLED)
        else:
            self.note = (Status.ERROR, S.AGG_FAILED_BODY.format(error=type(exc).__name__))
        self.finished.emit()

    # ----------------------------------------------------------------------- export

    def start_export(self) -> None:
        self._export(agg.export_xlsx, None, S.AGG_EXPORT_BUSY)

    def start_dev_export(self, kind: str) -> None:
        """A developer export: ask where, then write .csv files or an .xlsx there."""
        if self.running is not None or self.is_busy() or self.result is None:
            return
        exports = self.project.exports_dir
        suggested = exports / (agg.CSV_FOLDER if kind == "csv" else agg.EXPORT_NAME)
        path = self.ask_path(self, kind, suggested)
        if path is None:
            return
        if kind == "csv":
            self._export(agg.export_csv, path, S.AGG_DEV_CSV_BUSY)
        else:
            self._export(agg.export_xlsx, path, S.AGG_EXPORT_BUSY)

    def _export(self, export: Callable[..., Path], path: Path | None, busy: str) -> None:
        if self.running is not None or self.is_busy() or self.result is None:
            return
        self.note = None
        worker = Worker(export, self.project, path, include_names=self.include_names,
                        with_progress=True, fraction=True)  # fmt: skip
        worker.signals.progress.connect(self._progress)
        self._start("export", busy)
        self.workers.start(worker, on_finished=self._exported, on_failed=self._export_failed)

    def _exported(self, path: object) -> None:
        self._stop()
        self.exported = Path(str(path))
        self.show_result(self.result)
        self.layout_changed.emit()

    def _export_failed(self, exc: BaseException) -> None:
        self._stop()
        self.note = (Status.ERROR, S.AGG_EXPORT_FAILED_BODY.format(error=type(exc).__name__))
        self.show_result(self.result)
        self.layout_changed.emit()

    def show_in_folder(self) -> None:
        if self.exported is not None:  # a .csv export is a folder: open it, not its parent
            self.open_folder(self.exported if self.exported.is_dir() else self.exported.parent)

    def _names_toggled(self, checked: bool) -> None:
        self.include_names = checked

    # ------------------------------------------------------------------------ state

    def _start(self, job: str, text: str) -> None:
        self.running = job
        self.busy_box.start(text, cancellable=job == "build")
        self._enable()
        self.busy_changed.emit(True)
        self.layout_changed.emit()

    def _stop(self) -> None:
        self.running = None
        self.busy_box.stop()
        self._enable()
        self.busy_changed.emit(False)

    def _progress(self, pct: int, message: str) -> None:
        if self.running is None:
            return
        self.busy_box.set_progress(pct, "" if self.cancel_event.is_set() else message)

    def _enable(self) -> None:
        idle = self.running is None
        for widget in (self.build_button, self.export_button, self.names_box,
                       *self.dev_buttons.values()):  # fmt: skip
            if widget is not None:
                widget.setEnabled(idle)


class TypesPage(QWidget):
    """ "Tipos de consulta" (PRD §6.6.1): not built yet; it blocks nothing."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(10)
        lay.addWidget(label(S.AGG_TYPES_TITLE, "title"))
        lay.addWidget(label(S.AGG_TYPES_BODY, "muted", wrap=True))
        lay.addWidget(StatusLine(Status.PENDING, S.AGG_TYPES_SOON))
        lay.addStretch(1)
