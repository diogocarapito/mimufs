"""A new version (TECH_SPECS §13): the dialog (Descarregar / Lembrar mais tarde / Ignorar) and
the title-bar notice ("Novidades da X" + "Descarregar atualização") that stays until it's
installed or ignored.

mimufs never downloads anything itself: both open mimufs.com in the system browser.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from mimufs.gui import strings_pt as S
from mimufs.gui.iconset import icon
from mimufs.gui.theme.palette import TOKENS, ThemeName
from mimufs.settings import SettingsStore
from mimufs.update import UpdateInfo


def _open_in_browser(url: QUrl) -> bool:
    # The OS browser downloads the file; mimufs itself never does (no QtNetwork).
    return QDesktopServices.openUrl(url)


class UpdateDialog(QDialog):
    def __init__(
        self,
        info: UpdateInfo,
        store: SettingsStore,
        parent: QWidget | None = None,
        open_url: Callable[[QUrl], bool] = _open_in_browser,
    ) -> None:
        super().__init__(parent)
        self.info = info
        self.store = store
        self._open_url = open_url
        self.ignored = False
        self.setObjectName("UpdateDialog")
        self.setWindowTitle(S.UPDATE_TITLE)
        self.setModal(True)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        title = QLabel(S.UPDATE_TITLE)
        title.setProperty("role", "h2")
        layout.addWidget(title)

        body = QLabel(S.UPDATE_BODY.format(latest=info.latest, current=info.current))
        body.setWordWrap(True)
        body.setProperty("role", "body")
        layout.addWidget(body)

        if info.released:
            released = QLabel(S.UPDATE_RELEASED.format(date=info.released))
            released.setProperty("role", "muted")
            layout.addWidget(released)

        if not info.supported:
            warning = QLabel(f"⚠ {S.UPDATE_UNSUPPORTED}")
            warning.setObjectName("UnsupportedWarning")
            warning.setWordWrap(True)
            layout.addWidget(warning)

        if info.notes_pt:
            notes_title = QLabel(S.UPDATE_NOTES.upper())
            notes_title.setProperty("role", "section")
            layout.addSpacing(4)
            layout.addWidget(notes_title)
            notes = QLabel("\n".join(f"•  {line}" for line in info.notes_pt))
            notes.setWordWrap(True)
            layout.addWidget(notes)

        self.changelog_button = QPushButton(S.UPDATE_CHANGELOG)
        self.changelog_button.setProperty("variant", "link")
        self.changelog_button.setToolTip(info.changelog_url)
        self.changelog_button.clicked.connect(lambda: self._open_url(QUrl(info.changelog_url)))
        layout.addWidget(self.changelog_button, 0, Qt.AlignmentFlag.AlignLeft)

        howto = QLabel(S.UPDATE_HOWTO)
        howto.setWordWrap(True)
        howto.setProperty("role", "muted")
        layout.addSpacing(4)
        layout.addWidget(howto)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.ignore_button = QPushButton(S.UPDATE_IGNORE)
        self.ignore_button.clicked.connect(self._ignore)
        self.ignore_button.setVisible(info.supported)  # an unsupported version can't be ignored
        self.later_button = QPushButton(S.UPDATE_LATER)
        self.later_button.clicked.connect(self.reject)
        self.download_button = QPushButton(S.UPDATE_DOWNLOAD)
        self.download_button.setProperty("variant", "primary")
        self.download_button.setDefault(True)
        self.download_button.clicked.connect(self._download)
        buttons.addWidget(self.ignore_button)
        buttons.addStretch(1)
        buttons.addWidget(self.later_button)
        buttons.addWidget(self.download_button)
        layout.addSpacing(8)
        layout.addLayout(buttons)
        self.download_button.setFocus()  # Enter downloads; never ignores by accident

    def _download(self) -> None:
        self._open_url(QUrl(self.info.download_url))
        self.accept()

    def _ignore(self) -> None:
        self.store.update(ignored_version=self.info.latest)
        self.ignored = True
        self.reject()


class UpdateNotice(QWidget):
    """Title bar, right side: ``Novidades da 0.2.0`` · ``⤓ Descarregar atualização``.

    Hidden until a check finds a newer version (now or on an earlier launch).
    """

    def __init__(self, parent: QWidget | None = None,
                 open_url: Callable[[QUrl], bool] = _open_in_browser) -> None:  # fmt: skip
        super().__init__(parent)
        self.open_url = open_url  # tests swap it: no real browser
        self.info: UpdateInfo | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.whats_new = QPushButton()
        self.whats_new.setProperty("variant", "link")
        self.whats_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.whats_new.setToolTip(S.UPDATE_WHATS_NEW_TOOLTIP)
        self.whats_new.clicked.connect(lambda: self._open("changelog"))
        self.download = QPushButton(S.UPDATE_AVAILABLE)
        self.download.setObjectName("UpdateDownload")
        self.download.setProperty("variant", "primary")
        self.download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download.clicked.connect(lambda: self._open("download"))
        layout.addWidget(self.whats_new)
        layout.addWidget(self.download)
        self.setVisible(False)

    def show_info(self, info: UpdateInfo) -> None:
        self.info = info
        self.whats_new.setText(S.UPDATE_WHATS_NEW.format(latest=info.latest))
        self.download.setToolTip(
            S.UPDATE_AVAILABLE_TOOLTIP.format(latest=info.latest, current=info.current)
        )
        self.setVisible(True)

    def clear(self) -> None:
        self.info = None
        self.setVisible(False)

    def apply_theme(self, theme: ThemeName) -> None:
        self.download.setIcon(icon("download", TOKENS[theme]["on_accent"]))

    def _open(self, which: str) -> None:
        if self.info is not None:
            url = self.info.changelog_url if which == "changelog" else self.info.download_url
            self.open_url(QUrl(url))
