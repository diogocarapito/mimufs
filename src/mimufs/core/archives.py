"""Archives dropped on the import zone: .zip (plain, ZipCrypto or AES) and .7z (TECH_SPECS §5.0).

Archives are recognised by their bytes, never by extension (CLAUDE.md rule 8). A zip that is
an Excel workbook (``[Content_Types].xml`` inside) is a workbook, not an archive.

Only the extracted report files are imported; each one gets its byte-identical copy in
``raw/`` like any other import, and the archive itself is not kept. Extraction happens in a
hidden folder inside the project folder (never the system temp folder) that the caller deletes
right after the import. Passwords are only held in memory for the import and never saved or
logged. Nothing here logs file contents or names (CLAUDE.md rule 2).
"""

from __future__ import annotations

import shutil
import zipfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Literal

import py7zr
import pyzipper

ArchiveKind = Literal["zip", "7z"]
Reason = Literal["password", "wrong_password", "corrupt", "too_big"]

SEVEN_Z_MAGIC = b"7z\xbc\xaf\x27\x1c"
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")  # local file header, empty archive
MAX_TOTAL_BYTES = 2 * 1024**3  # refuse archives that would unpack to more than 2 GB
MAX_DEPTH = 3  # archives inside archives


class ArchiveError(Exception):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


def archive_kind(path: Path) -> ArchiveKind | None:
    try:
        with path.open("rb") as fh:
            head = fh.read(8)
    except OSError:
        return None
    if head.startswith(SEVEN_Z_MAGIC):
        return "7z"
    if head.startswith(ZIP_MAGICS):
        try:
            with zipfile.ZipFile(path) as zf:
                if "[Content_Types].xml" in zf.namelist():
                    return None  # an OOXML workbook (.xlsx, or a MIM@UF ".xls")
        except (zipfile.BadZipFile, OSError):
            return "zip"  # damaged: extract() explains it
        return "zip"
    return None


def expand_paths(paths: Iterable[Path]) -> set[Path]:
    """Files and the files inside folders (recursively), without hidden and Office lock files."""
    out: set[Path] = set()
    for path in paths:
        if path.is_dir():
            out |= {p for p in path.rglob("*") if p.is_file() and not _junk(p.name)}
        elif path.is_file():
            out.add(path)
    return out


def encrypted_archives(paths: Iterable[Path]) -> list[Path]:
    """The dropped archives (folders included) that need a password, in a stable order."""
    return sorted(p for p in expand_paths(paths) if archive_kind(p) and needs_password(p))


def needs_password(path: Path) -> bool:
    kind = archive_kind(path)
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as zf:
                return any(info.flag_bits & 0x1 for info in zf.infolist())
        if kind == "7z":
            with py7zr.SevenZipFile(path) as sz:
                return bool(sz.needs_password())
    except py7zr.exceptions.PasswordRequired:
        return True  # the file list itself is encrypted
    except Exception:  # damaged: extract() explains it
        return False
    return False


def check_password(path: Path, password: str) -> bool:
    """Whether ``password`` opens the archive (decrypts its smallest file)."""
    try:
        if archive_kind(path) == "zip":
            with pyzipper.AESZipFile(path) as zf:
                zf.setpassword(password.encode("utf-8"))
                encrypted = [i for i in zf.infolist() if i.flag_bits & 0x1 and not i.is_dir()]
                if encrypted:
                    zf.read(min(encrypted, key=lambda i: i.file_size))
            return True
        with py7zr.SevenZipFile(path, password=password) as sz:
            return sz.testzip() is None
    except Exception:  # wrong passwords surface as many different errors
        return False


def extract(path: Path, dest: Path, password: str | None = None) -> list[Path]:
    """Unpack the archive into ``dest`` (which must be empty) and return the files to import.

    Raises :class:`ArchiveError` when a password is missing or wrong, the archive is damaged,
    or it would unpack to more than ``MAX_TOTAL_BYTES``.
    """
    kind = archive_kind(path)
    if kind is None:
        raise ArchiveError("corrupt")
    if needs_password(path) and not password:
        raise ArchiveError("password")
    try:
        if kind == "zip":
            _extract_zip(path, dest, password)
        else:
            _extract_7z(path, dest, password)
    except ArchiveError:
        raise
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise ArchiveError("wrong_password" if password else "corrupt") from None
    return sorted(expand_paths([dest])) if dest.exists() else []


# ----------------------------------------------------------------------------- helpers


def _junk(name: str) -> bool:
    return name.startswith((".", "~$")) or name == "__MACOSX"


def _safe_parts(name: str) -> tuple[str, ...] | None:
    """The member's path parts inside ``dest``, or None to skip it (junk or escaping)."""
    parts = tuple(p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", "/"))
    if not parts or any(p == ".." or ":" in p for p in parts) or any(_junk(p) for p in parts):
        return None
    return parts


def _extract_zip(path: Path, dest: Path, password: str | None) -> None:
    with pyzipper.AESZipFile(path) as zf:
        if password:
            zf.setpassword(password.encode("utf-8"))
        members = [i for i in zf.infolist() if not i.is_dir()]
        if sum(i.file_size for i in members) > MAX_TOTAL_BYTES:
            raise ArchiveError("too_big")
        for info in members:
            parts = _safe_parts(info.filename)
            if parts is None:
                continue
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)


def _extract_7z(path: Path, dest: Path, password: str | None) -> None:
    with py7zr.SevenZipFile(path, password=password) as sz:
        entries = [e for e in sz.list() if not e.is_directory]
        if sum(e.uncompressed or 0 for e in entries) > MAX_TOTAL_BYTES:
            raise ArchiveError("too_big")
        wanted = [e.filename for e in entries if _safe_parts(e.filename) is not None]
        if wanted:
            sz.reset()
            sz.extract(path=dest, targets=wanted)
