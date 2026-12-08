"""Ask for the password of an encrypted .zip/.7z dropped on an import zone.

The password lives only in memory for that import: it is never saved, logged or shown again.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.status import status_pixmap
from mimufs.gui.widgets import label


class PasswordDialog(QDialog):
    def __init__(self, archive_name: str, wrong: bool = False,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setObjectName("PasswordDialog")
        self.setWindowTitle(S.PASSWORD_TITLE)
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(label(S.PASSWORD_TITLE, "h2"))
        layout.addWidget(label(S.PASSWORD_BODY.format(name=archive_name), "body", wrap=True))

        self.field = QLineEdit()
        self.field.setPlaceholderText(S.PASSWORD_FIELD)
        self.field.setAccessibleName(S.PASSWORD_FIELD)
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setProperty("invalid", wrong)
        layout.addWidget(self.field)

        row = QHBoxLayout()
        self.show_box = QCheckBox(S.PASSWORD_SHOW)
        self.show_box.toggled.connect(self._toggle_echo)
        row.addWidget(self.show_box)
        row.addStretch(1)
        layout.addLayout(row)

        # Wrong password: icon + colour + label, never colour alone (CLAUDE.md rule 7)
        self.error = QWidget()
        error_row = QHBoxLayout(self.error)
        error_row.setContentsMargins(0, 0, 0, 0)
        error_row.setSpacing(6)
        icon = QLabel()
        icon.setPixmap(status_pixmap(Status.ERROR, 14))
        error_row.addWidget(icon)
        error_row.addWidget(label(S.PASSWORD_WRONG, "error"), 1)
        self.error.setVisible(wrong)
        layout.addWidget(self.error)
        layout.addWidget(label(S.PASSWORD_NOTE, "small", wrap=True))

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.skip_button = QPushButton(S.PASSWORD_SKIP)
        self.skip_button.clicked.connect(self.reject)
        self.open_button = QPushButton(S.PASSWORD_OPEN)
        self.open_button.setProperty("variant", "primary")
        self.open_button.setDefault(True)
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.accept)
        self.field.textChanged.connect(lambda text: self.open_button.setEnabled(bool(text)))
        buttons.addWidget(self.skip_button)
        buttons.addWidget(self.open_button)
        layout.addSpacing(6)
        layout.addLayout(buttons)
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    @property
    def password(self) -> str:
        return self.field.text()

    def _toggle_echo(self, show: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        self.field.setEchoMode(mode)


def ask_password(archive_name: str, wrong: bool, parent: QWidget | None = None) -> str | None:
    """The password typed, or None when the user skips the archive."""
    dialog = PasswordDialog(archive_name, wrong, parent)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.password:
            return dialog.password
        return None
    finally:
        dialog.field.clear()
        dialog.deleteLater()
