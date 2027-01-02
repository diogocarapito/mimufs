"""Checks V01–V12 and S01–S04 (PRD §6.3.2) on the valid and the deliberately broken fixtures."""

from __future__ import annotations

import dataclasses
import hashlib
import string
from datetime import date
from pathlib import Path

import pytest

from mimufs.core.period import Period
from mimufs.core.project import Project, ProjectInfo
from mimufs.core.readers.excel import ROW_CEILING, FileFormat, UnreadableFileError
from mimufs.core.readers.mimuf_header import HeaderParseError, RawSheet, read_mimuf_file
from mimufs.core.specs import mimuf_specs
from mimufs.core.specs.models import MonthsSlots
from mimufs.core.validation import messages as M
from mimufs.core.validation.checks import check_file, column_letter, id_counts
from mimufs.core.validation.context import ProjectCtx
from mimufs.core.validation.result import Issue, Status, worst
from mimufs.core.validation.set_checks import ReportFile, check_report
from mimufs.core.validation.slots import expected_slots
from tests.core.test_slot_scopes import set_page
from tests.fixtures import make_fixtures as mf
from tests.fixtures.broken import Scenario

SPECS = mimuf_specs()
CTX = ProjectCtx(
    unit=mf.UNIT,
    doctor=mf.PROJECT_DOCTOR,
    orientadores=(mf.PROJECT_DOCTOR,),
    periods=(Period.year(mf.YEAR),),
)


def run_report(code: str, paths: list[Path], ctx: ProjectCtx = CTX) -> list[Issue]:
    """File checks + report checks for the files of one report, as the project will run them."""
    spec = SPECS[code]
    issues: list[Issue] = []
    files: list[ReportFile] = []
    for i, path in enumerate(paths):
        raw = read_mimuf_file(path)
        result = check_file(raw, spec, ctx, path.name, i)
        issues += result.issues
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        files.append(ReportFile(i, path.name, sha, raw, result.placement))
    return issues + check_report(spec, files, ctx)


# ---------------------------------------------------------------------- valid fixtures


