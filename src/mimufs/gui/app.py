"""QApplication set-up and the GUI entry point."""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from importlib.resources import as_file, files
from pathlib import Path

from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from mimufs import __version__
from mimufs.gui import strings_pt as S
from mimufs.gui.main_window import MainWindow
from mimufs.gui.theme.palette import effective_theme
from mimufs.settings import SettingsStore

log = logging.getLogger(__name__)
FONT_SUFFIXES = (".ttf", ".otf")


def load_bundled_fonts() -> int:
    """Register the fonts shipped in ``mimufs/gui/fonts`` (Inter, JetBrains Mono; OFL).

    Never fetched from the network. Missing fonts fall back to system fonts.
    """
    loaded = 0
    with as_file(files("mimufs.gui")) as package_dir:
        folder = Path(package_dir) / "fonts"
        if not folder.is_dir():
            return 0
        for path in sorted(folder.iterdir()):
            if (
                path.suffix.lower() in FONT_SUFFIXES
                and QFontDatabase.addApplicationFont(str(path)) >= 0
            ):
                loaded += 1
    return loaded


def app_icon_name(platform: str = sys.platform) -> str:
    """The window icon file. On macOS it is also the Dock icon (Qt replaces the bundle's), so it
    must keep Apple's icon grid: an 824 px tile with a shadow on a 1024 px canvas. Elsewhere the
    tile fills the image, as Windows and Linux expect."""
    return "app-macos.png" if platform == "darwin" else "app.png"


def app_icon() -> QIcon:
    with as_file(files("mimufs.gui") / "icons" / app_icon_name()) as path:
        return QIcon(str(path)) if Path(path).is_file() else QIcon()


def set_process_app_name(name: str, app_id: str, platform: str = sys.platform) -> bool:
    """Make the OS show ``name`` instead of "Python" when mimufs runs from source.

    A Briefcase bundle already has its own name (Info.plist on macOS, the .exe on Windows), but
    ``briefcase dev`` and ``python -m mimufs`` run inside the Python interpreter, so macOS titles
    the app menu "Python" and Windows groups the window under python.exe in the taskbar. Must run
    before the QApplication exists (macOS reads the name once, when the menu bar is built).
    Returns True when the name was set. Never raises: a wrong menu title is not worth a crash.
    """
    try:
        if platform == "darwin":
            return _set_macos_bundle_name(name)
        if platform == "win32":
            import ctypes

            shell32 = ctypes.windll.shell32  # type: ignore[attr-defined,unused-ignore]
            return bool(shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0)
    except Exception:  # cosmetic only: never fail start-up over it
        log.debug("could not set the process app name", exc_info=True)
    return False


def _set_macos_bundle_name(name: str) -> bool:
    """``NSBundle.mainBundle.infoDictionary[CFBundleName] = name`` through the Objective-C
    runtime (no PyObjC). Each call gets an exact prototype: on arm64, objc_msgSend must not be
    called as a variadic function."""
    import ctypes
    import ctypes.util

    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
    ctypes.cdll.LoadLibrary(ctypes.util.find_library("Foundation") or "Foundation")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send_addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    if not send_addr:
        return False
    send0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(send_addr)
    send_str = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)(
        send_addr
    )
    send2 = ctypes.CFUNCTYPE(
        None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
    )(send_addr)

    def sel(selector: str) -> int:
        return int(objc.sel_registerName(selector.encode()))

    def nsstring(text: str) -> int:
        cls = objc.objc_getClass(b"NSString")
        return int(send_str(cls, sel("stringWithUTF8String:"), text.encode()))

    bundle = send0(objc.objc_getClass(b"NSBundle"), sel("mainBundle"))
    info = send0(bundle, sel("infoDictionary")) if bundle else None
    if not info:
        return False
    value = nsstring(name)
    for key in ("CFBundleName", "CFBundleDisplayName"):
        send2(info, sel("setObject:forKey:"), value, nsstring(key))
    return True


def create_application(argv: Sequence[str]) -> QApplication:
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    set_process_app_name(S.APP_NAME, "com.mimufs.mimufs")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QLocale.setDefault(QLocale(QLocale.Language.Portuguese, QLocale.Country.Portugal))
    app = QApplication(list(argv))
    app.setApplicationName(S.APP_NAME)
    app.setApplicationDisplayName(S.APP_NAME)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("com.mimufs.mimufs")
    app.setWindowIcon(app_icon())
    load_bundled_fonts()
    return app


def run(argv: Sequence[str], store: SettingsStore | None = None) -> int:
    app = create_application(argv)
    store = store or SettingsStore()
    window = MainWindow(store)
    hints = QGuiApplication.styleHints()

    def follow_system() -> None:
        if store.load().theme == "system":
            window.apply_theme(effective_theme("system"))

    hints.colorSchemeChanged.connect(follow_system)
    window.show()
    window.start_update_check()
    log.info("mimufs %s started (Qt %s)", __version__, app.platformName())
    code = app.exec()
    window.workers.wait(6000)
    return code
