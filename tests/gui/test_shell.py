"""The M0 GUI shell: window, themes, update dialog and button, workers (pytest-qt)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from pytestqt.qtbot import QtBot

from mimufs import update
from mimufs.core.dictionaries import Dictionaries
from mimufs.gui import strings_pt as S
from mimufs.gui.app import app_icon, app_icon_name, set_process_app_name
from mimufs.gui.main_window import MainWindow
from mimufs.gui.theme.palette import TOKENS, build_qss, current_theme
from mimufs.gui.update_dialog import UpdateDialog
from mimufs.gui.workers import Worker, WorkerPool
from mimufs.settings import SettingsStore

pytestmark = pytest.mark.gui


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    return SettingsStore(tmp_path / "settings.json")


@pytest.fixture
def window(qtbot: QtBot, store: SettingsStore, tmp_path: Path) -> MainWindow:
    win = MainWindow(store, Dictionaries(tmp_path / "dicionarios"))
    qtbot.addWidget(win)
    win.show()
    return win


def _info(*, supported: bool = True) -> update.UpdateInfo:
    return update.UpdateInfo(
        current="0.0.1",
        latest="0.0.2",
        released="2026-12-01",
        download_url="https://mimufs.com/#download",
        notes_pt=("Leitura mais rápida.",),
        supported=supported,
        changelog_url="https://mimufs.com/changelog.html#v0.0.2",
    )


def test_window_opens_on_the_home_page(window: MainWindow) -> None:
    assert window.windowTitle() == "mimufs"
    assert window.title_bar.app_name.text() == "mimufs"
    assert window.title_bar.project_name.text() == S.NO_PROJECT
    assert window.pages.currentWidget() is window.home
    texts = {label.text() for label in window.home.findChildren(QLabel)}
    assert {S.HOME_TITLE, S.NO_RECENT_PROJECTS, S.DICTIONARIES} <= texts
    assert not window.title_bar.update_notice.isVisible()  # no update known yet
    assert window.home.open_button.isEnabled()
    assert window.home.new_button.isEnabled()
    assert window.title_bar.settings_button.isEnabled()


def test_theme_toggle_persists_and_restyles(window: MainWindow, store: SettingsStore) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    start = current_theme(app)
    window.toggle_theme()
    other = current_theme(app)
    assert other != start
    assert store.load().theme == other
    assert TOKENS[other]["bg"] in app.styleSheet()
    assert window.title_bar.theme_button.toolTip() == (
        S.THEME_TO_LIGHT if other == "dark" else S.THEME_TO_DARK
    )
    window.toggle_theme()
    assert current_theme(app) == start


def test_saved_theme_is_applied_on_start(qtbot: QtBot, store: SettingsStore) -> None:
    store.update(theme="light")
    win = MainWindow(store, Dictionaries(store.path.parent / "dicionarios"))
    qtbot.addWidget(win)
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert current_theme(app) == "light"


def test_qss_has_no_unfilled_tokens() -> None:
    for theme in TOKENS:
        qss = build_qss(theme)
        assert re.search(r"\{[a-z_0-9]+\}", qss) is None
        assert all(TOKENS[theme][k] in qss for k in ("bg", "panel", "accent", "ok", "warn"))


# ------------------------------------------------------------------------------- updates


def test_update_dialog_download_opens_the_browser(qtbot: QtBot, store: SettingsStore) -> None:
    opened: list[QUrl] = []
    dialog = UpdateDialog(_info(), store, open_url=lambda url: opened.append(url) or True)
    qtbot.addWidget(dialog)
    assert dialog.download_button.text() == S.UPDATE_DOWNLOAD
    assert dialog.download_button.isDefault()
    dialog.changelog_button.click()
    dialog.download_button.click()
    assert [u.toString() for u in opened] == [
        "https://mimufs.com/changelog.html#v0.0.2",
        "https://mimufs.com/#download",
    ]
    assert store.load().ignored_version is None


def test_update_dialog_ignore_remembers_the_version(qtbot: QtBot, store: SettingsStore) -> None:
    dialog = UpdateDialog(_info(), store, open_url=lambda _url: True)
    qtbot.addWidget(dialog)
    dialog.ignore_button.click()
    assert store.load().ignored_version == "0.0.2"


def test_update_dialog_later_changes_nothing(qtbot: QtBot, store: SettingsStore) -> None:
    dialog = UpdateDialog(_info(), store, open_url=lambda _url: True)
    qtbot.addWidget(dialog)
    dialog.later_button.click()
    assert store.load().ignored_version is None


def test_unsupported_version_cannot_be_ignored(qtbot: QtBot, store: SettingsStore) -> None:
    dialog = UpdateDialog(_info(supported=False), store, open_url=lambda _url: True)
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog.ignore_button.isVisible()
    texts = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert S.UPDATE_UNSUPPORTED in texts
    assert "⚠" in texts  # icon + colour + label


def test_startup_check_shows_the_dialog(
    qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(update, "startup_check", lambda _store: _info())
    window.start_update_check()
    qtbot.waitUntil(lambda: window.update_dialog is not None, timeout=5000)
    dialog = window.update_dialog
    assert dialog is not None
    assert dialog.info.latest == "0.0.2"
    buttons = {b.text() for b in dialog.findChildren(QPushButton)}
    assert {S.UPDATE_DOWNLOAD, S.UPDATE_LATER, S.UPDATE_IGNORE} <= buttons


def test_update_button_in_the_title_bar(
    qtbot: QtBot, window: MainWindow, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(update, "startup_check", lambda _store: _info())
    opened: list[str] = []
    notice = window.title_bar.update_notice
    notice.open_url = lambda url: opened.append(url.toString()) or True
    window.start_update_check()
    qtbot.waitUntil(lambda: window.update_dialog is not None, timeout=5000)
    dialog = window.update_dialog
    assert dialog is not None
    dialog.later_button.click()
    # "Lembrar mais tarde": the button stays, with icon + label
    assert notice.isVisible()
    assert notice.download.text() == S.UPDATE_AVAILABLE
    assert not notice.download.icon().isNull()
    assert notice.whats_new.text() == S.UPDATE_WHATS_NEW.format(latest="0.0.2")
    notice.whats_new.click()
    notice.download.click()
    assert opened == ["https://mimufs.com/changelog.html#v0.0.2", "https://mimufs.com/#download"]
    assert store.load().ignored_version is None


def test_ignoring_the_version_hides_the_button(
    qtbot: QtBot, window: MainWindow, store: SettingsStore
) -> None:
    dialog = window.show_update(_info())
    qtbot.addWidget(dialog)
    assert window.title_bar.update_notice.isVisible()
    assert dialog.changelog_button.text() == S.UPDATE_CHANGELOG
    dialog.ignore_button.click()
    assert store.load().ignored_version == "0.0.2"
    assert not window.title_bar.update_notice.isVisible()


def test_an_update_found_earlier_shows_on_launch(
    qtbot: QtBot, store: SettingsStore, tmp_path: Path
) -> None:
    """No network on launch: the version.json read by the last check is kept in the settings."""
    store.update(version_doc={"latest": "99.0.0", "download_url": "https://mimufs.com/#download"})
    win = MainWindow(store, Dictionaries(tmp_path / "dicionarios"))
    qtbot.addWidget(win)
    win.show()
    notice = win.title_bar.update_notice
    assert notice.isVisible()
    assert notice.info is not None
    assert notice.info.changelog_url == "https://mimufs.com/changelog.html#v99.0.0"
    assert win.update_dialog is None  # the dialog only comes with a fresh check


def test_startup_check_respects_the_setting(
    window: MainWindow, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.update(update_check=False)
    called: list[object] = []
    monkeypatch.setattr(update, "startup_check", lambda s: called.append(s))
    window.start_update_check()
    window.workers.wait(2000)
    assert called == []


# ------------------------------------------------------------------------------- workers


def test_worker_reports_result_and_progress(qtbot: QtBot) -> None:
    pool = WorkerPool()
    progress: list[tuple[int, str]] = []

    def job(x: int, *, progress: object) -> int:
        assert callable(progress)
        progress(50, "metade")
        return x * 2

    worker = Worker(job, 21, with_progress=True)
    worker.signals.progress.connect(lambda p, m: progress.append((p, m)))
    with qtbot.waitSignal(worker.signals.finished, timeout=5000) as blocker:
        pool.start(worker)
    assert blocker.args == [42]
    qtbot.waitUntil(lambda: progress == [(50, "metade")], timeout=2000)
    qtbot.waitUntil(lambda: pool.active == 0, timeout=2000)


def test_worker_reports_failure_without_raising(qtbot: QtBot) -> None:
    def boom() -> None:
        raise ValueError("900000001 must never reach the log")

    worker = Worker(boom)
    with qtbot.waitSignal(worker.signals.failed, timeout=5000) as blocker:
        WorkerPool().start(worker)
    assert isinstance(blocker.args[0], ValueError)


def test_garbage_is_collected_in_the_gui_thread_only(window: MainWindow) -> None:
    """Workers must never run the cyclic GC: it could destroy Qt widgets off the GUI thread."""
    import gc

    from mimufs.gui.workers import MainThreadGC, install_gc_guard

    assert not gc.isenabled()
    guard = install_gc_guard()
    assert isinstance(guard, MainThreadGC)
    assert install_gc_guard() is guard  # one per application
    guard.check()  # runs without error in the GUI thread


def test_macos_dock_icon_keeps_apples_icon_grid(qapp: QApplication) -> None:
    """On macOS the window icon replaces the Dock icon: it must be padded like other apps."""
    assert app_icon_name("darwin") == "app-macos.png"
    assert app_icon_name("win32") == app_icon_name("linux") == "app.png"
    assert not app_icon().isNull()
    image = QImage(str(Path(__file__).parents[2] / "src/mimufs/gui/icons/app-macos.png"))
    assert image.width() == image.height() == 1024
    assert image.pixelColor(50, 512).alpha() == 0  # transparent margin around the 824 px tile
    assert image.pixelColor(512, 512).alpha() == 255


def test_app_name_is_not_python_when_run_from_source() -> None:
    """`briefcase dev` runs inside Python, so macOS would title the app menu "Python"."""
    assert set_process_app_name("mimufs", "com.mimufs.mimufs", platform="linux") is False
    if sys.platform != "darwin":
        return
    import ctypes
    import ctypes.util

    assert set_process_app_name("mimufs", "com.mimufs.mimufs") is True
    foundation = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation") or "")
    foundation.CFBundleGetMainBundle.restype = ctypes.c_void_p
    foundation.CFBundleGetValueForInfoDictionaryKey.restype = ctypes.c_void_p
    foundation.CFBundleGetValueForInfoDictionaryKey.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
    foundation.CFStringCreateWithCString.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_uint32,
    ]
    foundation.CFStringGetCString.restype = ctypes.c_bool
    foundation.CFStringGetCString.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_long,
        ctypes.c_uint32,
    ]
    utf8 = 0x08000100
    key = foundation.CFStringCreateWithCString(None, b"CFBundleName", utf8)
    value = foundation.CFBundleGetValueForInfoDictionaryKey(foundation.CFBundleGetMainBundle(), key)
    buffer = ctypes.create_string_buffer(64)
    assert value
    assert foundation.CFStringGetCString(value, buffer, len(buffer), utf8)
    assert buffer.value == b"mimufs"
