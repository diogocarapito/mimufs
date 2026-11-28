"""Edit the project period: one date range, plus extra ranges for interruptions (PRD §6.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import (
    QDateEdit,
    QHBoxLayout,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mimufs.core import period
from mimufs.core.period import Period, PeriodError
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import icon
from mimufs.gui.status import color
from mimufs.gui.widgets import clear, label

DATE_FORMAT = "dd/MM/yyyy"


def _qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def _date(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


class PeriodRow(QWidget):
    changed = Signal()
    remove_requested = Signal(object)

    def __init__(self, value: Period, removable: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.start = self._date_edit(value.start)
        self.end = self._date_edit(value.end)
        lay.addWidget(label(S.PERIOD_FROM, "body"))
        lay.addWidget(self.start)
        lay.addWidget(label(S.PERIOD_TO, "body"))
        lay.addWidget(self.end)
        self.remove = QToolButton()
        self.remove.setObjectName("IconButton")
        self.remove.setIcon(icon("trash", color("muted"), 14))
        self.remove.setToolTip(S.REMOVE_PERIOD)
        self.remove.clicked.connect(lambda: self.remove_requested.emit(self))
        self.remove.setVisible(removable)
        lay.addWidget(self.remove)
        lay.addStretch(1)

    def _date_edit(self, value: date) -> QDateEdit:
        edit = QDateEdit(_qdate(value))
        edit.setCalendarPopup(True)
        edit.setDisplayFormat(DATE_FORMAT)
        edit.setMinimumWidth(130)
        edit.dateChanged.connect(lambda _d: self.changed.emit())
        return edit

    def dates(self) -> tuple[date, date]:
        return _date(self.start.date()), _date(self.end.date())


class PeriodsEditor(QWidget):
    """Rows "De dd/mm/aaaa a dd/mm/aaaa"; "+ Acrescentar período" for an interruption."""

    changed = Signal()

    def __init__(
        self, periods: Sequence[Period] | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(6)
        lay.addLayout(self.rows_box)
        self.add_button = QPushButton(S.ADD_PERIOD)
        self.add_button.setProperty("variant", "link")
        self.add_button.clicked.connect(self.add_period)
        add_row = QHBoxLayout()
        add_row.addWidget(self.add_button)
        add_row.addStretch(1)
        lay.addLayout(add_row)
        self.error = label("", "error", wrap=True)
        self.error.setVisible(False)
        lay.addWidget(self.error)
        self.rows: list[PeriodRow] = []
        self.set_periods(periods or period.previous_year())

    def set_periods(self, periods: Sequence[Period]) -> None:
        clear(self.rows_box)
        self.rows = []
        for n, value in enumerate(periods):
            self._append(value, removable=n > 0)
        self._changed()

    def _append(self, value: Period, removable: bool) -> None:
        row = PeriodRow(value, removable)
        row.changed.connect(self._changed)
        row.remove_requested.connect(self._remove)
        self.rows.append(row)
        self.rows_box.addWidget(row)

    def add_period(self) -> None:
        """Split the last period around a one-month gap (an interruption to adjust)."""
        current = self.periods_or_none()
        if current is None:
            return  # fix the dates shown in red first
        try:
            self.set_periods(period.with_interruption(current))
        except PeriodError:
            return

    def _remove(self, row: PeriodRow) -> None:
        if row in self.rows and len(self.rows) > 1:
            self.rows.remove(row)
            row.setParent(None)
            row.deleteLater()
            self._changed()

    def _changed(self) -> None:
        self.validate()
        self.changed.emit()

    def periods_or_none(self) -> tuple[Period, ...] | None:
        try:
            return period.normalise(Period(*row.dates()) for row in self.rows)
        except PeriodError:
            return None

    def validate(self) -> tuple[Period, ...] | None:
        """The periods, sorted; None (and a PT-PT message shown) when they're invalid."""
        try:
            result = period.normalise(Period(*row.dates()) for row in self.rows)
        except PeriodError as exc:
            self.error.setText(str(exc))
            self.error.setVisible(True)
            return None
        self.error.setVisible(False)
        return result