def test_every_valid_report_has_no_issues(synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    by_code: dict[str, list[Path]] = {}
    for f in synthetic_fixtures.values():
        if f.kind in ("valid", "hidden") and f.code:
            by_code.setdefault(f.code, []).append(f.path)
    assert set(by_code) == set(SPECS)
    problems = {
        code: [(i.check_id, i.message) for i in run_report(code, paths)]
        for code, paths in by_code.items()
    }
    assert {k: v for k, v in problems.items() if v} == {}


def test_valid_files_fill_their_slots(synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    for f in synthetic_fixtures.values():
        if f.kind not in ("valid", "hidden") or f.code is None:
            continue
        spec = SPECS[f.code]
        placement = check_file(read_mimuf_file(f.path), spec, CTX, f.path.name).placement
        keys = {s.key for s in expected_slots(spec, CTX)}
        assert placement.slot_keys, f.name
        assert set(placement.slot_keys) <= keys, f.name


# ------------------------------------------------------------------- broken fixtures


def test_broken_fixtures_produce_exactly_the_expected_issues(
    broken_scenarios: dict[str, Scenario],
) -> None:
    """The M1 "Done when", at the core level: each scenario → the right statuses and texts."""
    failures: dict[str, str] = {}
    for name, sc in broken_scenarios.items():
        if sc.code is None:
            continue  # rejected at import: see test_import_level_scenarios
        issues = run_report(sc.code, list(sc.files))
        got = {(i.check_id, i.severity) for i in issues}
        text = " | ".join(i.message for i in issues)
        missing = [c for c in sc.contains if c not in text]
        if got != sc.expect or missing:
            failures[name] = f"got {sorted(got)}, expected {sorted(sc.expect)}, missing {missing}"
    assert failures == {}


def test_every_check_has_a_triggering_fixture(broken_scenarios: dict[str, Scenario]) -> None:
    triggered = {cid for sc in broken_scenarios.values() for cid, _ in sc.expect}
    # V09 needs a 1,048,576-row sheet: covered by test_truncated_sheet below instead.
    # V10 (patient IDs) is no import check since 2026-12-14: 04 Qualidade dos dados.
    expected = {f"V{n:02d}" for n in (*range(1, 12), 13) if n not in (9, 10)}
    expected |= {"S01", "S02", "S03", "S04"}
    assert expected <= triggered


def test_import_level_scenarios(broken_scenarios: dict[str, Scenario]) -> None:
    for name in ("V01_html", "V01_corrupt", "V01_no_header"):
        with pytest.raises((UnreadableFileError, HeaderParseError)):
            read_mimuf_file(broken_scenarios[name].files[0])
    unknown = read_mimuf_file(broken_scenarios["V02_unknown"].files[0])
    assert unknown.spec is None


def test_issues_say_what_where_and_how(broken_scenarios: dict[str, Scenario]) -> None:
    for sc in broken_scenarios.values():
        if sc.code is None:
            continue
        for issue in run_report(sc.code, list(sc.files)):
            assert issue.message.strip(), issue
            assert issue.fix_hint, issue
            if issue.check_id.startswith("V"):
                assert issue.location, issue
                assert issue.file_id is not None, issue


def test_footer_is_removed_without_an_issue(broken_scenarios: dict[str, Scenario]) -> None:
    sc = broken_scenarios["V12_footer"]
    mutated = next(p for p in sc.files if p.name == sc.mutated)
    assert len(read_mimuf_file(mutated).footer_rows) == 1
    assert run_report("P01.01.L03", list(sc.files)) == []


def test_ids_counted_for_info_card(broken_scenarios: dict[str, Scenario]) -> None:
    sc = broken_scenarios["V10_ids"]
    mutated = next(p for p in sc.files if p.name == sc.mutated)
    raw = read_mimuf_file(mutated)
    assert id_counts(check_file(raw, SPECS["P10.01.L01"], CTX, "x").bound) == (2, 1)


def test_orientador_in_the_family_doctor_list(
    synthetic_fixtures: dict[str, mf.Fixture],
) -> None:
    """S05 (PRD §6.2): after P01.01.L01, the main médico orientador must be one of its
    family doctors. The author ("Médico") isn't checked."""
    paths = [
        f.path for f in synthetic_fixtures.values() if f.kind == "valid" and f.code == "P01.01.L01"
    ]
    assert run_report("P01.01.L01", paths) == []  # "MEDICO SINTETICO UM: M 00001" is listed
    year = (Period.year(mf.YEAR),)
    typo = ProjectCtx(unit=mf.UNIT, doctor="Interno Teste", periods=year,
                      orientadores=("Medico Sintetico Un", mf.PROJECT_DOCTOR))  # fmt: skip
    issues = run_report("P01.01.L01", paths, typo)
    assert [(i.check_id, i.severity) for i in issues] == [("S05", Status.WARNING)]
    assert "O médico orientador («Medico Sintetico Un») não aparece" in issues[0].message
    assert issues[0].fix_hint
    assert issues[0].fix_hint.startswith("Escolha o nome exato (por exemplo: MEDICO SINTETICO UM")
    none = ProjectCtx(unit=mf.UNIT, doctor=mf.PROJECT_DOCTOR, periods=year)
    issues = run_report("P01.01.L01", paths, none)
    assert [(i.check_id, i.message) for i in issues] == [
        ("S05", "O projeto ainda não tem médico orientador.")
    ]
    # Only doctor-list reports are checked (P04.01.L05 has doctor pages, not a list).
    other = [
        f.path for f in synthetic_fixtures.values() if f.kind == "valid" and f.code == "P10.01.L01"
    ]
    assert run_report("P10.01.L01", other, typo) == []


# ------------------------------------------------------------------------- unit tests


def test_truncated_sheet(synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    """V09 🔴 at the format's row ceiling (OOXML 1,048,576; legacy BIFF 65,536)."""
    raw = read_mimuf_file(synthetic_fixtures["valid/P01.01.L03/2024-12"].path)
    for fmt in (FileFormat.OOXML, FileFormat.BIFF):
        cut: RawSheet = dataclasses.replace(raw, format=fmt, max_row=ROW_CEILING[fmt])
        issues = check_file(cut, SPECS["P01.01.L03"], CTX, "grande.xls").issues
        assert [(i.check_id, i.severity) for i in issues] == [("V09", Status.ERROR)]
        assert "provavelmente cortada" in issues[0].message
    below = dataclasses.replace(
        raw, max_row=ROW_CEILING[FileFormat.BIFF] - 1, format=FileFormat.BIFF
    )
    assert check_file(below, SPECS["P01.01.L03"], CTX, "x").issues == ()


def test_wrong_project_unit_flags_every_file(synthetic_fixtures: dict[str, mf.Fixture]) -> None:
    ctx = ProjectCtx(unit="USF Outra", doctor="", periods=(Period.year(mf.YEAR),))
    raw = read_mimuf_file(synthetic_fixtures["valid/P02.01.R01/2024-12"].path)  # unit in a column
    issues = check_file(raw, SPECS["P02.01.R01"], ctx, "x").issues
    assert [(i.check_id, i.severity) for i in issues] == [("V03", Status.ERROR)]
    assert "coluna A" in (issues[0].location or "")


def ctx_for(*ranges: tuple[str, str]) -> ProjectCtx:
    periods = tuple(Period(date.fromisoformat(a), date.fromisoformat(b)) for a, b in ranges)
    return ProjectCtx(
        unit=mf.UNIT, doctor=mf.PROJECT_DOCTOR, orientadores=(mf.PROJECT_DOCTOR,), periods=periods
    )


def labels(code: str, ctx: ProjectCtx = CTX) -> list[str]:
    return [s.label for s in expected_slots(SPECS[code], ctx)]


def test_expected_slots_per_kind() -> None:
    assert labels("P01.01.L01") == ["Dez"]  # the last month only (January dropped 2026-12-11)
    both = SPECS["P01.01.L01"].model_copy(
        update={"slots": MonthsSlots(kind="months", months=("start", "end"))}
    )
    assert [s.label for s in expected_slots(both, CTX)] == ["Jan", "Dez"]  # the anchors
    assert labels("P01.01.L03") == ["Dez"]  # end-of-period snapshot
    assert len(labels("P04.01.L05")) == 12  # every month
    assert labels("P06.01.01.L03")[::11] == ["Jan", "Dez"]  # by month (quarters until 2026-12)
    assert len(labels("P06.01.01.L03")) == 12
    assert labels("P10.01.L01") == [
        "Peso",
        "Altura",
        "PAs",
        "PAd",
        "DM desde",
        "Método",
        "Carga tabágica (UMA)",
        "Índice de Barthel",
    ]  # the last 3 optional (Diogo, 2026-12-14)
    assert [s.optional for s in expected_slots(SPECS["P10.01.L01"], CTX)].count(True) == 3
    assert labels("P05.R01") == ["2024"]
    icpc = expected_slots(SPECS["P04.01.L01"], CTX)
    assert [s.label for s in icpc] == ["Lote 1", "Lote 2", "Lote 3"]
    assert icpc[2].detail == "S74 → Z29 · 232 códigos"


def test_expected_slots_follow_the_project_period() -> None:
    """A period to the day: snapshots at its first/last month, only the months it touches."""
    mid_year = ctx_for(("2024-03-15", "2024-09-10"))
    assert labels("P01.01.L01", mid_year) == ["Set"]
    assert labels("P01.01.L03", mid_year) == ["Set"]
    assert labels("P04.01.L05", mid_year) == ["Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set"]
    assert labels("P06.01.01.L03", mid_year) == ["Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set"]
    assert expected_slots(SPECS["P06.01.01.L03"], mid_year)[0].months == ("2024-03",)
    assert expected_slots(SPECS["P10.01.L01"], mid_year)[0].key == "2024-09/peso"
    # An interruption: July–August are not needed.
    leave = ctx_for(("2024-01-01", "2024-06-30"), ("2024-09-01", "2024-12-31"))
    assert "Jul" not in labels("P04.01.L05", leave)
    assert len(labels("P04.01.L05", leave)) == 10
    assert labels("P01.01.L01", leave) == ["Dez"]
    # Across two calendar years.
    two = ctx_for(("2023-07-01", "2024-06-30"))
    assert labels("P01.01.L01", two) == ["Jun 2024"]
    assert labels("P05.R01", two) == ["2023", "2024"]
    assert labels("P06.01.01.L03", two)[::11] == ["Jul 2023", "Jun 2024"]


def test_months_outside_or_inside_an_interruption(
    synthetic_fixtures: dict[str, mf.Fixture],
) -> None:
    """V04: outside the whole project → 🔴; inside an interruption → 🟠 (not needed)."""
    leave = ctx_for(("2024-01-01", "2024-06-30"), ("2024-09-01", "2024-12-31"))
    july = read_mimuf_file(synthetic_fixtures["valid/P04.01.L05/2024-07"].path)
    issues = check_file(july, SPECS["P04.01.L05"], leave, "julho.xls").issues
    assert [(i.check_id, i.severity) for i in issues] == [("V04", Status.WARNING)]
    assert "interrupção" in issues[0].message
    short = ctx_for(("2024-01-01", "2024-06-30"))
    issues = check_file(july, SPECS["P04.01.L05"], short, "julho.xls").issues
    assert [(i.check_id, i.severity) for i in issues] == [("V04", Status.ERROR)]
    assert "fora do período do projeto (01/01/2024–30/06/2024)" in issues[0].message


def test_project_ctx_name_matching() -> None:
    ctx = ProjectCtx(unit="USF São João", doctor="ANA SOUSA: M 01234", periods=(Period.year(2024),))
    assert ctx.same_unit("usf sao  joão")
    assert not ctx.same_unit("USF São Jorge")
    assert ctx.is_project_doctor("Ana Sousa")
    assert ctx.is_project_doctor("ANA SOUSA: M 01234")
    assert not ctx.is_project_doctor("RUI SOUSA: M 01234")
    # doctor pages: any orientador counts too; S05 only looks at the main one
    ctx = ProjectCtx(unit="USF São João", doctor="", periods=(Period.year(2024),),
                     orientadores=("ANA SOUSA: M 01234", "RUI SOUSA: M 05678"),
                     other_units=("UCSP Norte",))  # fmt: skip
    assert ctx.is_project_doctor("Rui Sousa")
    assert ctx.is_orientador("Ana Sousa")
    assert not ctx.is_orientador("Rui Sousa")
    assert ctx.same_unit("ucsp norte")
    assert ctx.unit_of("UCSP  NORTE") == "UCSP Norte"
    assert ctx.for_unit("UCSP Norte").units == ("UCSP Norte",)
    with pytest.raises(ValueError, match="no máximo 2 anos"):
        ProjectCtx(unit="x", doctor="", periods=(Period(date(2022, 1, 1), date(2024, 12, 31)),))


def test_every_message_template_renders() -> None:
    for key, (message, hint) in M.TEMPLATES.items():
        fields = {
            f
            for text in (message, hint or "")
            for _, f, _, _ in string.Formatter().parse(text)
            if f
        }
        values = dict.fromkeys(fields, "x")
        rendered, rendered_hint = M.text(key, **values)
        assert "{" not in rendered, key
        assert rendered_hint is None or "{" not in rendered_hint, key


def test_status_ordering_and_issue_severity() -> None:
    assert worst([Status.VALID, Status.WARNING, Status.PENDING]) is Status.WARNING
    assert worst([], Status.PENDING) is Status.PENDING
    with pytest.raises(ValueError, match="warning or an error"):
        Issue("V00", Status.VALID, "x")


def test_column_letters() -> None:
    assert [column_letter(i) for i in (0, 1, 25, 26, 27, 51, 52)] == [
        "A", "B", "Z", "AA", "AB", "AZ", "BA",
    ]  # fmt: skip
    assert M.month_label("2024-07") == "Jul 2024"
    assert M.listing([str(i) for i in range(20)], limit=3) == "0, 1, 2, … (+17)"


def test_columns_in_another_order(broken_scenarios: dict[str, Scenario]) -> None:
    """V07 checks the columns by title: moved columns bind by name, and a moved column marked
    ``drop`` (Morada) is still never kept."""
    sc = broken_scenarios["V07_reordered_columns"]
    raw = read_mimuf_file(next(p for p in sc.files if p.name == sc.mutated))
    bound = check_file(raw, SPECS["P01.01.L03"], CTX, "x").bound
    assert bound.mismatches == ()
    assert {"Sexo", "Morada", "Nome"} <= set(bound.moved)
    assert bound.positions["Sexo"] == 1
    assert bound.data["Sexo"].drop_nulls().is_in(["F", "M"]).all()
    assert "Morada" not in bound.data.columns
    values = {v for col in raw.rows.columns if col != "_row" for v in raw.rows[col].drop_nulls()}
    assert not any(str(v).startswith("Rua Sintética") for v in values)


def test_metadata_completeness_on_the_real_damaged_title(
    header_example_files: dict[str, Path],
) -> None:
    """V13: the real P01.01.L03 example has a damaged title cell; the rest is complete."""
    raw = read_mimuf_file(header_example_files["P01.01.L03"])
    issues = [i for i in check_file(raw, SPECS["P01.01.L03"], CTX, "x").issues
              if i.check_id == "V13"]  # fmt: skip
    assert [i.severity for i in issues] == [Status.WARNING]
    assert "1.01.L03." in issues[0].message
    assert issues[0].fix_hint is not None
    assert "P01.01.L03. Inscritos > Dados dos Utentes" in issues[0].fix_hint


@pytest.mark.parametrize(
    ("name", "code", "rule"),
    [
        ("V13_nurse_page", "P07.03.01.L01", "V13.pages_tolerated"),
        ("V06_nurse_value", "P01.01.L03", "V06.value_tolerated"),
    ],
)
def test_one_nurse_page_warns_but_never_blocks(
    tmp_path: Path, broken_scenarios: dict[str, Scenario], name: str, code: str, rule: str
) -> None:
    """Enfermeiro de Família: ENF (not Total): 🟠, but phase 02 can be left without
    «Continuar mesmo assim» (Diogo, 2026-12-29); the button still accepts it, and a different
    file asks again (2027-01-02)."""
    info = ProjectInfo(unit=mf.UNIT, doctor=mf.PROJECT_DOCTOR, orientadores=mf.ORIENTADORES,
                       periods=(Period.year(mf.YEAR),))  # fmt: skip
    project = Project.create(tmp_path / "p", info)
    project.import_paths(list(broken_scenarios[name].files))
    state = project.report_state(code)
    assert state.status is Status.WARNING
    (issue,) = state.issues
    assert issue.rule == rule
    assert issue.notice
    assert not issue.blocks
    assert "Os dados podem estar restringidos." in issue.message
    assert (issue.fix_hint or "").startswith("Em geral, um só enfermeiro acompanha a lista")
    assert "«Continuar mesmo assim» aceita-o." in (issue.fix_hint or "")
    assert not state.needs_ack
    assert state.passes
    assert not state.acknowledged
    assert state.acknowledgeable == (issue,)
    project.acknowledge(code)
    accepted = project.report_state(code)
    assert accepted.acknowledged
    assert accepted.passes
    # another nurse in a re-exported file: a new notice, to accept again
    (file,) = [f for f in project.files(code) if f.status is Status.WARNING]
    (src,) = [p for p in broken_scenarios[name].files if p.name == file.original_name]
    other = set_page(src, tmp_path / f"outro_{src.name}", "Enfermeiro de Família", "OUTRO")
    project.remove_file(file.file_id)
    project.import_paths([other])
    again = project.report_state(code)
    assert "OUTRO" in again.issues[0].message
    assert not again.acknowledged
    assert again.passes  # still never blocks
