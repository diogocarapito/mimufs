"""Guessing a new project's fields from a folder of exports (core.discover, PRD §6.2)."""

from __future__ import annotations

import io
import shutil
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from mimufs.core.discover import DiscoveryCancelled, discover
from mimufs.core.period import Period
from mimufs.core.specs import active_specs
from tests.fixtures import make_fixtures as mf


def valid_dir(fixtures: dict[str, mf.Fixture]) -> Path:
    """The folder with one valid file per slot of every report (``valid/<code>/…``)."""
    return fixtures["valid/P01.01.L01/2024-12"].path.parents[1]


def copy_valid(fixtures: dict[str, mf.Fixture], dest: Path) -> Path:
    return Path(shutil.copytree(valid_dir(fixtures), dest))


def set_page(path: Path, key: str, value: str) -> None:
    """Rewrite a Páginas line (``Key: Value``) of a synthetic export."""
    wb = openpyxl.load_workbook(io.BytesIO(path.read_bytes()))  # OOXML saved as ".xls"
    for row in wb.active.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith(f"{key}:"):
                cell.value = f"{key}: {value}"
                wb.save(path)
                return
    raise AssertionError(f"no page {key!r} in {path.name}")


def test_a_folder_of_exports_gives_unit_orientador_and_period(
    synthetic_fixtures: dict[str, mf.Fixture],
) -> None:
    found = discover([valid_dir(synthetic_fixtures)])
    assert found.units == (mf.UNIT,)
    # Médico Familia is Total everywhere: the doctor page value that is a family doctor
    assert found.orientador == mf.PROJECT_DOCTOR
    # only the orientador is named (Médico de Registo / Consulta): the project is theirs
    assert found.doctor == mf.PROJECT_DOCTOR
    assert found.periods == (Period.year(mf.YEAR),)
    files = list(valid_dir(synthetic_fixtures).rglob("*.xls*"))
    hidden = [p for p in files if p.parent.name not in active_specs()]  # e.g. P01.01.L04
    assert hidden
    assert (found.recognised, found.unused) == (len(files) - len(hidden), len(hidden))
    assert "P01.01.L01" in found.reports
    assert found.unreadable == found.appointments == found.archives == 0


def test_list_owner_is_the_orientador_and_the_other_doctor_the_author(
    synthetic_fixtures: dict[str, mf.Fixture], tmp_path: Path
) -> None:
    folder = copy_valid(synthetic_fixtures, tmp_path / "exports")
    owner = mf.DOCTORS[1]
    set_page(next((folder / "P04.R06").iterdir()), "Médico Familia", owner)  # Top Problemas
    found = discover([folder])
    assert found.orientador == owner
    assert found.doctor == mf.PROJECT_DOCTOR  # Médico de Registo / Consulta
    assert set(found.doctors) == {owner, mf.PROJECT_DOCTOR}


def test_two_units_with_their_own_files(
    synthetic_fixtures: dict[str, mf.Fixture],
    other_unit_fixtures: dict[str, mf.Fixture],
) -> None:
    found = discover([valid_dir(synthetic_fixtures), valid_dir(other_unit_fixtures)])
    assert set(found.units) == {mf.UNIT, "UCSP Sintética Norte"}


def test_stray_files_change_neither_units_nor_period(
    synthetic_fixtures: dict[str, mf.Fixture], tmp_path: Path
) -> None:
    """A few files of another unit and year (the anonymised header examples: USF Exemplo,
    2000) don't make another unit, nor a period across 25 years."""
    folder = copy_valid(synthetic_fixtures, tmp_path / "exports")
    for f in list(synthetic_fixtures.values())[:3]:
        assert f.kind == "header_example"
        shutil.copy(f.path, folder / f.path.name)
    found = discover([folder])
    assert found.units == (mf.UNIT,)
    assert found.periods == (Period.year(mf.YEAR),)


def test_period_from_the_months_found(synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    months = [synthetic_fixtures[f"valid/P04.01.L05/{mf.YEAR}-{m:02d}"].path for m in (3, 4, 5)]
    drugs = [synthetic_fixtures[f"valid/P06.01.01.L03/{mf.YEAR}-{m:02d}"].path for m in (7, 9)]
    found = discover([*months, *drugs])
    assert found.periods == (Period(date(mf.YEAR, 3, 1), date(mf.YEAR, 9, 30)),)


def test_other_files_are_counted_not_read(
    synthetic_fixtures: dict[str, mf.Fixture], tmp_path: Path
) -> None:
    folder = tmp_path / "misc"
    folder.mkdir()
    shutil.copy(synthetic_fixtures["sclinico/pdf"].path, folder / "consultas.pdf")
    (folder / "notas.txt").write_text("nada", encoding="utf-8")
    found = discover([folder])
    assert (found.appointments, found.unreadable, found.recognised) == (1, 1, 0)
    assert found.files == 1
    assert found.units == ()
    assert found.periods == ()
    assert found.orientador == ""


def test_reading_a_folder_reports_progress_and_can_stop(
    synthetic_fixtures: dict[str, mf.Fixture],
) -> None:
    """The new-project screen shows a bar while the folder is read, with «Cancelar»."""
    seen: list[tuple[float, str]] = []
    discover([valid_dir(synthetic_fixtures)], progress=lambda f, name: seen.append((f, name)))
    fractions = [f for f, _ in seen]
    assert fractions[0] == 0.0
    assert fractions == sorted(fractions)
    assert all(0.0 <= f < 1.0 for f in fractions)
    assert all(name for _, name in seen)  # the file being read, by name

    calls = 0

    def stop_after_two() -> bool:
        nonlocal calls
        calls += 1
        return calls > 2

    with pytest.raises(DiscoveryCancelled):
        discover([valid_dir(synthetic_fixtures)], cancel=stop_after_two)
