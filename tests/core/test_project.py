"""Project storage, import, re-validation and statuses (TECH_SPECS §4, §7; PRD §6.1–6.3)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from mimufs.core.period import Period
from mimufs.core.project import (
    Project,
    ProjectError,
    ProjectInfo,
    default_name,
    project_files,
)
from mimufs.core.readers.mimuf_header import read_mimuf_file
from mimufs.core.validation import messages as M
from mimufs.core.validation.result import Status
from tests.fixtures import make_fixtures as mf
from tests.fixtures.broken import Scenario

INFO = ProjectInfo(
    unit=mf.UNIT,
    doctor=mf.PROJECT_DOCTOR,
    orientadores=mf.ORIENTADORES,
    periods=(Period.year(mf.YEAR),),
    description="Teste",
)


def new_project(tmp_path: Path, info: ProjectInfo = INFO) -> Project:
    return Project.create(tmp_path / "projeto", info)


def valid_paths(fixtures: dict[str, mf.Fixture], code: str | None = None) -> list[Path]:
    return [
        f.path for f in fixtures.values() if f.kind == "valid" and (code is None or f.code == code)
    ]


# ---------------------------------------------------------------------- create / open


def test_create_lays_out_the_folder(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    name = default_name(mf.UNIT, (Period.year(mf.YEAR),), mf.PROJECT_DOCTOR)
    assert project.db_path.name == f"{name}.mimufs"
    assert {p.name for p in project.folder.iterdir()} >= {
        "raw",
        "exports",
        "logs",
        project.db_path.name,
    }
    assert project.db_path.name.startswith("MEDICO_SINTETICO_UM_USF_Sint")
    info = project.info
    assert (info.unit, info.doctor, info.years, info.description) == (
        mf.UNIT, mf.PROJECT_DOCTOR, [mf.YEAR], "Teste",
    )  # fmt: skip
    assert info.title == f"{mf.UNIT} · {mf.YEAR}"


@pytest.mark.parametrize(
    ("doctor", "name"),
    [
        ("ANA SOUSA: M 01234", "ANA_SOUSA_USF_Exemplo_2024"),
        ("RUI COSTA M:04321", "RUI_COSTA_USF_Exemplo_2024"),
        ("", "USF_Exemplo_2024"),
    ],
)
def test_default_name_leads_with_the_doctor(doctor: str, name: str) -> None:
    """Two doctors of one unit get two folders, not one clash."""
    assert default_name("USF Exemplo", (Period.year(2024),), doctor) == name


def test_create_refuses_an_existing_project_and_an_empty_unit(tmp_path: Path) -> None:
    new_project(tmp_path)
    with pytest.raises(ProjectError, match="Já existe"):
        new_project(tmp_path)
    with pytest.raises(ProjectError, match="unidade"):
        Project.create(
            tmp_path / "outro", ProjectInfo(unit=" ", doctor="", periods=(Period.year(2024),))
        )


def test_open_by_file_or_folder(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    assert Project.open(project.db_path).info.unit == mf.UNIT
    assert Project.open(project.folder).db_path == project.db_path
    with pytest.raises(ProjectError):
        Project.open(tmp_path / "nada")
    not_a_project = tmp_path / "x.mimufs"
    not_a_project.write_bytes(b"not a database")
    with pytest.raises(ProjectError, match="válido"):
        Project.open(not_a_project)


def test_project_files_spare_a_shared_folder(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    project.close()
    folder = project.folder
    assert set(project_files(project.db_path)) == {
        project.db_path, folder / "raw", folder / "exports", folder / "logs",
    }  # fmt: skip
    other = Project.create(folder, ProjectInfo(unit="USF Outra", doctor="", periods=INFO.periods))
    other.close()
    # raw/ may hold the other project's copies: only the database goes
    assert project_files(project.db_path) == [project.db_path]
    assert project_files(other.db_path) == [other.db_path]


# --------------------------------------------------------------------------- import


def test_import_the_valid_set(tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    project = new_project(tmp_path)
    outcomes = project.import_paths(valid_paths(synthetic_fixtures))
    # P01.01.L04, P02.01.R04, P06.01.R02 and P07.01.01.L01 are hidden for now; P04.R06 has 2
    # files, P06.01.01.L03 12 (one per month)
    assert len(outcomes) == 48
    assert {o.status for o in outcomes} == {Status.VALID}
    assert all(o.slots for o in outcomes)
    overview = project.overview()
    for code, state in overview.items():
        if code.startswith("SCLINICO"):
            assert state.status is Status.PENDING
            assert state.available
            assert state.passes  # optional: without it the rest is built (Diogo, 2027-01-02)
            continue
        assert state.status is Status.VALID, code
        assert state.filled == len(state.required_slots), code
        assert state.passes


def test_raw_copies_are_byte_identical(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    path = synthetic_fixtures["variants/footer"].path
    (outcome,) = project.import_paths([path])
    (copy,) = list(project.raw_dir.iterdir())
    assert copy.read_bytes() == path.read_bytes()
    assert copy.name.startswith(hashlib.sha256(path.read_bytes()).hexdigest()[:12])
    (record,) = project.files()
    assert record.n_footer == 1  # footer removed from the data, kept in raw/ (V12)
    assert outcome.file_id == record.file_id


def test_stored_sheet_round_trips(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    for name in ("valid/P02.01.R03/2024-12", "valid/P01.01.L03/2024-12", "variants/legacy_biff"):
        path = synthetic_fixtures[name].path
        (outcome,) = project.import_paths([path])
        assert outcome.file_id is not None
        stored = project.load_sheet(outcome.file_id)
        original = read_mimuf_file(path)
        assert stored.rows.equals(original.rows), name
        assert (stored.header, stored.header2, stored.pages, stored.filter) == (
            original.header, original.header2, original.pages, original.filter,
        ), name  # fmt: skip


def test_rejected_files_are_not_stored(
    tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    project = new_project(tmp_path)
    for name in ("V01_html", "V01_corrupt", "V01_no_header", "V02_unknown"):
        sc = broken_scenarios[name]
        (outcome,) = project.import_paths(list(sc.files))
        assert outcome.file_id is None
        assert outcome.status is Status.ERROR
        ((cid, severity),) = sc.expect
        assert [(i.check_id, i.severity) for i in outcome.issues] == [(cid, severity)]
        assert sc.contains[0] in outcome.issues[0].message
    assert project.files() == []
    assert list(project.raw_dir.iterdir()) == []


def test_file_dropped_on_the_wrong_report(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    path = synthetic_fixtures["valid/P01.01.L03/2024-12"].path
    (outcome,) = project.import_paths([path], expected_code="P01.01.L01")
    assert outcome.file_id is None
    assert outcome.issues[0].check_id == "V02"
    assert "é o P01.01.L03" in outcome.issues[0].message
    assert "não o P01.01.L01" in outcome.issues[0].message
    (ok,) = project.import_paths([path], expected_code="P01.01.L03")
    assert ok.status is Status.VALID


def test_sclinico_csv_is_imported_and_checked(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    fixture = synthetic_fixtures["sclinico/csv"]
    (outcome,) = project.import_paths([fixture.path])
    assert (outcome.code, outcome.status) == ("SCLINICO.consultas", Status.VALID)
    state = project.report_state("SCLINICO.consultas")
    assert (state.status, state.passes, state.filled) == (Status.VALID, True, 1)
    assert state.files[0].n_rows == fixture.n_rows
    labels, frame = project.file_table(state.files[0].file_id)
    assert labels[:3] == ["Data", "Hora", "Tipo de consulta"]
    assert frame.height == fixture.n_rows
    assert str(frame["data"][0]).startswith(str(mf.YEAR))
    # the byte copy stays in raw/, like every import
    assert any(p.name.endswith(fixture.path.name) for p in project.raw_dir.iterdir())


def test_sclinico_checks(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    csv = tmp_path / "consultas.csv"
    csv.write_text(
        "data;utente;tipo_consulta\n"
        f"15-01-{mf.YEAR};900000001;Aberta\n"
        f"15-01-{mf.YEAR - 1};900000002;Aberta\n"  # outside the project's year
        f"sem data;12345;Aberta\n",  # no date, bad SNS number
        encoding="utf-8",
    )
    (outcome,) = project.import_paths([csv])
    assert outcome.status is Status.WARNING
    found = {i.check_id: i for i in project.issues("SCLINICO.consultas")}
    assert set(found) == {"V04", "S01"}  # bad SNS numbers: 04 Qualidade dos dados, not here
    texts = " ".join(i.message for i in project.issues("SCLINICO.consultas"))
    assert "1 consulta fora do período do projeto" in texts
    assert "1 consulta sem data válida" in texts
    assert "Meses sem dados: Fev" in texts
    (again,) = project.import_paths([csv])  # same file twice → V11
    assert any(i.check_id == "V11" for i in again.issues)


def test_hidden_reports_are_left_out(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """P01.01.L04 and P02.01.R04 have ``enabled: false`` for now (Diogo, 2026-12-08)."""
    project = new_project(tmp_path)
    assert not {"P01.01.L04", "P02.01.R04"} & set(project.report_codes())
    hidden = [f.path for f in synthetic_fixtures.values() if f.kind == "hidden"]
    outcomes = project.import_paths(hidden)
    assert {(o.code, o.file_id, o.issues[0].check_id) for o in outcomes} == {(None, None, "V02")}
    assert "não é usado nesta versão" in outcomes[0].issues[0].message
    assert not project.files()


def test_unreadable_appointments_are_refused(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    csv = tmp_path / "consultas.csv"
    csv.write_text("data;nome\n2024-01-01;X\n", encoding="utf-8")
    (outcome,) = project.import_paths([csv])
    assert (outcome.code, outcome.file_id, outcome.status) == ("SCLINICO.consultas", None,
                                                               Status.ERROR)  # fmt: skip
    assert outcome.issues[0].message == M.text("V01.appointments_csv", detail="utente, "
                                               "tipo_consulta")[0]  # fmt: skip
    pdf = tmp_path / "outro.pdf"
    pdf.write_bytes(b"%PDF-1.4 not really a pdf")
    (bad,) = project.import_paths([pdf])
    assert (bad.code, bad.file_id) == ("SCLINICO.consultas", None)


def test_folders_are_imported_recursively(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    folder = synthetic_fixtures["valid/P04.01.L05/2024-01"].path.parent
    outcomes = project.import_paths([folder])
    assert len(outcomes) == 12
    assert project.report_state("P04.01.L05").status is Status.VALID


def test_an_import_can_stop_between_files(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """«Cancelar» stops before the next file: the files already stored stay and are checked."""
    project = new_project(tmp_path)
    folder = synthetic_fixtures["valid/P04.01.L05/2024-01"].path.parent
    seen: list[int] = []
    outcomes = project.import_paths(
        [folder], progress=lambda pct, _name: seen.append(pct), cancel=lambda: len(seen) >= 3
    )
    assert len(outcomes) == 3
    assert len(project.files("P04.01.L05")) == 3
    state = project.report_state("P04.01.L05")
    assert state.filled == 3  # validated like a full import (the missing months are listed)
    assert state.missing


# ------------------------------------------------------------- broken scenarios via storage


def test_broken_scenarios_through_the_project(
    tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    """Same expectations as the pure checks, after storage in DuckDB and re-validation."""
    failures = {}
    for name, sc in broken_scenarios.items():
        if sc.code is None:
            continue
        project = Project.create(tmp_path / name, INFO)
        project.import_paths(list(sc.files))
        state = project.report_state(sc.code)
        got = {(i.check_id, i.severity) for i in state.issues}
        if got != sc.expect:
            failures[name] = (sorted(got), sorted(sc.expect))
        expected_status = max((s for _, s in sc.expect), default=Status.VALID)
        if state.status is not expected_status:
            failures[name + " status"] = (state.status, expected_status)
    assert failures == {}


def test_monthly_tiles_show_the_gap(tmp_path: Path, broken_scenarios: dict[str, Scenario]) -> None:
    project = new_project(tmp_path)
    project.import_paths(list(broken_scenarios["S01_coverage_gap"].files))  # Jul–Out missing
    tiles = {s.slot.label: s.status for s in project.report_state("P06.01.01.L03").slots}
    assert [k for k, v in tiles.items() if v is Status.PENDING] == ["Jul", "Ago", "Set", "Out"]
    assert {v for k, v in tiles.items() if k not in ("Jul", "Ago", "Set", "Out")} == {Status.VALID}


# ----------------------------------------------------------------- decisions / re-validation


def test_remove_file_revalidates(tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    project = new_project(tmp_path)
    project.import_paths(valid_paths(synthetic_fixtures, "P10.01.L01"))
    victim = next(f for f in project.files("P10.01.L01") if "altura" in f.original_name)
    project.remove_file(victim.file_id)
    state = project.report_state("P10.01.L01")
    assert state.status is Status.WARNING
    assert [i.message for i in state.issues] == ["Falta 1 extração: Altura."]
    assert any(victim.sha256[:12] in p.name for p in project.raw_dir.iterdir())  # copy kept


def test_missing_extractions_warn_but_do_not_block(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    project.import_paths(valid_paths(synthetic_fixtures, "P04.01.L05")[:10])
    state = project.report_state("P04.01.L05")
    assert (state.status, state.passes, state.needs_ack) == (Status.WARNING, True, False)
    assert [i.rule for i in state.missing] == ["S01.missing_slots"]
    assert state.blocking == ()


def test_file_header_rebuilds_the_metadata_block(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    project.import_paths([synthetic_fixtures[f"valid/P01.01.L01/{mf.YEAR}-12"].path])
    (stored,) = project.files("P01.01.L01")
    header = project.file_header(stored.file_id)
    assert header.lines[0] == "P01.01.L01. Inscritos > Utente"  # HTML escapes undone
    assert header.lines[1] == "Filtro do relatório:"
    assert header.lines[2].startswith(f"(Mês = {mf.YEAR}-12)")
    assert "Páginas:" in header.lines
    assert f"Mês: {mf.YEAR}-12" in header.lines
    assert all(isinstance(row, str) and row for row in header.footer)


def test_old_projects_get_issue_rules_on_open(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """Issues stored before 2026-12-12 have no rule: the report is checked again on open."""
    project = new_project(tmp_path)
    project.import_paths(valid_paths(synthetic_fixtures, "P04.01.L05")[:10])
    with project.connect() as con:
        con.execute("UPDATE issues SET rule = NULL")
    assert project.report_state("P04.01.L05").passes is False  # unknown rule: blocks
    project.close()
    reopened = Project.open(project.db_path)
    state = reopened.report_state("P04.01.L05")
    assert [i.rule for i in state.issues] == ["S01.missing_slots"]
    assert state.passes


def test_issues_are_checked_again_when_the_checks_change(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """A project last opened by another build re-runs its checks: no stale warnings."""
    project = new_project(tmp_path)
    project.import_paths(valid_paths(synthetic_fixtures, "P04.01.L05")[:10])
    with project.connect() as con:
        con.execute("UPDATE issues SET message = 'velho'")
        con.execute("UPDATE meta SET value = 'other build' WHERE key = 'checks_digest'")
    project.close()
    reopened = Project.open(project.db_path)
    assert "velho" not in [i.message for i in reopened.report_state("P04.01.L05").issues]
    with reopened.connect() as con:
        con.execute("UPDATE issues SET message = 'velho'")  # same build: nothing re-run
    reopened.close()
    again = Project.open(project.db_path)
    assert {i.message for i in again.report_state("P04.01.L05").issues} == {"velho"}


def test_acknowledge_warnings_until_they_change(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    paths = valid_paths(synthetic_fixtures, "P04.01.L05")
    project.import_paths(paths[:10])
    (copy,) = _renamed_copies(tmp_path, paths[:1])
    project.import_paths([copy])  # the same bytes twice: V11, which must be acknowledged
    state = project.report_state("P04.01.L05")
    assert (state.status, state.passes) == (Status.WARNING, False)
    project.acknowledge("P04.01.L05", "ficheiro repetido")
    assert project.report_state("P04.01.L05").passes
    project.import_paths(paths[10:11])  # only the missing months change: still acknowledged
    assert project.report_state("P04.01.L05").passes
    (copy,) = _renamed_copies(tmp_path, paths[1:2])
    project.import_paths([copy])  # a new warning that blocks: confirm again
    state = project.report_state("P04.01.L05")
    assert (state.status, state.acknowledged, state.passes) == (Status.WARNING, False, False)


def _renamed_copies(tmp_path: Path, paths: list[Path]) -> list[Path]:
    out = tmp_path / "copies"
    out.mkdir(exist_ok=True)
    copies = []
    for path in paths:
        target = out / f"copia_{path.name}"
        target.write_bytes(path.read_bytes())
        copies.append(target)
    return copies


def test_errors_cannot_be_acknowledged(
    tmp_path: Path, broken_scenarios: dict[str, Scenario]
) -> None:
    project = new_project(tmp_path)
    project.import_paths(list(broken_scenarios["V06_other_doctor"].files))
    with pytest.raises(ProjectError, match="erros"):
        project.acknowledge("P04.01.L05")


def test_skip_optional_reports_only(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    project.set_skipped("P04.R06", True)
    state = project.report_state("P04.R06")
    assert (state.status, state.passes) == (Status.SKIPPED, True)
    with pytest.raises(ProjectError, match="obrigatório"):
        project.set_skipped("P01.01.L01", True)
    project.set_skipped("P04.R06", False)
    assert project.report_state("P04.R06").status is Status.PENDING


def test_optional_pending_reports_do_not_block(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    assert project.report_state("P04.R06").passes  # optional
    assert not project.report_state("P01.01.L01").passes  # required


def test_changing_the_unit_revalidates(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = new_project(tmp_path)
    project.import_paths(valid_paths(synthetic_fixtures, "P01.01.L03"))
    project.update_info(unit="USF Outra")
    state = project.report_state("P01.01.L03")
    assert [(i.check_id, i.severity) for i in state.issues] == [("V03", Status.ERROR)]
    project.update_info(unit=mf.UNIT)
    assert project.report_state("P01.01.L03").status is Status.VALID


def test_event_log(tmp_path: Path, broken_scenarios: dict[str, Scenario]) -> None:
    project = new_project(tmp_path)
    project.import_paths(list(broken_scenarios["V04_outside_year"].files))  # 11 ok + 1 wrong
    kinds = [kind for _, kind, _, _ in project.events()]
    assert "OK" in kinds
    assert "V04" in kinds
    for _, _, _, message in project.events():
        assert "900" not in message  # no SNS numbers in the log
