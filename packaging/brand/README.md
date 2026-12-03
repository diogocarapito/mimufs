# mimufs brand assets — "Horizontal bars" · Outfit

Orange `#EE6A1F` · Soft orange `#FFF4EC` · Ink `#1F1A17` · Muted `#6B625C` · White `#FFFFFF`
Wordmark: **Outfit Bold (700)**, tracking −1.5 px at 72 px. In the SVG/PNG logos it's converted to outlines, so no font install is needed.

| Folder | Use |
|---|---|
| `windows/mimufs.ico` | Windows app/exe icon (16–256 px) |
| `macos/mimufs.icns` | macOS .app icon (Big Sur style padding + shadow) |
| `linux/hicolor/` | Copy into `~/.local/share/icons/hicolor/` or `/usr/share/icons/hicolor/`; `Icon=mimufs` in your .desktop file |
| `png/icon/` | Plain PNG icon, 16–1024 px (16–32 px use a simplified 3-bar mark) |
| `png/logos/` | Stacked + horizontal logos, dark or white text, @2x/@4x |
| `svg/` | Vector masters (icon, logos, white/orange mark, mono) |
| `web/` | Favicons, touch icon, PWA icons, manifest, `head-snippet.html` for mimufs.com |
| `fonts/` | Outfit variable font + OFL licence (free to bundle with the app) |
| `tokens/` | `brand.css` (website) and `brand.py` (PySide6 colours, font, icon) |

## PySide6

```python
from tokens.brand import load_brand, ORANGE
app = QApplication(sys.argv)
load_brand(app)
```

## PyInstaller

```bash
pyinstaller --icon windows/mimufs.ico main.py   # Windows
pyinstaller --icon macos/mimufs.icns main.py    # macOS
# bundle the font: --add-data "fonts:fonts"
```
