"""Copy the brand kit's icons and logos to where Briefcase, the GUI and the site need them.

Usage:  uv run python packaging/icons/make_icons.py [--check]

The source is the designer's kit in packaging/brand/ ("Horizontal bars"). Its files are used as they
are: the macOS icon has Big Sur padding and a shadow, and the 16-32 px sizes use a simplified
3-bar mark, which a single SVG rendering would lose. Writes:
  packaging/icons/mimufs.icns, mimufs.ico, mimufs-{16..512}.png   Briefcase (macOS, Windows, Linux)
  src/mimufs/gui/icons/app.png, app-macos.png                     window icon (macOS: Dock, padded)
  site/favicon.svg, favicon.ico, apple-touch-icon.png, logo*.svg  mimufs.com
Run again after updating packaging/brand/. --check only reports files that are out of date.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "packaging" / "brand"
LINUX_SIZES = (16, 32, 64, 128, 256, 512)  # what Briefcase expects for Linux bundles

# target (relative to ROOT) -> source (relative to BRAND)
COPIES: dict[str, str] = {
    "packaging/icons/mimufs.icns": "macos/mimufs.icns",
    "packaging/icons/mimufs.ico": "windows/mimufs.ico",
    **{f"packaging/icons/mimufs-{s}.png": f"png/icon/mimufs-{s}.png" for s in LINUX_SIZES},
    "src/mimufs/gui/icons/app.png": "png/icon/mimufs-256.png",
    "src/mimufs/gui/icons/app-macos.png": "macos/mimufs-macos-1024.png",  # padded, for the Dock
    "site/favicon.svg": "web/favicon.svg",
    "site/favicon.ico": "web/favicon.ico",
    "site/apple-touch-icon.png": "web/apple-touch-icon.png",
    "site/logo.svg": "svg/mimufs-logo-horizontal.svg",
    "site/logo-dark.svg": "svg/mimufs-logo-horizontal-white-text.svg",
}


def stale() -> list[str]:
    """Targets that are missing or differ from their brand source."""
    return [
        target
        for target, source in COPIES.items()
        if not (ROOT / target).is_file()
        or (ROOT / target).read_bytes() != (BRAND / source).read_bytes()
    ]


def main(argv: list[str]) -> int:
    if "--check" in argv:
        out_of_date = stale()
        for target in out_of_date:
            print(f"out of date: {target} (run packaging/icons/make_icons.py)")
        return 1 if out_of_date else 0
    for target, source in COPIES.items():
        shutil.copyfile(BRAND / source, ROOT / target)
    print(f"{len(COPIES)} brand files copied from {BRAND.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
