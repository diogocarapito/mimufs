"""Confirm removing a recent project (the X on its card, PRD §6.2).

By default the project only leaves the recent list and its files stay on disk. A checkbox also
moves its files to the OS trash, where they can still be recovered: mimufs never deletes a
project outright (CLAUDE.md rule 4).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from mimufs.core.project import project_files
from mimufs.gui import strings_pt as S
from mimufs.gui.widgets import label, restyle
from mimufs.settings import RecentProject


def trash_name(platform: str = sys.platform) -> str:
    return S.TRASH_NAME_WINDOWS if platform.startswith("win") else S.TRASH_NAME


def move_to_trash(path: Path) -> bool:
    """Move a file or folder to the OS trash (Finder Lixo, Windows Reciclagem, XDG trash)."""
    result: object = QFile.moveToTrash(str(path))
    return bool(result[0] if isinstance(result, tuple) else result)


def describe(paths: list[Path], db_path: Path) -> str:
    """ "USF_2024.mimufs, raw/, exports/" (folders relative to the project folder)."""
    names = []
    for path in paths:
        if path == db_path or path.is_file():
            names.append(path.name)
        else:
            names.append(f"{path.relative_to(db_path.parent).as_posix()}/")
    return ", ".join(names)


class RemoveProjectDialog(QDialog):
    """Remover da lista, optionally moving the project's files to the trash."""

    def __init__(self, entry: RecentProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.entry = entry
        self.db_path = Path(entry.path)
        self.trash = trash_name()
        self.files = project_files(self.db_path) if self.db_path.is_file() else []
        self.setObjectName("RemoveProjectDialog")
        self.setWindowTitle(S.REMOVE_PROJECT_TITLE)
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(label(S.REMOVE_PROJECT_TITLE, "h2"))
        # the doctor first, as on the card: two doctors of one unit have look-alike projects
        name = " · ".join(x for x in (entry.doctor, entry.name or self.db_path.stem) if x)
        layout.addWidget(label(S.REMOVE_PROJECT_BODY.format(name=name), "body", wrap=True))
        layout.addWidget(label(str(self.db_path), "mono-muted", wrap=True))

        self.trash_box = QCheckBox(S.REMOVE_PROJECT_TRASH.format(trash=self.trash))
        self.trash_note = label(
            S.REMOVE_PROJECT_TRASH_NOTE.format(
                trash=self.trash, files=describe(self.files, self.db_path)
            ),
            "small",
            wrap=True,
        )
        # Another project in the same folder keeps raw/, exports/ and logs/ (project_files).
        folder = self.db_path.parent
        self._shared = not any(p.is_dir() for p in self.files) and any(
            (folder / sub).exists() for sub in ("raw", "exports", "logs")
        )
        self.shared_note = label(S.REMOVE_PROJECT_SHARED_NOTE, "small", wrap=True)
        self.keep_note = label(S.REMOVE_PROJECT_KEEP_NOTE, "small", wrap=True)
        if self.files:
            layout.addSpacing(4)
            layout.addWidget(self.trash_box)
            layout.addWidget(self.keep_note)
            layout.addWidget(self.trash_note)
            layout.addWidget(self.shared_note)
        else:
            layout.addWidget(label(S.REMOVE_PROJECT_MISSING, "small", wrap=True))

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.cancel_button = QPushButton(S.CANCEL)
        self.cancel_button.clicked.connect(self.reject)
        self.remove_button = QPushButton(S.RECENT_REMOVE)
        self.remove_button.clicked.connect(self.accept)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.remove_button)
        layout.addSpacing(8)
        layout.addLayout(buttons)

        self.trash_box.toggled.connect(self._sync)
        self._sync(False)
        self.cancel_button.setDefault(True)  # Enter never removes by accident
        self.cancel_button.setFocus()

    @property
    def move_files(self) -> bool:
        return bool(self.files) and self.trash_box.isChecked()

    def _sync(self, checked: bool) -> None:
        self.keep_note.setVisible(not checked)
        self.trash_note.setVisible(checked)
        self.shared_note.setVisible(checked and self._shared)
        if checked:
            self.remove_button.setText(S.REMOVE_PROJECT_CONFIRM_TRASH.format(trash=self.trash))
            self.remove_button.setProperty("variant", "danger")
        else:
            self.remove_button.setText(S.RECENT_REMOVE)
            self.remove_button.setProperty("variant", None)
        restyle(self.remove_button)
        self.adjustSize()
