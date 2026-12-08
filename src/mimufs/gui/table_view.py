"""The "Tabela" tab of the right pane: an imported file's data rows, as imported.

Only the table (no metadata block, no removed footer), every cell as text, both scroll
directions. Read from the project database only when the tab is shown.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import polars as pl
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mimufs.core.project import FileRecord
from mimufs.core.validation.info import number
from mimufs.gui import strings_pt as S
from mimufs.gui.widgets import label

#: file_id -> (column titles, the rows as text)
TableLoader = Callable[[int], tuple[list[str], pl.DataFrame]]
Index = QModelIndex | QPersistentModelIndex
MAX_COLUMN_WIDTH = 320


class FrameModel(QAbstractTableModel):
    """A read-only Polars frame for a QTableView (columns kept as Python lists)."""

    def __init__(self) -> None:
        super().__init__()
        self.titles: list[str] = []
        self.columns: list[list[object]] = []
        self.n_rows = 0

    def set_frame(self, titles: Sequence[str], frame: pl.DataFrame) -> None:
        self.beginResetModel()
        self.titles = list(titles)
        self.columns = [frame.get_column(c).to_list() for c in frame.columns]
        self.n_rows = frame.height
        self.endResetModel()

    def rowCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else self.n_rows

    def columnCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index: Index, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            value = self.columns[index.column()][index.row()]
            return "" if value is None else str(value)
        return None

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> object:  # fmt: skip
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self.titles[section] if section < len(self.titles) else ""
        return str(section + 1)


class TableTab(QWidget):
    def __init__(self, loader: TableLoader | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.loader = loader
        self.files: list[FileRecord] = []
        self.loaded: int | None = None  # file_id on show
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.picker = QComboBox()
        self.picker.setAccessibleName(S.TABLE_FILE)
        self.picker.currentIndexChanged.connect(lambda _i: self.load())
        head.addWidget(self.picker, 1)
        self.size_label = label("", "mono-muted")
        head.addWidget(self.size_label)
        lay.addLayout(head)
        self.note = label(S.TABLE_NOTE, "small", wrap=True)
        lay.addWidget(self.note)
        self.empty = label(S.TABLE_EMPTY, "muted", wrap=True)
        lay.addWidget(self.empty)
        self.model = FrameModel()
        self.view = QTableView()
        self.view.setObjectName("RawTable")
        self.view.setModel(self.model)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setWordWrap(False)
        self.view.setAlternatingRowColors(True)
        header = self.view.horizontalHeader()
        header.setResizeContentsPrecision(200)  # widths from the first 200 rows only
        header.setStretchLastSection(False)
        self.view.verticalHeader().setDefaultSectionSize(24)
        lay.addWidget(self.view, 1)
        self.set_files([])

    def set_files(self, files: Sequence[FileRecord], select: int | None = None) -> None:
        """The files of the report on show. Nothing is read until the tab is visible."""
        self.files = list(files)
        self.loaded = None
        self.picker.blockSignals(True)
        self.picker.clear()
        for f in self.files:
            self.picker.addItem(f"{f.original_name} · {f.period or '—'}", f.file_id)
        if select is not None:
            self.picker.setCurrentIndex(max(self.picker.findData(select), 0))
        self.picker.blockSignals(False)
        has = bool(self.files)
        for widget in (self.picker, self.size_label, self.note, self.view):
            widget.setVisible(has)
        self.empty.setVisible(not has)
        self.model.set_frame([], pl.DataFrame())
        self.size_label.setText("")
        if self.isVisible():
            self.load()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.load()

    def load(self) -> None:
        file_id = self.picker.currentData()
        if file_id is None or self.loader is None or file_id == self.loaded:
            return
        titles, frame = self.loader(int(file_id))
        self.loaded = int(file_id)
        self.model.set_frame(titles, frame)
        self.size_label.setText(S.TABLE_SIZE.format(rows=number(frame.height), cols=len(titles)))
        self.view.resizeColumnsToContents()
        header = self.view.horizontalHeader()
        for col in range(self.model.columnCount()):
            header.resizeSection(col, min(header.sectionSize(col), MAX_COLUMN_WIDTH))
        self.view.scrollToTop()
