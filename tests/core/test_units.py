"""Projects with médicos orientadores and more than one unit (PRD §6.2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mimufs.core.period import Period
from mimufs.core.project import Orientador, Project, ProjectError, ProjectInfo, Unidade
from mimufs.core.validation.result import Status
from tests.conftest import OTHER_UNIT
from tests.fixtures import make_fixtures as mf

YEAR = (Period.year(mf.YEAR),)


def info(**changes: object) -> ProjectInfo:
    values: dict[str, object] = {
        "unit": mf.UNIT,
        "doctor": "Interno Teste",
        "periods": YEAR,
        "orientadores": mf.ORIENTADORES,
        "extra_units": (Unidade(OTHER_UNIT),),
    }
    return ProjectInfo(**(values | changes))  # type: ignore[arg-type]


def valid(fixtures: dict[str, mf.Fixture], code: str | None = None) -> list[Path]:
    return [f.path for f in fixtures.values()
            if f.kind == "valid" and (code is None or f.code == code)]  # fmt: skip


# ------------------------------------------------------------------------ the fields


def test_orientadores_and_units_are_saved(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "p", info(orientadores=(
        Orientador(" MEDICO A: M 1 "), Orientador("MEDICO B: M 2", list_analysis=False),
        Orientador(""),
    )))  # fmt: skip
    again = Project.open(project.db_path).info
    assert again.orientadores == (Orientador("MEDICO A: M 1"), Orientador("MEDICO B: M 2", False))
    assert again.orientador == "MEDICO A: M 1"
    assert again.units == (mf.UNIT, OTHER_UNIT)
    project.update_info(
        orientadores=(Orientador("MEDICO C: M 3", list_analysis=False),),
        extra_units=(Unidade(OTHER_UNIT, analysis=False), Unidade(mf.UNIT), Unidade("  ")),
    )
    edited = project.info
    assert edited.orientadores == (Orientador("MEDICO C: M 3"),)  # the main one always counts
    assert edited.extra_units == (Unidade(OTHER_UNIT, analysis=False),)  # repeats dropped


def test_at_most_three(tmp_path: Path) -> None:
    with pytest.raises(ProjectError):
        info(orientadores=tuple(Orientador(f"M{n}") for n in range(4)))
    with pytest.raises(ProjectError):
        info(extra_units=tuple(Unidade(f"U{n}") for n in range(3)))


def test_old_projects_have_none(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "p", info(orientadores=(), extra_units=()))
    assert (project.info.orientadores, project.info.extra_units) == ((), ())
    assert not project.ctx.multi_unit


# ------------------------------------------------------------------- several units


def test_every_unit_needs_its_own_extractions(
    tmp_path: Path,
    synthetic_fixtures: dict[str, mf.Fixture],
    other_unit_fixtures: dict[str, mf.Fixture],
) -> None:
    project = Project.create(tmp_path / "p", info())
    code = "P04.01.L05"  # 12 months
    project.import_paths(valid(synthetic_fixtures, code))
    state = project.report_state(code)
    assert len(state.slots) == 24
    assert {s.slot.unit for s in state.slots} == {mf.UNIT, OTHER_UNIT}
    assert state.filled == 12
    s01 = [i for i in state.issues if i.check_id == "S01"]
    assert [i.location for i in s01] == [OTHER_UNIT]  # what is missing, and for which unit
    # the other unit's files are not duplicates of the first unit's
    outcomes = project.import_paths(valid(other_unit_fixtures, code))
    assert {o.status for o in outcomes} == {Status.VALID}
    assert outcomes[0].slots == (f"Jan ({OTHER_UNIT})",)
    state = project.report_state(code)
    assert (state.status, state.filled) == (Status.VALID, 24)
    assert {f.unit for f in state.files} == {mf.UNIT, OTHER_UNIT}


def test_rows_are_joined_with_their_unit(
    tmp_path: Path,
    synthetic_fixtures: dict[str, mf.Fixture],
    other_unit_fixtures: dict[str, mf.Fixture],
) -> None:
    project = Project.create(tmp_path / "p", info())
    code = "P01.01.L03"
    project.import_paths(valid(synthetic_fixtures, code) + valid(other_unit_fixtures, code))
    titles, table = project.report_table(code)
    assert titles[:2] == ["Unidade", "Ficheiro"]
    files = project.files(code)
    assert table.height == sum(f.n_rows for f in files)
    per_unit = dict(table.group_by("Unidade").len().iter_rows())
    assert set(per_unit) == {mf.UNIT, OTHER_UNIT}
    assert per_unit[OTHER_UNIT] == sum(f.n_rows for f in files if f.unit == OTHER_UNIT)


def test_a_unit_outside_the_project_is_refused(
    tmp_path: Path, other_unit_fixtures: dict[str, mf.Fixture]
) -> None:
    project = Project.create(tmp_path / "p", info(extra_units=()))
    (outcome,) = project.import_paths(valid(other_unit_fixtures, "P01.01.L03"))
    assert outcome.status is Status.ERROR
    assert any(i.check_id == "V03" for i in outcome.issues)
    assert project.report_state("P01.01.L03").status is Status.ERROR  # a red tile


def test_the_orientador_may_work_in_any_unit(
    tmp_path: Path, other_unit_fixtures: dict[str, mf.Fixture]
) -> None:
    """S05 looks at the family doctors of every unit together."""
    project = Project.create(tmp_path / "p", info())
    project.import_paths(valid(other_unit_fixtures, "P01.01.L01"))
    assert not [i for i in project.report_state("P01.01.L01").issues if i.check_id == "S05"]
