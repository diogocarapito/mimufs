"""The horizontal step bar under the title bar: the 6 phases in order, each with its status.

Every phase shows icon + colour + label (CLAUDE.md rule 7): ✓ Concluído, ⚠ Incompleto,
⊗ Com erros, ○ Por fazer, 🔒 Bloqueado. Clicking a phase opens it; its sub-steps then fill the
left bar.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import pixmap
from mimufs.gui.status import LOCKED, color, look
from mimufs.gui.widgets import label, restyle


class StepItem(QFrame):
    clicked = Signal(str)

    def __init__(self, number: str, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.number = number
        self.setObjectName("StepItem")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("current", False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)
        self.icon = QLabel()
        layout.addWidget(self.icon)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.title = label(f"{number}  {name}", name="StepTitle")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.state_label = label("", name="StepState")
        self.state_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        texts.addWidget(self.title)
        texts.addWidget(self.state_label)
        layout.addLayout(texts)
        self.state = "pend"
        self.status: Status | None = Status.PENDING

    def set_status(self, status: Status | None, detail: str = "") -> None:
        """``None`` = locked (not available yet)."""
        self.status = status
        lk = LOCKED if status is None else look(status)
        self.state = "locked" if status is None else lk.state
        text = S.PHASE_STATE[self.state]
        self.state_label.setText(f"{text} · {detail}" if detail else text)
        self.icon.setPixmap(pixmap(lk.glyph, color(lk.token), 20))
        for widget in (self, self.title, self.state_label):
            widget.setProperty("state", self.state)
            restyle(widget)
        self.setToolTip(f"{self.title.text()} · {text}")

    def set_current(self, current: bool) -> None:
        self.setProperty("current", current)
        restyle(self)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.number)


class StepBar(QFrame):
    phase_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StepBar")
        self.setAccessibleName(S.PHASE_STEPS_TITLE)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(6)
        self.items: dict[str, StepItem] = {}
        for n, (number, name) in enumerate(S.PHASES):
            if n:
                line = QFrame()
                line.setObjectName("StepLine")
                line.setFixedHeight(1)
                line.setMinimumWidth(12)
                line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                layout.addWidget(line, 1, Qt.AlignmentFlag.AlignVCenter)
            item = StepItem(number, name)
            item.clicked.connect(self.phase_selected)
            self.items[number] = item
            layout.addWidget(item)

    def set_status(self, number: str, status: Status | None, detail: str = "") -> None:
        self.items[number].set_status(status, detail)

    def set_current(self, number: str) -> None:
        for key, item in self.items.items():
            item.set_current(key == number)
