"""A short list of names, the main one first: the project's units and médicos orientadores.

Row 1 is the main entry (required, always included). "+ Acrescentar…" adds rows up to the
maximum; each extra row has a checkbox ("Incluir na análise…") and a remove button.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import icon
from mimufs.gui.status import color
from mimufs.gui.widgets import clear, label

Entry = tuple[str, bool]  # (name, included)


class MemberRow(QWidget):
    remove_requested = Signal(object)  # the row

    def __init__(self, main: bool, check_text: str, name: str = "", included: bool = True,
                 placeholder: str = "") -> None:  # fmt: skip
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.field = QLineEdit(name)
        self.field.setPlaceholderText(placeholder)
        layout.addWidget(self.field, 1)
        self.check: QCheckBox | None = None
        if main:
            layout.addWidget(label(S.MEMBER_MAIN, "small"))
        else:
            self.check = QCheckBox(check_text)
            self.check.setChecked(included)
            layout.addWidget(self.check)
            remove = QToolButton()
            remove.setObjectName("IconButton")
            remove.setIcon(icon("x", color("muted"), 14))
            remove.setToolTip(S.MEMBER_REMOVE)
            remove.setAccessibleName(S.MEMBER_REMOVE)
            remove.clicked.connect(lambda: self.remove_requested.emit(self))
            layout.addWidget(remove)

    @property
    def entry(self) -> Entry:
        return self.field.text().strip(), self.check is None or self.check.isChecked()


class MemberList(QWidget):
    changed = Signal()  # a name, a checkbox or the rows changed
    rows_changed = Signal()  # a row was added or removed (the list's height changed)

    def __init__(self, check_text: str, add_text: str, *, maximum: int = 3,
                 placeholder: str = "", parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.check_text = check_text
        self.placeholder = placeholder
        self.maximum = maximum
        self.completions: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(6)
        layout.addLayout(self.rows_box)
        self.add_button = QPushButton(add_text)
        self.add_button.setProperty("variant", "link")
        self.add_button.clicked.connect(lambda: self._add_row("", True, focus=True))
        layout.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.rows: list[MemberRow] = []
        self.set_entries([])

    @property
    def main(self) -> QLineEdit:
        """The main entry's field (row 1)."""
        return self.rows[0].field

    def set_entries(self, entries: Sequence[Entry]) -> None:
        clear(self.rows_box)
        self.rows = []
        for name, included in list(entries)[: self.maximum] or [("", True)]:
            self._add_row(name, included)
        self._update()

    def entries(self) -> list[Entry]:
        """Every row with a name, in order (the main one first)."""
        return [row.entry for row in self.rows if row.entry[0]]

    def set_completions(self, names: Sequence[str]) -> None:
        """Names to suggest while typing (e.g. the family doctors of P01.01.L01)."""
        self.completions = list(names)
        for row in self.rows:
            self._complete(row)

    def _complete(self, row: MemberRow) -> None:
        completer = QCompleter(self.completions, row.field)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        row.field.setCompleter(completer)

    def _add_row(self, name: str, included: bool, *, focus: bool = False) -> None:
        if len(self.rows) >= self.maximum:
            return
        row = MemberRow(not self.rows, self.check_text, name, included, self.placeholder)
        row.remove_requested.connect(self._remove_row)
        row.field.textChanged.connect(lambda _t: self.changed.emit())
        self._complete(row)
        self.rows.append(row)
        self.rows_box.addWidget(row)
        self._update()
        self.rows_changed.emit()
        if focus:
            row.field.setFocus()
            self.changed.emit()

    def _remove_row(self, row: MemberRow) -> None:
        if row in self.rows[1:]:
            self.rows.remove(row)
            row.setParent(None)
            row.deleteLater()
            self._update()
            self.rows_changed.emit()
            self.changed.emit()

    def _update(self) -> None:
        self.add_button.setVisible(len(self.rows) < self.maximum)
