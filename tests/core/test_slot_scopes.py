"""Reports with more than one way to fill a slot (Diogo, 2026-12-14).

* P04.R06 (Top problemas): two files per month, the whole unit (Médico Familia = Total) and the
  médico orientador's list; another doctor's page is refused (V06) and fills nothing.
* P05.R01 (Episódios): the year is one file with Ano = 2026, or Mês files that together cover
  January to December; missing months are listed (S01).
* P06.01.01.L03 (Medicação): by month; 9 of 12 months are enough, and a month of the year
  before stands in for a missing one.
* P10.01.L01 (Biometria): any month of the period fills the slots (December preferred).
* P07.03.01.L01 (Análises): two lab codes of total cholesterol both fill its slot.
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


def rewrite(src: Path, dest: Path, old: str, new: str) -> Path:
    """A copy of a synthetic export with ``old`` replaced in its metadata cells."""
    wb = openpyxl.load_workbook(io.BytesIO(src.read_bytes()))
    for row in wb.active.iter_rows(max_row=20):
        for cell in row:
            if isinstance(cell.value, str):
                cell.value = cell.value.replace(old, new)
    wb.save(dest)
    return dest


def drugs(fixtures: dict[str, mf.Fixture], months: range) -> list[Path]:
    return [fixtures[f"valid/P06.01.01.L03/{mf.YEAR}-{m:02d}"].path for m in months]


def test_drugs_nine_months_are_enough(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = synthetic_project(tmp_path)
    project.import_paths(drugs(synthetic_fixtures, range(1, 10)))  # Jan–Set
    state = project.report_state("P06.01.01.L03")
    assert state.status is Status.VALID
    assert state.issues == ()
    tiles = {s.slot.label: s.status for s in state.slots}
    assert tiles["Set"] is Status.VALID
    assert tiles["Out"] is Status.PENDING


def test_drugs_eight_months_ask_for_more(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = synthetic_project(tmp_path)
    project.import_paths(drugs(synthetic_fixtures, range(1, 9)))  # Jan–Ago
    (issue,) = project.report_state("P06.01.01.L03").issues
    assert issue.rule == "S01.missing_months_previous"
    assert issue.missing  # never blocks
    assert f"Set {mf.YEAR - 1}" in (issue.fix_hint or "")


def test_drugs_previous_year_month_stands_in(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = synthetic_project(tmp_path)
    y = mf.YEAR
    last_year = [
        rewrite(p, tmp_path / f"{m}.xls", f"{y}-{m:02d}", f"{y - 1}-{m:02d}")
        for m, p in zip((7, 8, 9, 10), drugs(synthetic_fixtures, range(7, 11)), strict=True)
    ]
    outcomes = project.import_paths([*drugs(synthetic_fixtures, range(1, 7)), *last_year])
    assert {o.status for o in outcomes} == {Status.VALID}  # no V04 for the previous year
    state = project.report_state("P06.01.01.L03")
    assert state.issues == ()  # 6 + 4 stand-ins = 10 ≥ 9
    tiles = {s.slot.label: s.status for s in state.slots}
    assert tiles["Out"] is Status.VALID  # Out 2023 fills Out 2024
    assert tiles["Nov"] is Status.PENDING


def test_biometrics_any_month_of_the_period(tmp_path: Path) -> None:
    project = episodes_project(tmp_path)
    path = hx.write_all(tmp_path / "x")["P10.01.L01"]  # Mês = 2026-10
    (outcome,) = project.import_paths([path])
    assert outcome.status is Status.VALID
    assert outcome.slots == ("Peso",)


def test_two_lab_codes_of_total_cholesterol(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = synthetic_project(tmp_path)
    src = synthetic_fixtures["valid/P07.03.01.L01/colesterol_total"].path
    other = rewrite(src, tmp_path / "col2.xls", "651029:Colesterol total, s/l",
                    "650410:COLESTEROL TOTAL")  # fmt: skip
    project.import_paths([src, other])
    state = project.report_state("P07.03.01.L01")
    assert not [i for i in state.issues if i.check_id == "V11"]
    (tile,) = [s for s in state.slots if s.slot.label == "Colesterol total"]
    assert len(tile.file_ids) == 2


def test_biometrics_optional_types(tmp_path: Path) -> None:
    """Método, «Carga tabágica em UMA» and «Índice de Barthel» may be extracted (Diogo,
    2026-12-14): they fill their own tiles and are never a missing extraction."""
    project = episodes_project(tmp_path)
    peso = hx.write_all(tmp_path / "x")["P10.01.L01"]
    barthel = rewrite(peso, tmp_path / "barthel.xls", "Peso(Kg)", "Índice de Barthel")
    uma = rewrite(peso, tmp_path / "uma.xls", "Peso(Kg)", "Carga tabágica em UMA")
    outcomes = project.import_paths([barthel, uma])
    assert {o.status for o in outcomes} == {Status.VALID}
    assert sorted(o.slots for o in outcomes) == [("Carga tabágica (UMA)",), ("Índice de Barthel",)]
    state = project.report_state("P10.01.L01")
    assert [s.slot.label for s in state.optional_slots] == [
        "Método",
        "Carga tabágica (UMA)",
        "Índice de Barthel",
    ]
    assert (state.filled, len(state.required_slots)) == (0, 5)
    (missing,) = state.missing
    assert "Barthel" not in missing.message
    assert "UMA" not in missing.message
    assert "Peso" in missing.message


def test_drugs_flag_medico_familia_is_fine(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """Flag Médico Família = Médico Família (with Médico Familia and Médico = Total) is a
    correct export, not a V06 warning (Diogo, 2026-12-14)."""
    project = synthetic_project(tmp_path)
    src = drugs(synthetic_fixtures, range(9, 10))[0]
    flagged = set_page(src, tmp_path / "flag.xls", "Flag Médico Família", "Médico Família")
    (outcome,) = project.import_paths([flagged])
    assert outcome.status is Status.VALID
    assert not [i for i in project.issues("P06.01.01.L03") if i.check_id == "V06"]


def test_snapshot_any_month_of_the_period(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """A snapshot report (one month) takes any month inside the period, not only the last."""
    project = synthetic_project(tmp_path)
    src = synthetic_fixtures[f"valid/P01.01.L03/{mf.YEAR}-12"].path
    november = rewrite(src, tmp_path / "nov.xls", f"{mf.YEAR}-12", f"{mf.YEAR}-11")
    (outcome,) = project.import_paths([november])
    assert outcome.status is Status.VALID
    assert project.report_state("P01.01.L03").status is Status.VALID
