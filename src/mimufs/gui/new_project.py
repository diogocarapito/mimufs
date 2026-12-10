"""A new project (PRD §6.2): it opens straight on the project screen at 01 Projeto › Dados do
projeto (no dialog since 2026-12-09); the project is created on "Criar projeto"."""

from __future__ import annotations

from pathlib import Path

import platformdirs
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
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
from mimufs.core.validation.result import Status
from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import pixmap
from mimufs.gui.member_list import MemberList
from mimufs.gui.periods_editor import PeriodsEditor
from mimufs.gui.status import color, status_icon
from mimufs.gui.stepper import StepBar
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


class NewProjectPage(QWidget):
    """Phase 01 of a project not created yet: the same fields as "Dados do projeto", plus the
    folder. Nothing is written until the screen's "Criar projeto" (``submit``)."""

    created = Signal(object, object)  # ProjectInfo, the project folder (Path)
    layout_changed = Signal()  # rows added or removed, errors shown: the page's height changed

    def __init__(self, doctor: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("NewProjectPage")
        self.result_info: ProjectInfo | None = None
        self.result_folder: Path | None = None
        self._folder_edited = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(6)
        layout.addWidget(label(S.PROJECT_PAGE_TITLE, "title"))
        layout.addWidget(label(S.NEW_PROJECT_SUBTITLE, "muted", wrap=True))
        layout.addSpacing(4)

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

        self.unit.textChanged.connect(self._update_folder)
        self.periods.changed.connect(self._update_folder)
        for rows in (self.units.rows_changed, self.orientadores.rows_changed,
                     self.periods.changed):  # fmt: skip
            rows.connect(self.layout_changed)
        self._update_folder()
        self.unit.setFocus()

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
        self.layout_changed.emit()  # error lines take room
        return (unit_ok and doctor_ok and orientador_ok and periods_ok
                and bool(self.folder.text().strip()))  # fmt: skip

    def submit(self) -> bool:
        """Check the fields; if they are right, emit ``created`` (the caller creates it)."""
        periods = self.periods.validate()
        if not self.validate() or periods is None:
            return False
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
            return False
        self.result_folder = Path(self.folder.text().strip()).expanduser()
        self.created.emit(self.result_info, self.result_folder)
        return True


class NewProjectView(QWidget):
    """ "+ Novo projeto" opens straight on the project screen, at 01 Projeto › Dados do projeto
    (no dialog): the step bar shows the later phases locked until the project exists."""

    cancelled = Signal()

    def __init__(self, doctor: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page = NewProjectPage(doctor)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stepbar = StepBar()
        for number, _name in S.PHASES:
            self.stepbar.set_status(number, Status.PENDING if number == "01" else None)
        self.stepbar.set_current("01")
        root.addWidget(self.stepbar)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._sidebar())
        body.addWidget(self._main(), 1)
        root.addLayout(body, 1)
        self.page.layout_changed.connect(self.page_scroll.refit_later)

    def _sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(296)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        header = QFrame()
        header.setObjectName("ProjectHeader")
        head = QVBoxLayout(header)
        head.setContentsMargins(16, 16, 16, 14)
        head.setSpacing(2)
        head.addWidget(label(S.PROJECT_KICKER, "kicker"))
        head.addWidget(label(S.NEW_PROJECT_TITLE, "h3"))
        lay.addWidget(header)
        phase = label(f"01 · {dict(S.PHASES)['01']}".upper(), name="SidebarPhase")
        phase.setContentsMargins(16, 14, 16, 6)
        lay.addWidget(phase)
        nav = QTreeWidget()
        nav.setObjectName("PhaseNav")
        nav.setHeaderHidden(True)
        nav.setIndentation(0)
        nav.setRootIsDecorated(False)
        item = QTreeWidgetItem(nav, [S.PHASE_SUBSTEPS["01"][0]])
        item.setIcon(0, status_icon(Status.PENDING))
        nav.setCurrentItem(item)
        lay.addWidget(nav, 1)
        return side

    def _main(self) -> QWidget:
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QFrame()
        top.setObjectName("TopBar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(20, 10, 20, 10)
        crumbs = f"01 {dict(S.PHASES)['01']}  ›  {S.PHASE_SUBSTEPS['01'][0]}"
        top_layout.addWidget(label(crumbs, name="Breadcrumb"), 1)
        lay.addWidget(top)
        # FitScrollArea lays the fields out at the height their wrapped help texts need, so
        # nothing is squashed or overlaps, whatever the window size.
        self.page_scroll = FitScrollArea(self.page)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.page_scroll, 1)
        footer = QFrame()
        footer.setObjectName("Footer")
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(20, 10, 20, 10)
        self.cancel_button = QPushButton(S.CANCEL)
        self.cancel_button.clicked.connect(self.cancelled)
        foot.addWidget(self.cancel_button)
        foot.addWidget(label(S.SUBSTEP_OF.format(n=1, total=1), name="FooterText"))
        foot.addStretch(1)
        self.create_button = QPushButton(S.CREATE_PROJECT)
        self.create_button.setProperty("variant", "primary")
        self.create_button.setDefault(True)
        self.create_button.clicked.connect(self.page.submit)
        foot.addWidget(self.create_button)
        lay.addWidget(footer)
        return main
