"""mimufs brand tokens for PySide6."""
from pathlib import Path
from PySide6.QtGui import QFontDatabase, QFont, QIcon

ORANGE = "#EE6A1F"
ORANGE_SOFT = "#FFF4EC"
INK = "#1F1A17"
MUTED = "#6B625C"
LINE = "#EDE6E1"
WHITE = "#FFFFFF"

ASSETS = Path(__file__).parent  # adjust to where you keep the files


def load_brand(app):
    """Register Outfit, set the app font and window icon. Call after QApplication()."""
    fid = QFontDatabase.addApplicationFont(str(ASSETS / "fonts" / "Outfit[wght].ttf"))
    family = QFontDatabase.applicationFontFamilies(fid)[0] if fid != -1 else "sans-serif"
    app.setFont(QFont(family, 11))
    app.setWindowIcon(QIcon(str(ASSETS / "png" / "icon" / "mimufs-256.png")))
    return family
