"""Small reusable widgets: labels, cards, status lines, the drop zone and the log panel."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import icon, pixmap
from mimufs.gui.status import color, status_pixmap


def label(
    text: str, role: str | None = None, *, wrap: bool = False, name: str | None = None
) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


class ElidedLabel(QLabel):
    """A one-line label that may shrink below its text: it then ends in «…» instead of
    widening the window. ``text()`` stays the whole text."""

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), 80), hint.height())

    def paintEvent(self, event: QPaintEvent) -> None:
        rect = self.contentsRect()
        metrics = self.fontMetrics()
        if metrics.horizontalAdvance(self.text()) <= rect.width():
            super().paintEvent(event)
            return
        shown = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter = QPainter(self)
        self.style().drawItemText(painter, rect, int(self.alignment()), self.palette(),
                                  self.isEnabled(), shown, self.foregroundRole())  # fmt: skip
        painter.end()


def card(name: str = "Card") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(8)
    return frame, layout


def clear(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            break
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            child = item.layout()
            assert child is not None
            clear(child)


def restyle(widget: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class StatusLine(QWidget):
    """Icon + text, for lists (files, gate table)."""

    def __init__(self, status: Status, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(status_pixmap(status, 14))
        ic.setContentsMargins(0, 3, 0, 0)  # level with the first line of text
        layout.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label(text, wrap=True), 1)


class ProgressCard(QFrame):
    """A job in progress: what it is doing, a bar with its percentage and, when the job can stop,
    «Cancelar». One look for every long job: reading a folder for a new project, importing, and
    building or exporting the dataset. Hidden until :meth:`start`."""

    cancelled = Signal()

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StepsCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        self.label = label(text, "body", wrap=True)
        lay.addWidget(self.label)
        row = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        row.addWidget(self.bar, 1)
        self.percent = label("", "mono-muted")
        row.addWidget(self.percent)
        self.cancel_button = QPushButton(S.CANCEL)
        self.cancel_button.clicked.connect(self.cancelled)
        row.addWidget(self.cancel_button)
        lay.addLayout(row)
        self.setVisible(False)

    def start(self, text: str, *, cancellable: bool = False) -> None:
        self.label.setText(text)
        self.bar.setValue(0)
        self.percent.setText("")
        self.cancel_button.setVisible(cancellable)
        self.cancel_button.setEnabled(True)
        self.setVisible(True)

    def set_progress(self, pct: int, message: str = "") -> None:
        self.bar.setValue(pct)
        self.percent.setText(f"{pct} %")
        if message and self.cancel_button.isEnabled():  # «A cancelar…» stays once asked
            self.label.setText(message)

    def set_cancelling(self, text: str) -> None:
        self.cancel_button.setEnabled(False)
        self.label.setText(text)

    def stop(self) -> None:
        self.setVisible(False)


class DropZone(QFrame):
    """Accepts dropped files and folders, or picks them with "Importar…"."""

    paths_dropped = Signal(list)  # list[Path]

    def __init__(self, title: str, subtitle: str, parent: QWidget | None = None,
                 *, compact: bool = False) -> None:  # fmt: skip
        """``compact``: stacked for the narrow left bar (icon + title, text, full-width button)."""
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(84)
        self.icon = QLabel()
        self.title = label(title, name="DropTitle")
        self.subtitle = label(subtitle, "muted" if not compact else "small", wrap=compact)
        self.button = QPushButton(S.IMPORT_BUTTON)
        self.button.setProperty("variant", "primary")
        self.button.clicked.connect(self._pick)
        if compact:
            layout: QVBoxLayout | QHBoxLayout = QVBoxLayout(self)
            layout.setContentsMargins(14, 12, 14, 12)
            layout.setSpacing(6)
            head = QHBoxLayout()
            head.setSpacing(8)
            head.addWidget(self.icon)
            head.addWidget(self.title, 1)
            layout.addLayout(head)
            layout.addWidget(self.subtitle)
            layout.addWidget(self.button)
        else:
            layout = QHBoxLayout(self)
            layout.setContentsMargins(20, 16, 16, 16)
            layout.setSpacing(16)
            layout.addWidget(self.icon)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(self.title)
            texts.addWidget(self.subtitle)
            layout.addLayout(texts, 1)
            layout.addWidget(self.button)
        self._icon_size = 20 if compact else 26
        self._idle = (title, subtitle)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.icon.setPixmap(pixmap("upload", color("text"), self._icon_size))

    def set_busy(self, text: str | None) -> None:
        self.button.setEnabled(text is None)
        self.setAcceptDrops(text is None)
        self.title.setText(text or self._idle[0])

    def _pick(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, S.IMPORT_DIALOG, "", S.IMPORT_FILTER)
        if files:
            self.paths_dropped.emit([Path(f) for f in files])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setProperty("hover", True)
            restyle(self)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.setProperty("hover", False)
        restyle(self)

    def dropEvent(self, event: QDropEvent) -> None:
        self.setProperty("hover", False)
        restyle(self)
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.paths_dropped.emit(paths)


class LogPanel(QFrame):
    """Collapsible validation log at the bottom ("REGISTO DE VALIDAÇÃO")."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LogPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 6, 16, 6)
        layout.setSpacing(4)
        head = QHBoxLayout()
        self.toggle = QToolButton()
        self.toggle.setObjectName("LogToggle")
        self.toggle.setText(S.LOG_TITLE)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._toggled)
        head.addWidget(self.toggle)
        head.addStretch(1)
        self.summary = label("", "mono-muted")
        head.addWidget(self.summary)
        layout.addLayout(head)
        self.text = QPlainTextEdit()
        self.text.setObjectName("LogText")
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(2000)
        self.text.setFixedHeight(110)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.text)
        self.text.setVisible(False)  # collapsed until opened
        self.refresh_theme()

    def refresh_theme(self) -> None:
        glyph = "chevron-down" if self.toggle.isChecked() else "chevron-right"
        self.toggle.setIcon(icon(glyph, color("muted"), 14))

    def _toggled(self, open_: bool) -> None:
        self.text.setVisible(open_)
        self.refresh_theme()

    def set_events(self, events: Sequence[tuple[datetime, str, str | None, str]]) -> None:
        tokens = {"OK": "ok"}
        lines = []
        for ts, kind, code, message in events:
            tone = tokens.get(kind, "warn" if kind.startswith(("V", "S")) else "text")
            where = f" {code} ·" if code else ""
            lines.append(
                f'<span style="color:{color("muted")}">{ts:%H:%M:%S}</span> '
                f'<span style="color:{color(tone)}">{kind}</span>{where} {_escape(message)}'
            )
        self.text.clear()
        self.text.appendHtml("<br>".join(lines))
        QTimer.singleShot(0, self._scroll_to_end)

    def _scroll_to_end(self) -> None:
        bar = self.text.verticalScrollBar()
        bar.setValue(bar.maximum())

    def set_summary(self, text: str) -> None:
        self.summary.setText(text)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class FitScrollArea(QScrollArea):
    """A vertical scroll area whose content takes the viewport width and the height its
    word-wrapped labels need at that width (``widgetResizable`` ignores height-for-width,
    which squashes wrapped text and cards)."""

    def __init__(self, content: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setWidget(content)

    def refit(self) -> None:
        content = self.widget()
        if content is None:
            return
        layout = content.layout()
        width = self.viewport().width()
        if layout is not None:
            layout.activate()
            width = max(width, layout.totalMinimumSize().width())
            height = (
                layout.totalHeightForWidth(width)
                if layout.hasHeightForWidth()
                else layout.totalSizeHint().height()
            )
            height = max(height, layout.totalMinimumSize().height())
        else:
            height = content.sizeHint().height()
        content.resize(width, max(height, self.viewport().height()))

    def refit_later(self) -> None:
        # with self as the context, the timer is dropped if the area is destroyed first
        QTimer.singleShot(0, self, self.refit)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.refit()
