"""The "Novo projeto" dialog (PRD §6.2, mockup docs/ui/mimufs-ui-v2-new-project-dark.png)."""

from __future__ import annotations

from pathlib import Path

import platformdirs
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mimufs.core import period
from mimufs.core.project import (
    MAX_ORIENTADORES,
    MAX_UNITS,
    Orientador,
    ProjectError,
    ProjectInfo,
    Unidade,
    default_name,
)
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import pixmap
from mimufs.gui.member_list import MemberList
from mimufs.gui.periods_editor import PeriodsEditor
from mimufs.gui.status import color
from mimufs.gui.widgets import FitScrollArea, label, restyle


def orientadores_of(editor: MemberList) -> tuple[Orientador, ...]:
    return tuple(Orientador(name, included) for name, included in editor.entries())


def extra_units_of(editor: MemberList) -> tuple[Unidade, ...]:
    """The units after the main one (the main one is ``ProjectInfo.unit``)."""
    return tuple(Unidade(name, included) for name, included in editor.entries()[1:])


def default_parent() -> Path:
    return Path(platformdirs.user_documents_dir()) / "mimufs"


def display_path(path: Path) -> str:
    """``~/…`` for paths under the user's home folder (expanded again on create)."""
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


class NewProjectDialog(QDialog):
    def __init__(self, doctor: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("NewProjectDialog")
        self.setWindowTitle(S.NEW_PROJECT_TITLE)
        self.setModal(True)
        self.setMinimumWidth(560)
        self.result_info: ProjectInfo | None = None
        self.result_folder: Path | None = None
        self._folder_edited = False

        # Title and buttons stay put; the fields scroll when the screen is too short for them.
        # FitScrollArea lays the fields out at the height their wrapped help texts need, so
        # nothing is squashed or overlaps, whatever the window size.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 18)
        outer.setSpacing(6)
        outer.addWidget(label(S.NEW_PROJECT_TITLE, "h2"))
        outer.addWidget(label(S.NEW_PROJECT_SUBTITLE, "muted", wrap=True))
        outer.addSpacing(4)
        self.form = QWidget()
        self.form.setObjectName("NewProjectForm")
        layout = QVBoxLayout(self.form)
        layout.setContentsMargins(0, 0, 12, 0)  # room for the scroll bar
        layout.setSpacing(6)
        self.form_scroll = FitScrollArea(self.form)
        self.form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.form_scroll, 1)

        self.units = MemberList(S.UNIT_INCLUDE, S.UNIT_ADD, maximum=MAX_UNITS)
        self.unit = self.units.main
        self.unit_error = label("", "error")
        self._field(layout, S.FIELD_UNIT, self.units, self.unit_error, S.FIELD_UNIT_HELP)
        self.doctor = QLineEdit(doctor)
        self.doctor_error = label("", "error")
        self._field(layout, S.FIELD_DOCTOR, self.doctor, self.doctor_error, S.FIELD_DOCTOR_HELP)
        self.orientadores = MemberList(
            S.ORIENTADOR_INCLUDE,
            S.ORIENTADOR_ADD,
            maximum=MAX_ORIENTADORES,
            placeholder="NOME: M 00000",
        )
        self.orientador = self.orientadores.main
        self.orientador_error = label("", "error")
        self._field(layout, S.FIELD_ORIENTADOR, self.orientadores, self.orientador_error,
                    S.FIELD_ORIENTADOR_HELP)  # fmt: skip
        self.description = QPlainTextEdit()
        self.description.setFixedHeight(64)
        self._field(layout, S.FIELD_DESCRIPTION, self.description, None, None)

        layout.addSpacing(6)
        layout.addWidget(label(S.FIELD_PERIOD, "h3"))
        self.periods = PeriodsEditor(period.previous_year())
        layout.addWidget(self.periods)
        layout.addWidget(label(S.FIELD_PERIOD_HELP, "small", wrap=True))

        # The folder gets a full-width row so the whole path stays readable.
        layout.addSpacing(6)
        layout.addWidget(label(S.FIELD_FOLDER, "h3"))
        folder_row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.textEdited.connect(self._mark_folder_edited)
        choose = QPushButton(S.CHOOSE_FOLDER)
        choose.clicked.connect(self._choose_folder)
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(choose)
        layout.addLayout(folder_row)

        warning = QHBoxLayout()
        warning.setSpacing(8)
        self.warning_icon = QLabel()
        self.warning_icon.setPixmap(pixmap("alert-triangle", color("warn"), 16))
        warning.addWidget(self.warning_icon, 0, Qt.AlignmentFlag.AlignTop)
        warning.addWidget(label(S.FOLDER_WARNING, "small", wrap=True), 1)
        layout.addSpacing(10)
        layout.addLayout(warning)
        layout.addStretch(1)

        layout = outer
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addSpacing(8)
        layout.addWidget(line)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(S.CANCEL)
        cancel.clicked.connect(self.reject)
        self.create_button = QPushButton(S.CREATE_PROJECT)
        self.create_button.setProperty("variant", "primary")
        self.create_button.setDefault(True)
        self.create_button.clicked.connect(self._create)
        buttons.addWidget(cancel)
        buttons.addWidget(self.create_button)
        layout.addLayout(buttons)

        self.unit.textChanged.connect(self._update_folder)
        self.periods.changed.connect(self._update_folder)
        for rows in (self.units.rows_changed, self.orientadores.rows_changed,
                     self.periods.changed):  # fmt: skip
            rows.connect(self._refit)
        self._update_folder()
        self.unit.setFocus()
        self.resize(self.minimumWidth() + 40, self.fitting_height())

    def fitting_height(self) -> int:
        """The height that shows every field without scrolling, capped at 90% of the screen."""
        form = self.form.layout()
        assert form is not None
        width = max(self.width(), self.minimumWidth() + 40) - 48 - 12
        fields = form.totalHeightForWidth(width) if form.hasHeightForWidth() else (
            form.totalSizeHint().height())  # fmt: skip
        outer = self.layout()
        assert outer is not None
        chrome = outer.totalSizeHint().height() - self.form_scroll.sizeHint().height()
        screen = self.screen().availableGeometry().height() if self.screen() else 900
        return int(min(fields + chrome + 8, screen * 0.9))

    def _refit(self) -> None:
        """Rows were added or removed (or an error shown): lay the fields out again and grow
        the dialog to fit them, up to the cap (it never shrinks under the user)."""
        self.form_scroll.refit_later()
        QTimer.singleShot(0, self._grow)

    def _grow(self) -> None:
        wanted = self.fitting_height()
        if wanted > self.height():
            self.resize(self.width(), wanted)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.form_scroll.refit_later()

    def _field(self, layout: QVBoxLayout, title: str, widget: QWidget,
               error: QLabel | None, help_text: str | None) -> None:  # fmt: skip
        layout.addSpacing(6)
        layout.addWidget(label(title, "h3"))
        layout.addWidget(widget)
        if error is not None:
            error.setVisible(False)
            layout.addWidget(error)
        if help_text:
            layout.addWidget(label(help_text, "small", wrap=True))

    def _name(self) -> str:
        current = self.periods.periods_or_none() or period.previous_year()
        return default_name(self.unit.text().strip() or "USF", current)

    def _mark_folder_edited(self) -> None:
        self._folder_edited = True

    def _show_folder(self, path: Path) -> None:
        """The whole path, home shown as ``~``: ``~/Documents/mimufs/USF_Exemplo_2025``."""
        self.folder.setText(display_path(path))
        self.folder.setCursorPosition(0)

    def _update_folder(self) -> None:
        if self._folder_edited:
            return
        self._show_folder(default_parent() / self._name())

    def _choose_folder(self) -> None:
        start = str(default_parent())
        chosen = QFileDialog.getExistingDirectory(self, S.FIELD_FOLDER, start)
        if chosen:
            self._show_folder(Path(chosen) / self._name())
            self._folder_edited = True

    def _show_error(self, widget: QLineEdit, error: QLabel, text: str) -> None:
        widget.setProperty("invalid", bool(text))
        restyle(widget)
        error.setText(text)
        error.setVisible(bool(text))

    def validate(self) -> bool:
        unit_ok = bool(self.unit.text().strip())
        doctor_ok = bool(self.doctor.text().strip())
        orientador_ok = bool(self.orientador.text().strip())
        self._show_error(self.unit, self.unit_error, "" if unit_ok else S.FIELD_UNIT_REQUIRED)
        self._show_error(
            self.doctor, self.doctor_error, "" if doctor_ok else S.FIELD_DOCTOR_REQUIRED
        )
        self._show_error(self.orientador, self.orientador_error,
                         "" if orientador_ok else S.FIELD_ORIENTADOR_REQUIRED)  # fmt: skip
        periods_ok = self.periods.validate() is not None
        self._refit()  # error lines take room
        return (unit_ok and doctor_ok and orientador_ok and periods_ok
                and bool(self.folder.text().strip()))  # fmt: skip

    def _create(self) -> None:
        periods = self.periods.validate()
        if not self.validate() or periods is None:
            return
        try:
            self.result_info = ProjectInfo(
                unit=self.unit.text().strip(),
                doctor=self.doctor.text().strip(),
                periods=periods,
                description=self.description.toPlainText().strip(),
                orientadores=orientadores_of(self.orientadores),
                extra_units=extra_units_of(self.units),
            )
        except ProjectError as exc:
            self._show_error(self.unit, self.unit_error, str(exc))
            return
        self.result_folder = Path(self.folder.text().strip()).expanduser()
        self.accept()
