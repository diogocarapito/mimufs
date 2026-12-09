"""Importing .zip/.7z archives, plain and encrypted (TECH_SPECS §5.0, PRD §6.3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mimufs.core import archives as C
from mimufs.core.period import Period
from mimufs.core.project import ImportOutcome, Project, ProjectInfo
from mimufs.core.validation import messages as M
from mimufs.core.validation.result import Status
from tests.fixtures import archives as A
from tests.fixtures import make_fixtures as mf

INFO = ProjectInfo(
    unit=mf.UNIT,
    doctor=mf.PROJECT_DOCTOR,
    orientadores=mf.ORIENTADORES,
    periods=(Period.year(mf.YEAR),),
)
PW = "Sénha 2024"  # non-ASCII on purpose


@pytest.fixture
def reports(synthetic_fixtures: dict[str, mf.Fixture]) -> dict[str, bytes]:
    """Three valid MIM@UF exports, as members of an archive (one inside a subfolder)."""
    valid = sorted((f for f in synthetic_fixtures.values() if f.kind == "valid"),
                   key=lambda f: f.path.name)[:3]  # fmt: skip
    names = [valid[0].path.name, valid[1].path.name, f"pasta/{valid[2].path.name}"]
    return {name: f.path.read_bytes() for name, f in zip(names, valid, strict=True)} | {
        "__MACOSX/._junk": b"x",
        ".DS_Store": b"x",
    }


def project(tmp_path: Path) -> Project:
    return Project.create(tmp_path / "projeto", INFO)


def imported(outcomes: list[ImportOutcome]) -> list[str]:
    return [o.name for o in outcomes if o.file_id is not None]


def message(template: str) -> str:
    return M.text(template)[0]


# ------------------------------------------------------------------------ recognising


def test_archives_are_sniffed(tmp_path: Path, reports: dict[str, bytes]) -> None:
    """By their bytes, never their extension (CLAUDE.md rule 8)."""
    renamed = A.plain_zip(tmp_path / "exportacao.xls", reports)
    assert C.archive_kind(renamed) == "zip"
    assert C.archive_kind(A.seven_zip(tmp_path / "a.zip", reports)) == "7z"
    text = tmp_path / "notas.zip"
    text.write_text("not an archive")
    assert C.archive_kind(text) is None


def test_workbooks_are_not_archives(synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    workbooks = [f.path for f in synthetic_fixtures.values() if f.path.read_bytes()[:2] == b"PK"]
    assert workbooks  # OOXML files are zips too
    assert all(C.archive_kind(p) is None for p in workbooks)


def test_encrypted_archives_are_found_in_folders(tmp_path: Path,
                                                 reports: dict[str, bytes]) -> None:  # fmt: skip
    folder = tmp_path / "entrega"
    (folder / "sub").mkdir(parents=True)
    A.plain_zip(folder / "aberto.zip", reports)
    locked = A.aes_zip(folder / "sub" / "cifrado.zip", reports, PW)
    header = A.seven_zip(folder / "h.7z", reports, PW, header_encryption=True)
    assert C.encrypted_archives([folder]) == sorted([locked, header])


# --------------------------------------------------------------------------- importing


@pytest.mark.parametrize("make", ["plain_zip", "seven_zip"])
def test_plain_archive_imports_like_its_files(tmp_path: Path, reports: dict[str, bytes],
                                              make: str) -> None:  # fmt: skip
    archive = getattr(A, make)(tmp_path / "entrega.bin", reports)
    proj = project(tmp_path)
    outcomes = proj.import_paths([archive])
    assert len(outcomes) == 3  # the junk members are skipped
    assert all(o.status is not Status.ERROR for o in outcomes)
    assert sorted(imported(outcomes)) == sorted(
        f"entrega.bin › {name}" for name in reports if not name.startswith((".", "__"))
    )
    # raw/ keeps byte-identical copies of the extracted files, not the archive
    raw = {p.name.split("__", 1)[1]: p.read_bytes() for p in proj.raw_dir.iterdir()}
    assert raw == {Path(n).name: d for n, d in reports.items() if not n.startswith((".", "__"))}
    assert not list(proj.folder.glob(".a-importar-*"))  # the work folder is gone


@pytest.mark.parametrize(
    ("make", "kwargs"),
    [
        ("aes_zip", {}),
        ("zipcrypto_zip", {}),
        ("seven_zip", {}),
        ("seven_zip", {"header_encryption": True}),
    ],
)
def test_encrypted_archive_needs_the_right_password(
    tmp_path: Path, reports: dict[str, bytes], make: str, kwargs: dict[str, bool]
) -> None:
    archive = getattr(A, make)(tmp_path / "cifrado.7z", reports, PW, **kwargs)
    assert C.needs_password(archive)
    assert C.check_password(archive, PW)
    assert not C.check_password(archive, "errada")
    proj = project(tmp_path)

    (missing,) = proj.import_paths([archive])
    assert (missing.status, missing.file_id, missing.name) == (Status.ERROR, None, "cifrado.7z")
    assert missing.issues[0].message == message("V01.archive_password")

    (wrong,) = proj.import_paths([archive], passwords={archive: "errada"})
    assert wrong.issues[0].message == message("V01.archive_wrong_password")
    assert not proj.files()

    outcomes = proj.import_paths([archive], passwords={archive: PW})
    assert len(imported(outcomes)) == 3
    assert not list(proj.folder.glob(".a-importar-*"))


def test_nested_archives_reuse_the_password(tmp_path: Path, reports: dict[str, bytes]) -> None:
    inner = A.aes_zip(tmp_path / "interior.zip", reports, PW).read_bytes()
    outer = A.seven_zip(tmp_path / "exterior.7z", {"meses/interior.zip": inner}, PW)
    outcomes = project(tmp_path).import_paths([outer], passwords={outer: PW})
    assert len(imported(outcomes)) == 3
    assert all(n.startswith("exterior.7z › meses/interior.zip › ") for n in imported(outcomes))


def test_too_many_nested_archives_are_refused(tmp_path: Path, reports: dict[str, bytes]) -> None:
    data = A.plain_zip(tmp_path / "0.zip", reports).read_bytes()
    for n in range(1, C.MAX_DEPTH + 1):
        data = A.plain_zip(tmp_path / f"{n}.zip", {f"{n - 1}.zip": data}).read_bytes()
    (outcome,) = project(tmp_path).import_paths([tmp_path / f"{C.MAX_DEPTH}.zip"])
    assert outcome.issues[0].message == message("V01.archive_nested")


def test_damaged_and_empty_archives(tmp_path: Path, reports: dict[str, bytes]) -> None:
    good = A.plain_zip(tmp_path / "bom.zip", reports).read_bytes()
    damaged = tmp_path / "danificado.zip"
    damaged.write_bytes(good[: len(good) // 2])
    empty = A.plain_zip(tmp_path / "vazio.zip", {".DS_Store": b"x"})
    outcomes = {o.name: o for o in project(tmp_path).import_paths([damaged, empty])}
    assert outcomes["danificado.zip"].issues[0].message == message("V01.archive_corrupt")
    assert outcomes["vazio.zip"].issues[0].message == message("V01.archive_empty")
    assert {o.status for o in outcomes.values()} == {Status.ERROR}


def test_members_cannot_escape_the_work_folder(tmp_path: Path) -> None:
    archive = A.plain_zip(tmp_path / "mau.zip", {"../../fora.txt": b"x", "/abs.txt": b"y"})
    dest = tmp_path / "dest"
    dest.mkdir()
    files = C.extract(archive, dest)
    assert [p.relative_to(dest).as_posix() for p in files] == ["abs.txt"]
    assert not (tmp_path / "fora.txt").exists()


def test_huge_archives_are_refused(tmp_path: Path, reports: dict[str, bytes],
                                   monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(C, "MAX_TOTAL_BYTES", 10)
    (outcome,) = project(tmp_path).import_paths([A.plain_zip(tmp_path / "g.zip", reports)])
    assert outcome.issues[0].message == message("V01.archive_too_big")
