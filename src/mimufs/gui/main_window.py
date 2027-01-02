"""Main window: title bar + the landing page or an open project (TECH_SPECS §14.1, docs/ui/)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mimufs import update
from mimufs.core.dictionaries import Dictionaries
from mimufs.core.discover import Discovery, DiscoveryCancelled, discover
from mimufs.core.project import Project, ProjectError, ProjectInfo, doctor_display
from mimufs.gui import strings_pt as S
from mimufs.gui.dictionaries_dialog import DictionaryManager
from mimufs.gui.home import HomePage
from mimufs.gui.iconset import icon
from mimufs.gui.new_project import Mode, NewProjectView, StartDialog, display_path
from mimufs.gui.project_view import ProjectView
from mimufs.gui.remove_project import RemoveProjectDialog, describe, move_to_trash
from mimufs.gui.settings_dialog import SettingsDialog
from mimufs.gui.theme.palette import TOKENS, ThemeName, apply_theme, current_theme, effective_theme
from mimufs.gui.update_dialog import UpdateDialog, UpdateNotice
from mimufs.gui.widgets import ElidedLabel
from mimufs.gui.workers import Worker, WorkerPool, install_gc_guard
from mimufs.settings import RecentProject, SettingsStore, data_dir


def project_heading(info: ProjectInfo) -> str:
    """The open project in the title bar: «ANA SOUSA · USF Exemplo · 2024», the doctor first
    (as on the recent cards: several doctors of one unit keep look-alike projects), without the
    professional number. No doctor: «USF Exemplo · 2024»."""
    return " · ".join(x for x in (doctor_display(info.doctor), info.title) if x)


class TitleBar(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(48)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(14)

        self.app_name = QPushButton(S.APP_NAME)
        self.app_name.setObjectName("AppName")
        self.app_name.setCursor(Qt.CursorShape.PointingHandCursor)
        self.app_name.setFlat(True)
        self.project_name = ElidedLabel(S.NO_PROJECT)
        self.project_name.setObjectName("ProjectName")
        self.update_notice = UpdateNotice()

        self.theme_button = QToolButton()
        self.theme_button.setObjectName("IconButton")
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button = QToolButton()
        self.settings_button.setObjectName("IconButton")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.setToolTip(S.SETTINGS_TITLE)

        layout.addWidget(self.app_name)
        layout.addWidget(self.project_name)
        layout.addStretch(1)
        layout.addWidget(self.update_notice)
        layout.addSpacing(4)
        layout.addWidget(self.theme_button)
        layout.addWidget(self.settings_button)

    def set_project(self, text: str, tooltip: str = "") -> None:
        self.project_name.setText(text)
        self.project_name.setToolTip(tooltip)

    def apply_theme(self, theme: ThemeName) -> None:
        t = TOKENS[theme]
        self.update_notice.apply_theme(theme)
        self.theme_button.setIcon(icon("brightness", t["text"]))
        self.theme_button.setToolTip(S.THEME_TO_LIGHT if theme == "dark" else S.THEME_TO_DARK)
        self.settings_button.setIcon(icon("settings", t["muted"]))


class MainWindow(QMainWindow):
    """Title bar + either the landing page or an open project."""

    def __init__(
        self,
        store: SettingsStore | None = None,
        dictionaries: Dictionaries | None = None,
    ) -> None:
        super().__init__()
        self.store = store or SettingsStore()
        self.dictionaries = dictionaries or Dictionaries(data_dir() / "dicionarios")
        install_gc_guard()  # Qt objects must only be destroyed in the GUI thread
        self.workers = WorkerPool()
        self.update_dialog: UpdateDialog | None = None
        self.project: Project | None = None
        self.view: ProjectView | None = None
        self.new_view: NewProjectView | None = None  # "+ Novo projeto" before it is created
        self.trash: Callable[[Path], bool] = move_to_trash  # tests swap it: no real Trash
        # "Abrir pasta com extrações" asks for the folder (tests swap it: no real dialog)
        self.ask_source_folder: Callable[[], Path | None] = self._ask_source_folder
        self.discovering = False  # a folder is being read for a new project
        self.setWindowTitle(S.APP_NAME)
        self.resize(1360, 860)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.title_bar = TitleBar()
        self.pages = QStackedWidget()
        self.home = HomePage(self.dictionaries)
        self.pages.addWidget(self.home)
        layout.addWidget(self.title_bar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        self.title_bar.theme_button.clicked.connect(self.toggle_theme)
        self.title_bar.settings_button.clicked.connect(self.open_settings)
        self.title_bar.app_name.clicked.connect(self.go_home)
        self.home.new_requested.connect(self.new_project)
        self.home.open_requested.connect(self.open_project_dialog)
        self.home.recent_requested.connect(lambda path: self.open_path(Path(path)))
        self.home.remove_requested.connect(self.remove_recent)
        self.home.dictionaries_requested.connect(self.open_dictionaries)
        self.apply_theme(effective_theme(self.store.load().theme))
        self.refresh_home()
        known = update.known_update(self.store.load())  # found on an earlier launch
        if known is not None:
            self.title_bar.update_notice.show_info(known)

    # ------------------------------------------------------------------------------ theme

    @property
    def theme(self) -> ThemeName:
        app = QApplication.instance()
        return current_theme(cast(QApplication, app))

    def apply_theme(self, theme: ThemeName) -> None:
        app = cast(QApplication, QApplication.instance())
        apply_theme(app, theme)
        self.title_bar.apply_theme(theme)
        self.home.refresh_theme()
        if self.view is not None:
            self.view.refresh_theme()

    def toggle_theme(self) -> None:
        new: ThemeName = "light" if self.theme == "dark" else "dark"
        self.store.update(theme=new)
        self.apply_theme(new)

    # --------------------------------------------------------------------------- projects

    def refresh_home(self) -> None:
        self.home.set_recent(self.store.load().recent_projects)
        self.home.refresh_dictionaries()
        self.home.refresh_theme()

    def go_home(self) -> None:
        self._drop_new_view()  # a project not created yet is simply dropped
        self.pages.setCurrentWidget(self.home)
        self.title_bar.set_project(S.NO_PROJECT)
        self.refresh_home()

    def new_project(self) -> StartDialog:
        """ "+ Novo projeto": ask how to start (from scratch, or from a folder of exports)."""
        dialog = StartDialog(self)
        dialog.accepted.connect(lambda: self._start(dialog.choice))
        dialog.open()
        return dialog

    def _start(self, choice: str | None) -> None:
        if choice == "scratch":
            self.open_new_view("scratch")
        elif choice == "folder":
            self.new_from_folder()

    def _ask_source_folder(self) -> Path | None:
        chosen = QFileDialog.getExistingDirectory(self, S.START_FOLDER_DIALOG, str(Path.home()))
        return Path(chosen) if chosen else None

    def new_from_folder(self) -> None:
        """Open the new-project screen at once, reading the chosen folder in a worker (progress
        and «Cancelar», as in 03), then fill the form with what the folder says."""
        source = self.ask_source_folder()
        if source is None or self.discovering:
            return
        self.discovering = True
        cancel = threading.Event()
        view = self.open_new_view("full", loading=source)
        view.cancelled.connect(cancel.set)
        worker = Worker(discover, [source], with_progress=True, fraction=True,
                        cancel=cancel.is_set)  # fmt: skip
        worker.signals.progress.connect(view.set_progress)
        self.workers.start(
            worker,
            on_finished=lambda found: self._discovered(source, found, view),
            on_failed=lambda exc: self._discover_failed(exc, view),
        )

    def _discovered(self, source: Path, found: Discovery, view: NewProjectView) -> None:
        self.discovering = False
        if self.new_view is not view:  # cancelled meanwhile: the landing page is showing
            return
        if found.files == 0:  # nothing to import: the plain form
            box = QMessageBox(QMessageBox.Icon.Information, S.DISCOVER_NONE,
                              S.DISCOVER_NONE_BODY.format(folder=display_path(source)),
                              parent=self)  # fmt: skip
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.open()
            self.open_new_view("full")
            return
        self.open_new_view("folder", found, source)

    def _discover_failed(self, exc: BaseException, view: NewProjectView) -> None:
        self.discovering = False
        if isinstance(exc, DiscoveryCancelled) or self.new_view is not view:
            return
        self.go_home()
        QMessageBox.warning(self, S.DISCOVER_FAILED, type(exc).__name__)

    def open_new_view(self, mode: Mode = "full", discovery: Discovery | None = None,
                      source: Path | None = None,
                      loading: Path | None = None) -> NewProjectView:  # fmt: skip
        """The project screen at 01 Projeto with the new-project form (nothing written yet);
        ``loading``: the folder is still being read, so the screen shows its progress."""
        self._drop_new_view()
        view = NewProjectView(self.store.load().doctor_name, mode=mode, discovery=discovery,
                              source=source, loading=loading)  # fmt: skip
        view.page.created.connect(self._create_project)
        view.cancelled.connect(self.go_home)
        self.new_view = view
        self.pages.addWidget(view)
        self.pages.setCurrentWidget(view)
        self.title_bar.set_project(S.NEW_PROJECT_TITLE)
        return view

    def _create_project(self, info: ProjectInfo, folder: Path) -> Project | None:
        """Create it and open it: at the first report's tutorial, or, when it was started from
        a folder of exports, import that folder and open «Rever e continuar»."""
        source = self.new_view.page.source if self.new_view is not None else None
        try:
            project = Project.create(folder, info)
        except ProjectError as exc:
            QMessageBox.warning(self, S.CREATE_FAILED, str(exc))
            return None
        if not self.store.load().doctor_name and info.doctor:
            self.store.update(doctor_name=info.doctor)
        view = self.show_project(project)
        self._drop_new_view()
        if source is not None:
            view.import_paths([source], then=("gate",))
        return project

    def _drop_new_view(self) -> None:
        if self.new_view is not None:
            self.pages.removeWidget(self.new_view)
            self.new_view.deleteLater()
            self.new_view = None

    def open_project_dialog(self) -> None:
        start = str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, S.OPEN_PROJECT_TITLE, start, S.OPEN_PROJECT_FILTER
        )
        if path:
            self.open_path(Path(path))

    def open_path(self, path: Path) -> Project | None:
        # Opening may check every report again (after an update): show that it is working.
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            project = Project.open(path)
        except ProjectError as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, S.OPEN_FAILED, str(exc))
            return None
        except BaseException:
            QApplication.restoreOverrideCursor()
            raise
        QApplication.restoreOverrideCursor()
        self.show_project(project)
        return project

    def show_project(self, project: Project) -> ProjectView:
        if self.view is not None:
            self.view.stop()
            self.pages.removeWidget(self.view)
            self.view.deleteLater()
        if self.project is not None and self.project is not project:
            self.workers.wait(10_000)
            self.project.close()
        self.project = project
        self.view = ProjectView(project, self.workers)
        self.view.progress_changed.connect(self._remember)
        self.pages.addWidget(self.view)
        self.pages.setCurrentWidget(self.view)
        self._remember(self.view.progress)
        return self.view

    def remove_recent(self, path: str) -> RemoveProjectDialog | None:
        """The X on a recent card: confirm, then forget it (and maybe trash its files)."""
        entry = next((r for r in self.store.load().recent_projects if r.path == path), None)
        if entry is None:
            return None
        dialog = RemoveProjectDialog(entry, self)
        dialog.accepted.connect(lambda: self._remove_project(dialog))
        dialog.open()
        return dialog

    def _remove_project(self, dialog: RemoveProjectDialog) -> None:
        if dialog.move_files:
            if self.project is not None and self.project.db_path == dialog.db_path:
                self.close_project()  # DuckDB holds the file open
            failed = [p for p in dialog.files if p.exists() and not self.trash(p)]
            if failed:
                body = S.REMOVE_PROJECT_FAILED_BODY.format(
                    trash=dialog.trash, files=describe(failed, dialog.db_path)
                )
                QMessageBox.warning(self, S.REMOVE_PROJECT_FAILED, body)
                self.refresh_home()
                return
            with suppress(OSError):
                dialog.db_path.parent.rmdir()  # only if nothing else is left in it
        self.store.forget_project(dialog.entry.path)
        self.refresh_home()

    def close_project(self) -> None:
        if self.view is not None:
            self.view.stop()  # a running build stops at its next check
            self.pages.removeWidget(self.view)
            self.view.deleteLater()
            self.view = None
        if self.project is not None:
            self.workers.wait(10_000)
            self.project.close()
            self.project = None
        self.go_home()

    def _remember(self, progress: str) -> None:
        """Keep the recent card and the title bar up to date (phase 01 may rename the doctor
        or the unit: the view refreshes, and says so, after every save)."""
        if self.project is None:
            return
        info = self.project.info
        tooltip = "\n".join(x for x in (info.doctor, display_path(self.project.db_path)) if x)
        self.title_bar.set_project(project_heading(info), tooltip)
        self.store.remember_project(
            RecentProject(
                path=str(self.project.db_path),
                name=info.title,
                doctor=info.doctor,
                description=info.description,
                progress=progress,
                last_opened=datetime.now().replace(microsecond=0),
            )
        )

    # ---------------------------------------------------------------------------- dialogs

    def open_settings(self) -> SettingsDialog:
        dialog = SettingsDialog(self.store, self.workers, parent=self)
        dialog.theme_changed.connect(lambda t: self.apply_theme(effective_theme(t)))
        dialog.update_found.connect(self.show_update)
        dialog.open()
        return dialog

    def open_dictionaries(self) -> DictionaryManager:
        dialog = DictionaryManager(self.dictionaries, self)
        dialog.finished.connect(lambda _r: self.home.refresh_dictionaries())
        dialog.open()
        return dialog

    # ----------------------------------------------------------------------------- update

    def start_update_check(self) -> None:
        """The automatic start-up check (at most every 24 h, only if enabled)."""
        if not update.is_due(self.store.load()):
            return
        self.workers.start(
            Worker(update.startup_check, self.store), on_finished=self._on_update_result
        )

    def _on_update_result(self, info: object) -> None:
        if isinstance(info, update.UpdateInfo):
            self.show_update(info)

    def show_update(self, info: update.UpdateInfo) -> UpdateDialog:
        """The dialog, plus the title-bar button that stays until installed or ignored."""
        notice = self.title_bar.update_notice
        notice.show_info(info)
        dialog = UpdateDialog(info, self.store, self, open_url=notice.open_url)
        dialog.finished.connect(lambda _result: self._after_update_dialog(dialog))
        self.update_dialog = dialog
        dialog.open()
        return dialog

    def _after_update_dialog(self, dialog: UpdateDialog) -> None:
        if dialog.ignored:
            self.title_bar.update_notice.clear()
