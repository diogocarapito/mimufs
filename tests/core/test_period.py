"""The project period: date ranges to the day, with interruptions (PRD §6.2)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from mimufs.core import period
from mimufs.core.period import Period, PeriodError
from mimufs.core.project import Project, ProjectError, ProjectInfo
from mimufs.core.validation.result import Status
from tests.fixtures import make_fixtures as mf


def p(a: str, b: str) -> Period:
    return Period(date.fromisoformat(a), date.fromisoformat(b))


def test_periods_are_sorted_and_checked() -> None:
    later, earlier = p("2024-09-01", "2024-12-31"), p("2024-01-01", "2024-06-30")
    assert period.normalise([later, earlier]) == (earlier, later)
    with pytest.raises(PeriodError, match="anterior"):
        p("2024-05-01", "2024-04-30")
    with pytest.raises(PeriodError, match="sobrepor"):
        period.normalise([p("2024-01-01", "2024-06-30"), p("2024-06-30", "2024-12-31")])
    with pytest.raises(PeriodError, match="no máximo 2 anos civis"):
        period.normalise([p("2023-06-01", "2025-01-31")])
    with pytest.raises(PeriodError, match="pelo menos"):
        period.normalise([])


def test_months_span_and_texts() -> None:
    leave = period.normalise([p("2024-01-15", "2024-06-10"), p("2024-09-01", "2024-12-31")])
    assert period.months(leave) == [f"2024-{m:02d}" for m in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12)]
    assert period.span_months(leave) == [f"2024-{m:02d}" for m in range(1, 13)]
    assert period.text(leave) == "15/01/2024–10/06/2024 + 01/09/2024–31/12/2024"
    assert period.text((Period.year(2024),)) == "2024"
    assert period.text((Period.year(2023), Period.year(2024))) == "2023–2024"
    assert period.name_part(leave) == "2024"
    assert period.years((p("2023-07-01", "2024-06-30"),)) == [2023, 2024]
    assert period.from_json(period.to_json(leave)) == leave
    assert period.previous_year(date(2026, 5, 2)) == (Period.year(2025),)
    assert period.next_period_after(leave).start == date(2025, 1, 1)
    assert p("2024-03-15", "2024-03-20").contains(date(2024, 3, 16))
    split = period.with_interruption((Period.year(2024),))
    assert split == (p("2024-01-01", "2024-06-16"), p("2024-07-17", "2024-12-31"))
    assert period.normalise(split) == split
    short = (p("2024-01-01", "2024-01-31"),)
    assert period.with_interruption(short)[1].start == date(2024, 2, 1)


# ------------------------------------------------------------------------ in a project


def test_editing_the_period_revalidates(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    info = ProjectInfo(
        unit=mf.UNIT,
        doctor=mf.PROJECT_DOCTOR,
        orientadores=mf.ORIENTADORES,
        periods=(Period.year(mf.YEAR),),
    )
    project = Project.create(tmp_path / "p", info)
    paths = [
        f.path for f in synthetic_fixtures.values() if f.kind == "valid" and f.code == "P01.01.L01"
    ]
    project.import_paths(paths)
    assert project.report_state("P01.01.L01").status is Status.VALID
    project.update_info(periods=[p(f"{mf.YEAR}-03-15", f"{mf.YEAR}-09-30")])
    state = project.report_state("P01.01.L01")
    assert [s.slot.label for s in state.slots] == ["Set"]  # the period's last month
    assert {(i.check_id, i.severity) for i in state.issues} == {
        ("V04", Status.ERROR),  # Dec now falls outside the whole project period
        ("S01", Status.WARNING),  # Set missing
    }
    assert project.info.title == f"{mf.UNIT} · 15/03/{mf.YEAR}–30/09/{mf.YEAR}"
    with pytest.raises(ProjectError, match="sobrepor"):
        project.update_info(periods=[Period.year(2024), p("2024-06-01", "2024-07-01")])


def test_projects_stored_with_years_still_open(tmp_path: Path) -> None:
    info = ProjectInfo(unit=mf.UNIT, doctor="", periods=(Period.year(2024),))
    project = Project.create(tmp_path / "p", info)
    with project.connect() as con:  # simulate a project saved before periods existed
        con.execute("DELETE FROM meta WHERE key = 'periods'")
        con.execute("INSERT INTO meta VALUES ('years', '[2024]')")
    assert project.info.periods == (Period.year(2024),)
