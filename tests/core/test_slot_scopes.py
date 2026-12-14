"""Reports with more than one way to fill a slot (Diogo, 2026-12-14).

* P04.R06 (Top problemas): two files per month, the whole unit (Médico Familia = Total) and the
  médico orientador's list; another doctor's page is refused (V06) and fills nothing.
* P05.R01 (Episódios): the year is one file with Ano = 2026, or Mês files that together cover
  January to December; missing months are listed (S01).
"""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl

from mimufs.core.period import Period
from mimufs.core.project import Orientador, Project, ProjectInfo
from mimufs.core.validation.result import Status
from tests.fixtures import header_examples_2026 as hx
from tests.fixtures import make_fixtures as mf


def set_page(src: Path, dest: Path, key: str, value: str) -> Path:
    wb = openpyxl.load_workbook(io.BytesIO(src.read_bytes()))  # OOXML saved as ".xls"
    for row in wb.active.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith(f"{key}:"):
                cell.value = f"{key}: {value}"
    wb.save(dest)
    return dest


def synthetic_project(tmp_path: Path) -> Project:
    info = ProjectInfo(unit=mf.UNIT, doctor=mf.PROJECT_DOCTOR, orientadores=mf.ORIENTADORES,
                       periods=(Period.year(mf.YEAR),))  # fmt: skip
    return Project.create(tmp_path / "p", info)


def test_top_problems_unit_and_orientador(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = synthetic_project(tmp_path)
    unit = synthetic_fixtures[f"valid/P04.R06/{mf.YEAR}-12/unidade"].path
    mine = synthetic_fixtures[f"valid/P04.R06/{mf.YEAR}-12/orientador"].path
    outcomes = project.import_paths([unit, mine])
    assert {o.status for o in outcomes} == {Status.VALID}
    state = project.report_state("P04.R06")
    assert state.status is Status.VALID
    assert [s.slot.label for s in state.slots] == ["Unidade", "Médico orientador"]
    assert all(s.status is Status.VALID for s in state.slots)


def test_top_problems_of_another_doctor_is_refused(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = synthetic_project(tmp_path)
    src = synthetic_fixtures[f"valid/P04.R06/{mf.YEAR}-12/unidade"].path
    other = set_page(src, tmp_path / "outro.xls", "Médico Familia", mf.DOCTORS[1])
    (outcome,) = project.import_paths([other])
    assert outcome.status is Status.ERROR
    assert outcome.slots == ()
    rules = {i.rule for i in project.issues("P04.R06")}
    assert "V06.other_doctor" in rules


def episodes(tmp_path: Path, name: str, filter_line: str, ano_page: bool) -> Path:
    """The 2026 P05.R01 header with another period: Ano, or a Mês list."""
    rows = hx.examples()["P05.R01"]
    out = []
    for row in rows:
        if row == ["Ano = 2026"]:
            row = [filter_line]
        elif row == ["Ano: 2026"] and not ano_page:
            continue
        out.append(row)
    header = next(r for r in rows if len(r) > 1)
    return mf.write_rows(tmp_path / name, [*out, hx.data_row(header)])


def months(first: int, last: int) -> str:
    return ", ".join(f"{hx.YEAR}-{m:02d}" for m in range(last, first - 1, -1))


def episodes_project(tmp_path: Path) -> Project:
    orientadores = tuple(Orientador(o) for o in hx.PROJECT.orientadores)
    info = ProjectInfo(unit=hx.UNIT, doctor=hx.PROJECT.doctor, periods=hx.PROJECT.periods,
                       orientadores=orientadores)  # fmt: skip
    return Project.create(tmp_path / "p", info)


def test_episodes_by_year(tmp_path: Path) -> None:
    project = episodes_project(tmp_path)
    project.import_paths([episodes(tmp_path, "ano.xls", f"Ano = {hx.YEAR}", ano_page=True)])
    state = project.report_state("P05.R01")
    assert state.status is Status.VALID
    assert state.issues == ()


def test_episodes_by_a_list_of_the_12_months(tmp_path: Path) -> None:
    project = episodes_project(tmp_path)
    path = episodes(tmp_path, "meses.xls", f"(Mês = {months(1, 12)})", ano_page=False)
    (outcome,) = project.import_paths([path])
    assert outcome.status is Status.VALID
    state = project.report_state("P05.R01")
    assert state.status is Status.VALID
    assert state.issues == ()


def test_episodes_by_month_files_must_cover_the_year(tmp_path: Path) -> None:
    project = episodes_project(tmp_path)
    first = episodes(tmp_path, "s1.xls", f"(Mês = {months(1, 6)})", ano_page=False)
    project.import_paths([first])
    state = project.report_state("P05.R01")
    assert state.status is Status.WARNING
    (issue,) = state.issues
    assert issue.rule == "S01.missing_months"
    assert "Jul" in issue.message
    assert "Dez" in issue.message
    second = episodes(tmp_path, "s2.xls", f"(Mês = {months(7, 12)})", ano_page=False)
    project.import_paths([second])
    assert project.report_state("P05.R01").status is Status.VALID
