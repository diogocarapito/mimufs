"""A new project (PRD §6.2).

"+ Novo projeto" first asks how to start (:class:`StartDialog`):

* **Começar do zero**: a short form (unit and period only), then the first report's tutorial;
* **Abrir pasta com extrações**: the folder is read (``core.discover``) and the full form opens
  filled with what was found; "Criar projeto" then imports the folder.

The form sits on the project screen at 01 Projeto › Dados do projeto (no dialog since
2026-12-09); nothing is written until "Criar projeto"."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import platformdirs
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QDialog,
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
from mimufs.core.discover import Discovery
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
from mimufs.gui.widgets import FitScrollArea, ProgressCard, card, label, restyle

#: "full": every field, typed by hand; "scratch": unit and period only (the tutorial follows);
#: "folder": every field, filled from a folder of exports that is imported on create
Mode = Literal["full", "scratch", "folder"]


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

    def __init__(self, doctor: str = "", parent: QWidget | None = None, *, mode: Mode = "full",
                 discovery: Discovery | None = None,
                 source: Path | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setObjectName("NewProjectPage")
        self.mode: Mode = mode
        self.source = source  # the folder of exports to import on create ("folder" mode)
        self.result_info: ProjectInfo | None = None
        self.result_folder: Path | None = None
        self._folder_edited = False
        found = discovery if mode == "folder" else None
        #: "Encontrado nos ficheiros" / "Não encontrado…" under each field ("folder" mode)
        self.found_notes: dict[str, QLabel] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(6)
        layout.addWidget(label(S.PROJECT_PAGE_TITLE, "title"))
        subtitle = {"full": S.NEW_PROJECT_SUBTITLE, "scratch": S.NEW_PROJECT_SCRATCH_SUBTITLE,
                    "folder": S.NEW_PROJECT_FOLDER_SUBTITLE}[mode]  # fmt: skip
        layout.addWidget(label(subtitle, "muted", wrap=True))
        layout.addSpacing(4)
        if found is not None and source is not None:
            layout.addWidget(self._summary(found, source))

        self.units = MemberList(S.UNIT_INCLUDE, S.UNIT_ADD, maximum=MAX_UNITS)
        self.unit = self.units.main
        self.unit_error = label("", "error")
        self._field(layout, S.FIELD_UNIT, self.units, self.unit_error, S.FIELD_UNIT_HELP)
        self._found_note(layout, "unit", found, found is not None and bool(found.units))
        # the files name the doctor more surely than Definições (another user's, an old name)
        self.doctor = QLineEdit((found.doctor if found else "") or doctor)
        self.doctor_error = label("", "error")
        self.description = QPlainTextEdit()
        self.description.setFixedHeight(64)
        self.orientadores = MemberList(
            S.ORIENTADOR_INCLUDE,
            S.ORIENTADOR_ADD,
            maximum=MAX_ORIENTADORES,
            placeholder="NOME: M 00000",
        )
        self.orientador = self.orientadores.main
        self.orientador_error = label("", "error")
        if mode != "scratch":  # from scratch: filled later (Definições, S05, 01 Projeto)
            self._field(layout, S.FIELD_DOCTOR, self.doctor, self.doctor_error,
                        S.FIELD_DOCTOR_HELP)  # fmt: skip
            self._found_note(layout, "doctor", found, found is not None and bool(found.doctor),
                             fallback=S.FROM_SETTINGS if doctor else "")  # fmt: skip
            self._field(layout, S.FIELD_ORIENTADOR, self.orientadores, self.orientador_error,
                        S.FIELD_ORIENTADOR_HELP)  # fmt: skip
            self._found_note(layout, "orientador", found,
                             found is not None and bool(found.orientador))  # fmt: skip
            self._field(layout, S.FIELD_DESCRIPTION, self.description, None, None)
        else:  # kept (hidden) so submit() reads them like in the other modes
            for widget in (self.doctor, self.doctor_error, self.orientadores,
                           self.orientador_error, self.description):  # fmt: skip
                widget.setParent(self)
                widget.hide()

        layout.addSpacing(6)
        layout.addWidget(label(S.FIELD_PERIOD, "h3"))
        self.periods = PeriodsEditor((found.periods if found else ()) or period.previous_year())
        layout.addWidget(self.periods)
        self._found_note(layout, "period", found, found is not None and bool(found.periods))
        layout.addWidget(label(S.FIELD_PERIOD_HELP, "small", wrap=True))
        if found is not None:
            if found.units:
                self.units.set_entries([(name, True) for name in found.units])
            if found.orientador:
                self.orientadores.set_entries([(found.orientador, True)])
            self.orientadores.set_completions(found.doctors)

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

        self.unit = self.units.main  # set_entries may have rebuilt the rows
        self.orientador = self.orientadores.main
        self.unit.textChanged.connect(self._update_folder)
        self.doctor.textChanged.connect(self._update_folder)
        self.periods.changed.connect(self._update_folder)
        for rows in (self.units.rows_changed, self.orientadores.rows_changed,
                     self.periods.changed):  # fmt: skip
            rows.connect(self.layout_changed)
        self._update_folder()
        self.unit.setFocus()

    def _summary(self, found: Discovery, source: Path) -> QFrame:
        """What the folder holds: shown above the fields in "folder" mode."""
        frame, lay = card()
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)
        lay.addWidget(label(S.DISCOVER_SUMMARY.format(
            n=found.recognised, reports=len(found.reports), folder=display_path(source)
        ), "body", wrap=True))  # fmt: skip
        others = found.appointments + found.archives
        if others:
            lay.addWidget(label(S.DISCOVER_OTHERS.format(n=others), "small", wrap=True))
        if found.unused:
            lay.addWidget(label(S.DISCOVER_UNUSED.format(n=found.unused), "small", wrap=True))
        if found.unreadable:
            lay.addWidget(label(S.DISCOVER_UNREADABLE.format(n=found.unreadable), "small",
                                wrap=True))  # fmt: skip
        lay.addWidget(label(S.DISCOVER_IMPORT_NOTE, "small", wrap=True))
        return frame

    def _found_note(self, layout: QVBoxLayout, key: str, found: Discovery | None,
                    ok: bool, fallback: str = "") -> None:  # fmt: skip
        """Under a field filled from the files: where its value came from (icon + text).
        ``fallback``: the note when the files had nothing but the field was filled anyway."""
        if found is None:
            return
        if not ok and fallback:
            note = label(fallback, "small", wrap=True)
            layout.addWidget(note)
            self.found_notes[key] = note
            return
        row = QHBoxLayout()
        row.setSpacing(6)
        mark = QLabel()
        mark.setPixmap(pixmap("circle-check" if ok else "alert-triangle",
                              color("ok" if ok else "warn"), 14))  # fmt: skip
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        note = label(S.FOUND_IN_FILES if ok else S.NOT_FOUND_IN_FILES, "small", wrap=True)
        row.addWidget(note, 1)
        layout.addLayout(row)
        self.found_notes[key] = note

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
        return default_name(self.unit.text().strip() or "USF", current, self.doctor.text())

    def _mark_folder_edited(self) -> None:
        self._folder_edited = True

    def _show_folder(self, path: Path) -> None:
        """The whole path, home as ``~``: ``~/Documents/mimufs/ANA_SOUSA_USF_Exemplo_2025``."""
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
        short = self.mode == "scratch"  # doctor and orientador are not asked
        doctor_ok = short or bool(self.doctor.text().strip())
        orientador_ok = short or bool(self.orientador.text().strip())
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

    def __init__(self, doctor: str = "", parent: QWidget | None = None, *, mode: Mode = "full",
                 discovery: Discovery | None = None, source: Path | None = None,
                 loading: Path | None = None) -> None:  # fmt: skip
        """``loading``: a folder still being read («Abrir pasta com extrações»): the screen shows
        the reading in progress, and the filled form replaces it when the reading ends."""
        super().__init__(parent)
        self.loading = loading
        self.loading_card: ProgressCard | None = None
        self.page = NewProjectPage(doctor, mode=mode, discovery=discovery, source=source)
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
        if self.loading is not None:
            self.page_scroll.setVisible(False)
            lay.addWidget(self._loading_page(self.loading), 1)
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
        self.create_button.setEnabled(self.loading is None)
        foot.addWidget(self.create_button)
        lay.addWidget(footer)
        return main

    def _loading_page(self, folder: Path) -> QWidget:
        """The folder being read: the same progress card as the dataset build, with «Cancelar»
        (back to the landing page, nothing written)."""
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(10)
        lay.addWidget(label(S.DISCOVER_TITLE, "title"))
        lay.addWidget(
            label(S.DISCOVER_BODY.format(folder=display_path(folder)), "muted", wrap=True)
        )
        self.loading_card = ProgressCard()
        self.loading_card.cancelled.connect(self.cancel_loading)
        self.loading_card.start(S.DISCOVER_BUSY, cancellable=True)
        lay.addWidget(self.loading_card)
        lay.addStretch(1)
        return box

    def set_progress(self, pct: int, name: str) -> None:
        if self.loading_card is not None:
            self.loading_card.set_progress(pct, S.DISCOVER_FILE.format(name=name) if name else "")

    def cancel_loading(self) -> None:
        if self.loading_card is not None:
            self.loading_card.set_cancelling(S.DISCOVER_CANCELLING)
        self.cancelled.emit()


class StartOption(QFrame):
    """One way to start: icon, bold title and a line of explanation. A click, Enter or Space
    picks it (a frame, not a button: buttons don't size wrapped text)."""

    clicked = Signal()

    def __init__(self, icon_name: str, title: str, body: str,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setObjectName("StartOption")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(title)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(14)
        mark = QLabel()
        mark.setPixmap(pixmap(icon_name, color("accent_text"), 22))
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label(title, name="StartOptionTitle"))
        texts.addWidget(label(body, "muted", wrap=True))
        row.addLayout(texts, 1)
        for child in self.findChildren(QLabel):
            child.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        inside = self.rect().contains(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and inside:
            self.clicked.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(event)


class StartDialog(QDialog):
    """ "+ Novo projeto": start from scratch (the tutorial guides the extractions) or from a
    folder of exports already extracted. ``choice`` is "scratch" or "folder" once accepted."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StartDialog")
        self.setWindowTitle(S.NEW_PROJECT_TITLE)
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(560)
        self.choice: Literal["scratch", "folder"] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(label(S.START_TITLE, "h2"))
        layout.addWidget(label(S.START_BODY, "muted", wrap=True))
        layout.addSpacing(4)
        self.scratch_button = StartOption("book", S.START_SCRATCH, S.START_SCRATCH_BODY)
        self.scratch_button.clicked.connect(lambda: self._choose("scratch"))
        self.folder_button = StartOption("folder", S.START_FOLDER, S.START_FOLDER_BODY)
        self.folder_button.clicked.connect(lambda: self._choose("folder"))
        layout.addWidget(self.scratch_button)
        layout.addWidget(self.folder_button)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton(S.CANCEL)
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)
        layout.addSpacing(6)
        layout.addLayout(buttons)

    def _choose(self, choice: Literal["scratch", "folder"]) -> None:
        self.choice = choice
        self.accept()
