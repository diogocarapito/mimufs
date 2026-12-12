"""An imported file shown whole on its report page: the metadata block as in the export and
the data rows as imported, every cell as text, both scroll directions. Read from the project
database only when the file is opened."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import polars as pl
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mimufs.core.project import FileHeader
from mimufs.core.validation.info import number
from mimufs.gui import strings_pt as S
from mimufs.gui.widgets import label

#: file_id -> (column titles, the rows as text)
TableLoader = Callable[[int], tuple[list[str], pl.DataFrame]]
#: file_id -> the metadata block and removed footer
HeaderLoader = Callable[[int], FileHeader]
Index = QModelIndex | QPersistentModelIndex
MAX_COLUMN_WIDTH = 320
PREVIEW_ROWS = 50  # rows shown when a file opens; "Mostrar as n linhas" shows the rest
VISIBLE_ROWS = 12  # the table's height in rows (it scrolls inside)
ROW_HEIGHT = 24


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

    def extend(self, frame: pl.DataFrame) -> None:
        """Show ``frame``, which starts with the rows already shown, by adding the rest. Rows
        are inserted, not reset: macOS accessibility keeps its own row count per table and only
        follows insertions (a reset left it stale: "Cell requested for row … out of bounds")."""
        if frame.height <= self.n_rows:
            return
        self.beginInsertRows(QModelIndex(), self.n_rows, frame.height - 1)
        for column, name in zip(self.columns, frame.columns, strict=True):
            column.extend(frame.get_column(name).slice(self.n_rows).to_list())
        self.n_rows = frame.height
        self.endInsertRows()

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


class FileView(QWidget):
    """One imported file, opened in place under its row on the report page: the report's
    metadata block (title, filter, Páginas) as in the export, then the data table (the first
    rows, all on request) and the footer removed at import."""

    def __init__(self, file_id: int, loader: TableLoader, header: HeaderLoader,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setObjectName("FileView")
        self.file_id = file_id
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 8)
        lay.setSpacing(6)
        block = header(file_id)
        if block.lines:
            frame = QFrame()
            frame.setObjectName("StepsCard")
            box = QVBoxLayout(frame)
            box.setContentsMargins(14, 10, 14, 10)
            box.setSpacing(2)
            box.addWidget(label(S.FILE_HEADER_BLOCK, "section"))
            for line in block.lines:
                box.addWidget(label(line, "mono", wrap=True))
            box.addWidget(label(S.FILE_HEADER_NOTE, "small", wrap=True))
            lay.addWidget(frame)
        head = QHBoxLayout()
        head.addWidget(label(S.FILE_TABLE, "section"))
        head.addStretch(1)
        self.size_label = label("", "mono-muted")
        head.addWidget(self.size_label)
        lay.addLayout(head)
        # The model is filled before the view sees it, so it never shows (or tells macOS
        # accessibility about) an empty table that then grows.
        self.titles, self.frame = loader(file_id)
        self.model = FrameModel()
        self.model.set_frame(self.titles, self.frame.head(PREVIEW_ROWS))
        self.view = QTableView()
        self.view.setObjectName("RawTable")
        self.view.setModel(self.model)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setWordWrap(False)
        self.view.setAlternatingRowColors(True)
        self.view.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        columns = self.view.horizontalHeader()
        columns.setResizeContentsPrecision(200)  # widths from the first 200 rows only
        columns.setStretchLastSection(False)
        lay.addWidget(self.view)
        self.all_rows = QPushButton()
        self.all_rows.setProperty("variant", "link")
        self.all_rows.clicked.connect(self.show_all)
        row = QHBoxLayout()
        row.addWidget(self.all_rows)
        row.addStretch(1)
        lay.addLayout(row)
        if block.footer:
            lay.addWidget(label(S.FILE_FOOTER.format(rows=" | ".join(block.footer)), "small",
                                wrap=True))  # fmt: skip
        self._show(self.frame.head(PREVIEW_ROWS))

    def _show(self, frame: pl.DataFrame) -> None:
        self.model.extend(frame)
        total, cols = self.frame.height, len(self.titles)
        if frame.height < total:
            text = S.TABLE_PREVIEW.format(shown=frame.height, rows=number(total), cols=cols)
        else:
            text = S.TABLE_SIZE.format(rows=number(total), cols=cols)
        self.size_label.setText(text)
        self.all_rows.setText(S.SHOW_ALL_ROWS.format(n=number(total)))
        self.all_rows.setVisible(frame.height < total)
        self.view.resizeColumnsToContents()
        header = self.view.horizontalHeader()
        for col in range(self.model.columnCount()):
            header.resizeSection(col, min(header.sectionSize(col), MAX_COLUMN_WIDTH))
        # a fixed height: the page scrolls, the table scrolls inside itself
        visible = max(1, min(frame.height, VISIBLE_ROWS))
        scrollbar = self.view.horizontalScrollBar().sizeHint().height()
        self.view.setFixedHeight(
            self.view.horizontalHeader().sizeHint().height() + visible * ROW_HEIGHT + scrollbar + 4
        )

    def show_all(self) -> None:
        self._show(self.frame)
