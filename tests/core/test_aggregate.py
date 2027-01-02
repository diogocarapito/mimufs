"""Phase 03 Agregação: patients, event and aggregate tables, J01–J04, export (TECH_SPECS §8)."""

from __future__ import annotations

import os
import random
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import openpyxl
import polars as pl
import pytest

from mimufs.core import aggregate as A
from mimufs.core.dictionaries import slug
from mimufs.core.period import Period
from mimufs.core.project import Project, ProjectInfo
from mimufs.core.specs.loader import mimuf_specs
from mimufs.core.validation import messages as M
from mimufs.core.validation.result import Status
from tests.fixtures import make_fixtures as mf

INFO = ProjectInfo(
    unit=mf.UNIT,
    doctor=mf.PROJECT_DOCTOR,
    orientadores=mf.ORIENTADORES,
    periods=(Period.year(mf.YEAR),),
)
POPULATION = mf.make_population()
LATE, EARLY = date(mf.YEAR, 12, 31), date(mf.YEAR - 30, 1, 1)  # after / before every fixture day


def sns_key(p: mf.Patient) -> str:
    return f"SNS:{p.sns}"


def write_report(folder: Path, name: str, code: str, fill: mf.SlotFill,
                 records: Sequence[dict[str, object]],
                 templates: dict[str, list[list[object]]]) -> Path:  # fmt: skip
    """A MIM@UF-style file with the real metadata block and exactly these rows."""
    spec = mimuf_specs()[code]
    meta = mf.fill_template(templates[code], spec, fill, POPULATION)
    rows = []
    for record in records:
        row: list[object] = [None] * spec.header.width
        for col in spec.header.columns:
            if col.name in record:
                row[col.at] = record[col.name]
        rows.append(row)
    return mf.write_rows(folder / f"{name}.xls", meta + rows)


def result_row(p: mf.Patient, day: date, value: str, code: str) -> dict[str, object]:
    date_col, value_col = (
        ("Data Último MCDT", "Resultado Último MCDT")
        if code == "P07.03.01.L01"
        else ("Data Último Registo", "Resultado Último Registo")
    )
    return {"NOP": p.nop, "Utente": p.sns, "Nome": p.name, "Sexo": p.sex, "Idade": 50,
            "Médico Familia": p.doctor, date_col: day, value_col: value}  # fmt: skip


# ------------------------------------------------------------------------- the full project


class Built:
    def __init__(self, project: Project, gate: tuple[bool, list[str]], result: A.BuildResult,
                 extra: dict[str, mf.Patient]) -> None:  # fmt: skip
        self.project = project
        self.gate = gate
        self.result = result
        self.extra = extra  # role -> patient of the extra files

    def table(self, name: str) -> pl.DataFrame:
        return A.table_frame(self.project, name)


@pytest.fixture(scope="module")
def built(
    tmp_path_factory: pytest.TempPathFactory,
    synthetic_fixtures: dict[str, mf.Fixture],
    header_example_rows: dict[str, list[list[object]]],
) -> Built:
    """Every valid file + the SClínico CSV, then a second total-cholesterol code and a second
    weight month (both fill the same slot as the valid files), then the build."""
    folder = tmp_path_factory.mktemp("aggregate")
    project = Project.create(folder / "projeto", INFO)
    paths = [f.path for f in synthetic_fixtures.values() if f.kind == "valid"]
    project.import_paths([*paths, synthetic_fixtures["sclinico/csv"].path])
    gate = A.can_build(project)

    def in_file(code: str, slot: str) -> list[mf.Patient]:
        (f,) = [f for f in project.files(code) if any(k.endswith(f"/{slot}") for k in f.slot_keys)]
        _labels, frame = project.file_table(f.file_id)
        ids = set(frame[frame.columns[1]].to_list())  # Utente
        return [p for p in POPULATION.patients if str(p.sns) in ids]

    chol = in_file("P07.03.01.L01", "colesterol_total")
    others = [p for p in POPULATION.patients if p.in_december and p not in chol]
    weight = in_file("P10.01.L01", "peso")
    extra = {"chol_late": chol[0], "chol_early": chol[1], "weight_late": weight[0],
             "weight_early": weight[1]}  # fmt: skip
    records = [result_row(chol[0], LATE, "999", "P07.03.01.L01"),
               result_row(chol[1], EARLY, "1", "P07.03.01.L01")]  # fmt: skip
    if others:
        extra["chol_only_second"] = others[0]
        records.append(result_row(others[0], date(mf.YEAR, 7, 1), "201", "P07.03.01.L01"))
    second_chol = write_report(
        folder, "colesterol_650410", "P07.03.01.L01",
        mf.SlotFill("colesterol_total", (12,), month=12, filter_value="650410:COLESTEROL TOTAL"),
        records, header_example_rows,
    )  # fmt: skip
    june_weight = write_report(
        folder, "peso_junho", "P10.01.L01",
        mf.SlotFill("peso", (6,), month=6, filter_value="Peso(Kg)"),
        [result_row(weight[0], LATE, "77,7", "P10.01.L01"),
         result_row(weight[1], EARLY, "1,0", "P10.01.L01")],
        header_example_rows,
    )  # fmt: skip
    project.import_paths([second_chol, june_weight])
    seen: list[float] = []
    result = A.build_dataset(project, progress=lambda f, _m: seen.append(f))
    assert seen[-1] == 1.0
    assert seen == sorted(seen)
    return Built(project, gate, result, extra)


def test_the_gate_opens_on_the_complete_valid_set(built: Built) -> None:
    assert built.gate == (True, [])


def test_the_gate_names_the_missing_reports(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "vazio", INFO)
    ok, reasons = A.can_build(project)
    assert not ok
    assert any(r.startswith("P01.01.L01 · ") and "ainda não foi importado" in r for r in reasons)
    assert not any("P01.01.L06" in r for r in reasons)  # optional: never blocks


def test_every_table_is_built(built: Built) -> None:
    names = [t.name for t in built.result.tables]
    assert names == [t.name for t in A.TABLES]
    assert names[0] == "patients"
    assert built.result.skipped == ()
    by_name = {t.name: t for t in built.result.tables}
    for name, summary in by_name.items():
        frame = built.table(name)
        assert (frame.height, frame.width) == (summary.n_rows, summary.n_cols), name
        if name != "ev_problems" or frame.height:
            assert summary.n_rows > 0, name  # the complete fixture set fills every table
    assert A.last_build(built.project) == built.result


def test_one_row_per_patient(built: Built) -> None:
    patients = built.table("patients")
    assert patients.height == patients[A.KEY].n_unique()
    assert set(patients[A.ANO].to_list()) == {mf.YEAR}
    population = {sns_key(p) for p in POPULATION.patients}
    assert set(patients[A.KEY].to_list()) <= population
    december = {sns_key(p) for p in POPULATION.patients if p.in_december}
    listed = set(patients.filter(pl.col("in_p01") == 1)[A.KEY].to_list())
    assert listed == december
    # names stay in the database (pii), from P01.01.L01
    row = patients.filter(pl.col(A.KEY) == sns_key(POPULATION.patients[0])).row(0, named=True)
    assert row["dem_nome"] == POPULATION.patients[0].name


def test_icpc_columns_only_for_codes_present(built: Built) -> None:
    patients = built.table("patients")
    registered = [p for p in POPULATION.patients if p.in_december]
    codes = {prob.code for p in registered for prob in p.problems}
    icpc = sorted(c for c in patients.columns if c.startswith("icpc_"))
    assert icpc == sorted(f"icpc_{c}" for c in codes)
    assert all(patients[c].dtype == pl.UInt8 for c in icpc)
    assert set(patients.select(pl.concat_list(icpc).explode()).to_series().unique()) <= {0, 1}
    by_key = {r[A.KEY]: r for r in patients.iter_rows(named=True)}
    for p in registered:
        have = {c.removeprefix("icpc_") for c in icpc if by_key[sns_key(p)][c] == 1}
        assert have == {prob.code for prob in p.problems}


def test_medication_cells_join_the_names_per_n3_group(built: Built) -> None:
    patients = built.table("patients")
    by_key = {r[A.KEY]: r for r in patients.iter_rows(named=True)}
    joined = 0
    for p in POPULATION.patients:
        groups: dict[str, set[str]] = {}
        for rx in p.prescriptions:
            med = POPULATION.medications[rx.medication]
            groups.setdefault(med.grupo, set()).add(med.label)
        for grupo, labels in groups.items():
            cell = by_key[sns_key(p)][f"med_n3_{slug(grupo)}"]
            assert cell == "; ".join(sorted(labels))
            joined += "; " in cell
    assert joined  # at least one patient has two medicines in a group
    med = [c for c in patients.columns if c.startswith("med_n3_")]
    assert all(patients[c].dtype == pl.Utf8 for c in med)


def _row(built: Built, role: str) -> dict[str, object]:
    patients = built.table("patients")
    return patients.filter(pl.col(A.KEY) == sns_key(built.extra[role])).row(0, named=True)


def test_latest_biometric_wins(built: Built) -> None:
    late = _row(built, "weight_late")
    assert (late["bio_peso"], late["bio_peso_data"]) == ("77,7", LATE)  # text as exported
    early = _row(built, "weight_early")
    assert early["bio_peso"] != "1,0"
    assert early["bio_peso_data"] > EARLY
    assert {f"bio_{s}" for s in ("peso", "altura", "pas", "pad", "dm_desde")} <= set(
        built.table("patients").columns
    )


def test_two_total_cholesterol_codes_merge_into_one_slot(built: Built) -> None:
    events = built.table("ev_mcdt").filter(pl.col("analise") == "colesterol_total")
    assert set(events["exame"].to_list()) == {"651029:Colesterol total, s/l",
                                              "650410:COLESTEROL TOTAL"}  # fmt: skip
    late = _row(built, "chol_late")
    assert (late["mcdt_colesterol_total"], late["mcdt_colesterol_total_data"]) == ("999", LATE)
    early = _row(built, "chol_early")
    first = events.filter(
        (pl.col(A.KEY) == sns_key(built.extra["chol_early"]))
        & pl.col("exame").str.starts_with("651029")
    ).row(0, named=True)
    assert (early["mcdt_colesterol_total"], early["mcdt_colesterol_total_data"]) == (
        first["resultado"], first["data"],
    )  # fmt: skip
    if "chol_only_second" in built.extra:
        only = _row(built, "chol_only_second")
        assert only["mcdt_colesterol_total"] == "201"


def test_aggregates(built: Built) -> None:
    unit = built.table("agg_unit_indicators")
    assert unit.height == 8
    assert set(unit["classificacao"].drop_nulls().to_list()) <= {"esperado", "aceitável", "fora"}
    assert unit["nome_dicionario"].null_count() == 0
    doctors = built.table("agg_doctor_indicators")
    assert set(doctors["mf_nome"].to_list()) == set(mf.DOCTORS)
    top = built.table("agg_top_problems")
    assert set(top["ambito"].to_list()) == {"unidade", "orientador"}
    assert top.filter(pl.col("ambito") == "orientador")["mf_nome"].unique().to_list() == [
        mf.PROJECT_DOCTOR
    ]
    families = built.table("agg_families")
    sizes = built.table("agg_family_sizes")
    assert sizes["n_familias"].sum() == families.height
    assert set(families.columns) == {"unidade", "local", "familia", "n_utentes"}
    new = built.table("agg_new_problems_by_icpc")
    assert new["n_utentes"].sum() >= 12  # every month has at least one new problem
    assert all(c == i[0] for c, i in zip(new["capitulo"], new["icpc"], strict=True))
    episodes = built.table("agg_episodes")
    assert episodes["qtd_consultas"].sum() > 0


def test_events(built: Built) -> None:
    new = built.table("ev_new_problems")
    assert set(new["mes"].to_list()) == {f"{mf.YEAR}-{m:02d}" for m in range(1, 13)}
    rx = built.table("ev_prescriptions")
    expected = sum(len(p.prescriptions) for p in POPULATION.patients)
    assert rx.height == expected
    assert rx["dia_prescricao"].dtype == pl.Date
    appointments = built.table("ev_appointments")
    assert appointments.height == built.project.files("SCLINICO.consultas")[0].n_rows
    patients = built.table("patients")
    assert patients["cons_n"].sum() == appointments.height
    assert "dem_nome" not in {c for name in ("ev_problems", "ev_prescriptions", "ev_mcdt")
                              for c in built.table(name).columns}  # fmt: skip


def test_data_dictionary_describes_every_column(built: Built) -> None:
    dictionary = built.table("data_dictionary")
    for t in A.TABLES:
        if t.name == "data_dictionary":
            continue
        documented = dictionary.filter(pl.col("tabela") == t.name)["coluna"].to_list()
        assert documented == built.table(t.name).columns, t.name
    patients = dictionary.filter(pl.col("tabela") == "patients")
    assert patients["descricao"].str.len_chars().min() > 0  # type: ignore[operator]
    assert set(built.result.column_groups) >= {"id", "dem", "icpc", "med", "bio", "mcdt"}
    assert sum(built.result.column_groups.values()) == built.table("patients").width
    assert all(0 <= v <= 100 for v in built.result.missing_pct.values())


def test_complete_set_join_diagnostics(built: Built) -> None:
    # patients who left the list still have new problems / prescriptions / appointments
    left = {sns_key(p) for p in POPULATION.patients if not p.in_december}
    patients = built.table("patients")
    outside = set(patients.filter(pl.col("in_p01") == 0)[A.KEY].to_list())
    assert outside
    assert outside <= left
    (j02,) = built.result.issues
    assert (j02.check_id, j02.severity, j02.rule) == ("J02", Status.WARNING, "J02.not_in_list")
    assert j02.message == M.text("J02.not_in_list", n=len(outside))[0]
    assert built.result.status is Status.WARNING
    assert built.project.issues(A.REPORT_CODE) == [j02]


def test_xlsx_export(built: Built) -> None:
    path = A.export_xlsx(built.project)
    assert path == built.project.exports_dir / A.EXPORT_NAME
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        assert wb.sheetnames == [t.title for t in A.TABLES]
        assert all(len(n) <= 31 for n in wb.sheetnames)
        header = next(wb["Utentes"].iter_rows(max_row=1, values_only=True))
        assert "dem_nome" not in header
        assert "icpc_T90" in header
        rows = sum(1 for _ in wb["Utentes"].iter_rows(values_only=True))
        assert rows == built.table("patients").height + 1
        terms = [r[0] for r in wb["Dicionário de dados"].iter_rows(min_row=2, values_only=True)]
        assert "dem_nome" not in terms
    finally:
        wb.close()
    named = A.export_xlsx(built.project, built.project.folder / "com_nomes.xlsx",
                          include_names=True)  # fmt: skip
    wb = openpyxl.load_workbook(named, read_only=True)
    try:
        header = next(wb["Utentes"].iter_rows(max_row=1, values_only=True))
        assert "dem_nome" in header
    finally:
        wb.close()


def test_csv_export(built: Built, tmp_path: Path) -> None:
    """One UTF-8 (BOM) CSV per table; names only when asked; other files left alone."""
    folder = A.export_csv(built.project)
    assert folder == built.project.exports_dir / A.CSV_FOLDER
    assert sorted(p.name for p in folder.iterdir()) == sorted(f"{t.name}.csv" for t in A.TABLES)
    raw = (folder / "patients.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # Excel reads the accents
    patients = pl.read_csv(folder / "patients.csv", infer_schema_length=0)
    assert "dem_nome" not in patients.columns
    assert "icpc_T90" in patients.columns
    assert patients.height == built.table("patients").height
    terms = pl.read_csv(folder / "data_dictionary.csv")["coluna"].to_list()
    assert "dem_nome" not in terms
    for table in A.TABLES:  # every table reads back with its rows and columns
        frame = pl.read_csv(folder / f"{table.name}.csv", infer_schema_length=0)
        dropped = int(table.name == "data_dictionary")  # the dem_nome row
        assert frame.height == built.table(table.name).height - dropped, table.name

    other = tmp_path / "mine"
    other.mkdir()
    (other / "notas.txt").write_text("fica")
    assert A.export_csv(built.project, other, include_names=True) == other
    assert (other / "notas.txt").read_text() == "fica"
    assert "dem_nome" in pl.read_csv(other / "patients.csv", infer_schema_length=0).columns
    assert not [p for p in other.iterdir() if p.name.startswith(".")]  # no temporary files


def test_csv_flattens_list_columns() -> None:
    frame = pl.DataFrame({"utente": ["1", "2"], "med": [["a", "b"], []]})
    assert A._flat(frame)["med"].to_list() == ["a; b", ""]


def test_sheet_names_split_long_tables() -> None:
    assert A._sheet_names("Prescrições", 10) == ["Prescrições"]
    names = A._sheet_names("Novos problemas por ICPC x", 3 * A.XLSX_MAX_ROWS)
    assert len(names) == 4
    assert all(len(n) <= 31 for n in names)


# ------------------------------------------------------------------- stale, cancel, partial


def test_stale_after_a_file_changes_and_cancel_keeps_the_previous_build(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    project = Project.create(tmp_path / "parcial", INFO)
    lists = ("P01.01.L01", "P01.01.L03")
    project.import_paths(
        [f.path for f in synthetic_fixtures.values() if f.kind == "valid" and f.code in lists]
    )
    assert A.last_build(project) is None
    first = A.build_dataset(project)
    assert not first.stale
    with pytest.raises(A.BuildCancelled):
        A.build_dataset(project, cancel=lambda: True)
    assert A.last_build(project) == first
    # reports not imported (or skipped): empty tables, never a crash
    project.set_skipped("P01.01.L06", True)
    tables = {t.name: t for t in first.tables}
    assert tables["agg_families"].n_rows == 0
    assert "ev_appointments" not in tables  # no Lista de consultas: not produced
    assert first.skipped == ("appointments",)
    assert tables["agg_unit_indicators"].n_rows == 0
    patients = A.table_frame(project, "patients")
    assert patients.height == sum(p.in_december for p in POPULATION.patients)
    assert not [c for c in patients.columns if c.startswith(("icpc_", "med_", "cons_"))]
    assert patients["dem_nacionalidade"].null_count() == 0  # P01.01.L03 joined
    assert {"bio_peso", "mcdt_hba1c_data"} <= set(patients.columns)  # required slots, empty
    project.remove_file(project.files("P01.01.L03")[0].file_id)
    stale = A.last_build(project)
    assert stale is not None
    assert stale.stale
    assert A.table_frame(project, "patients", limit=3).height == 3
    with pytest.raises(KeyError):
        A.table_frame(project, "files")


def test_without_the_appointments_list_the_rest_is_built(
    tmp_path: Path, synthetic_fixtures: dict[str, mf.Fixture]
) -> None:
    """No Lista de consultas: the gate opens, every patient is in the dataset, the Consultas
    table and cons_* are not produced and the dictionary says why; adding it later rebuilds."""
    project = Project.create(tmp_path / "sem_consultas", INFO)
    project.import_paths([f.path for f in synthetic_fixtures.values() if f.kind == "valid"])
    assert not A.has_appointments(project)
    assert A.can_build(project) == (True, [])  # the list is optional
    result = A.build_dataset(project)
    assert result.skipped == ("appointments",)
    assert "ev_appointments" not in [t.name for t in result.tables]
    assert A.last_build(project) == result
    patients = A.table_frame(project, "patients")
    assert patients.height > 0
    assert not [c for c in patients.columns if c.startswith("cons_")]
    dictionary = A.table_frame(project, "data_dictionary")
    note = dictionary.filter(pl.col("tabela") == "ev_appointments")["descricao"].to_list()
    assert note == [A.NO_APPOINTMENTS_NOTE]
    wb = openpyxl.load_workbook(A.export_xlsx(project), read_only=True)
    try:
        assert "Consultas" not in wb.sheetnames
        texts = [r[-1] for r in wb["Dicionário de dados"].iter_rows(values_only=True)]
        assert A.NO_APPOINTMENTS_NOTE in texts
    finally:
        wb.close()
    assert not (A.export_csv(project) / "ev_appointments.csv").exists()

    project.import_paths([synthetic_fixtures["sclinico/csv"].path])
    stale = A.last_build(project)
    assert stale is not None
    assert stale.stale
    again = A.build_dataset(project)
    assert again.skipped == ()
    assert A.table_frame(project, "ev_appointments").height > 0
    assert "cons_n" in A.table_frame(project, "patients").columns


# --------------------------------------------------------------------------- J01–J04


def test_join_diagnostics(
    tmp_path: Path, header_example_rows: dict[str, list[list[object]]]
) -> None:
    def person(n: int, sns: str | None, nop: str | None) -> dict[str, object]:
        return {"NOP": nop, "Utente": sns, "Nome": f"Utente {n:04d}", "Sexo": "F", "Idade": 40,
                "Data Nascimento": date(1984, 1, n), "Médico Familia": mf.PROJECT_DOCTOR,
                "Freguesia Habitação": "Freguesia Norte"}  # fmt: skip

    l01 = write_report(tmp_path, "lista", "P01.01.L01",
                       mf.SlotFill(f"{mf.YEAR}-12", (12,), month=12), [
                           person(1, "900000001", "4000001"),
                           person(1, "900000001", "4000001"),  # J03: twice on the list
                           person(2, None, "4000002"),  # J01: NOP, resolved by P10.01.L01
                           person(3, None, "4000003"),  # J01 + J04: never resolved
                       ], header_example_rows)  # fmt: skip
    weight = {"Data Último Registo": date(mf.YEAR, 5, 2), "Resultado Último Registo": "70"}
    p10 = write_report(tmp_path, "peso", "P10.01.L01",
                       mf.SlotFill("peso", (12,), month=12, filter_value="Peso(Kg)"), [
                           person(2, "900000002", "4000002") | weight,
                           person(4, "900000004", "4000004") | weight,  # J02: not on the list
                           person(5, None, None) | weight,  # J01.no_id: no ID at all
                       ], header_example_rows)  # fmt: skip
    project = Project.create(tmp_path / "juncao", INFO)
    project.import_paths([l01, p10])
    result = A.build_dataset(project)
    got = {i.rule: i for i in result.issues}
    assert {(i.check_id, i.severity) for i in result.issues} == {
        ("J01", Status.WARNING), ("J02", Status.WARNING), ("J03", Status.ERROR),
        ("J04", Status.WARNING),
    }  # fmt: skip
    assert set(got) == {"J01.nop_fallback", "J01.no_id", "J02.not_in_list", "J03.duplicates",
                        "J04.unresolved_nop"}  # fmt: skip
    assert got["J01.nop_fallback"].message == M.text("J01.nop_fallback", n=2, resolved=1)[0]
    assert got["J01.no_id"].message == M.text("J01.no_id", n=1)[0]
    assert got["J02.not_in_list"].message == M.text("J02.not_in_list", n=1)[0]
    assert got["J03.duplicates"].message == M.text("J03.duplicates", n=1)[0]
    assert got["J04.unresolved_nop"].message == M.text("J04.unresolved_nop", n=1)[0]
    assert all(i.fix_hint for i in result.issues)
    for issue in result.issues:  # counts only: no IDs or names in messages
        assert not any(s in issue.message for s in ("900000", "400000", "Utente 0"))
    assert result.status is Status.ERROR
    patients = A.table_frame(project, "patients")
    assert sorted(patients[A.KEY].to_list()) == [
        "NOP:4000003", "SNS:900000001", "SNS:900000002", "SNS:900000004",
    ]  # fmt: skip
    resolved = patients.filter(pl.col(A.KEY) == "SNS:900000002").row(0, named=True)
    assert (resolved["in_p01"], resolved["bio_peso"]) == (1, "70")
    again = A.last_build(project)
    assert again is not None
    assert {i.rule for i in again.issues} == set(got)
    assert again.status is Status.ERROR


# ------------------------------------------------------------------------- pure helpers


def test_slug() -> None:
    assert slug("Modificadores do eixo renina-angiotensina") == (
        "modificadores_do_eixo_renina_angiotensina"
    )
    assert slug("Antagonista de canais cálcio") == "antagonista_de_canais_calcio"
    assert slug("—") == "sem_nome"


def test_crosswalk_leaves_ambiguous_nops_unresolved() -> None:
    frame = A.with_ids(pl.DataFrame({
        "Utente": ["900000001", None, "900000002", "900000003", None, "12"],
        "NOP": ["1", "1", "2", "2", "2", "3"],
    }))  # fmt: skip
    keys = A.with_key(frame, A.crosswalk([frame]))[A.KEY].to_list()
    assert keys == ["SNS:900000001", "SNS:900000001", "SNS:900000002", "SNS:900000003",
                    "NOP:2", "NOP:3"]  # fmt: skip


def test_latest_wide_prefers_the_most_recent_date() -> None:
    ev = pl.DataFrame(
        {
            A.KEY: ["SNS:1", "SNS:1", "SNS:1", "SNS:2"],
            A.ANO: [2024, 2024, 2024, 2024],
            "tipo": ["peso", "peso", "peso", "altura"],
            "data": [date(2024, 3, 1), date(2024, 9, 1), None, None],
            "resultado": ["70", "72,5", "99", "170"],
            "mes": ["2024-12", "2024-06", "2024-12", "2024-12"],
            "file_id": [1, 2, 3, 4],
        },
        schema_overrides={A.ANO: pl.Int32},
    )
    wide = A.latest_wide(ev, "tipo", "bio", ["peso", "pas"]).sort(A.KEY)
    assert wide.columns == [A.KEY, A.ANO, "bio_peso", "bio_peso_data", "bio_pas", "bio_pas_data",
                            "bio_altura", "bio_altura_data"]  # fmt: skip
    one, two = wide.iter_rows(named=True)
    assert (one["bio_peso"], one["bio_peso_data"]) == ("72,5", date(2024, 9, 1))
    assert one["bio_pas"] is None
    assert (two["bio_altura"], two["bio_altura_data"]) == ("170", None)


# -------------------------------------------------------------------------------- performance


@pytest.mark.skipif(not os.environ.get("MIMUFS_PERF"), reason="slow: set MIMUFS_PERF=1")
def test_30k_patients_by_800_columns_in_under_30_s() -> None:
    """TECH_SPECS §8 target: the wide table for 30k patients × ~800 columns in < 30 s."""
    rng = random.Random(1)
    n = 30_000
    keys = [f"SNS:{900_000_000 + i}" for i in range(n)]
    codes = [f"{ch}{k:02d}" for ch in "ABDFHKLNPRSTUWXYZ" for k in range(1, 42)][:700]
    groups = [f"Grupo N3 {g}" for g in range(80)]
    meds = [f"MEDICAMENTO {m} 10 mg" for m in range(300)]

    def ev(rows: list[tuple[object, ...]], schema: dict[str, pl.DataType]) -> pl.DataFrame:
        return pl.DataFrame(rows, schema=schema, orient="row")

    problems = ev([(k, 2024, c) for k in keys for c in rng.sample(codes, 5)],
                  {A.KEY: pl.Utf8, A.ANO: pl.Int32, "icpc": pl.Utf8})  # fmt: skip
    rx = ev([(k, 2024, rng.choice(meds), rng.choice(groups)) for k in keys for _ in range(8)],
            {A.KEY: pl.Utf8, A.ANO: pl.Int32, "medicamento": pl.Utf8,
             "grupo_n3": pl.Utf8})  # fmt: skip

    def results(slot_col: str, slots: Sequence[str]) -> pl.DataFrame:
        return ev([(k, 2024, s, date(2024, rng.randint(1, 12), 1), "1,0", "2024-12", 1)
                   for k in keys for s in slots],
                  {A.KEY: pl.Utf8, A.ANO: pl.Int32, slot_col: pl.Utf8, "data": pl.Date,
                   "resultado": pl.Utf8, "mes": pl.Utf8, "file_id": pl.Int64})  # fmt: skip

    bio_slots = ("peso", "altura", "pas", "pad", "dm_desde")
    mcdt_slots = ("colesterol_total", "hdl", "trigliceridos", "ldl", "hba1c", "creatinina",
                  "albuminuria")  # fmt: skip
    l01_stage = pl.DataFrame({A.KEY: keys}).with_columns(
        pl.lit(2024, pl.Int32).alias("_ano"), pl.lit("USF", pl.Utf8).alias("_unidade"),
        *[pl.lit(None, pl.Utf8).alias(c) for c in ("_nop", "Nome", "Sexo", "Idade",
          "Data Nascimento", "Freguesia Habitação", "Médico Familia")],
    )  # fmt: skip
    l03_cols = ("_nop", "Nome", "Sexo", "Idade", "Data Nascimento", "Freguesia Habitação",
                "Médico Familia", "_page_Médico Familia", "Tipo de inscrição atual",
                "Motivo Isenção Tx. Moderadora", "_page_Motivo Isenção Tx. Moderadora",
                "País de Nacionalidade", "Habilitacao Literaria", "Profissao",
                "_unidade")  # fmt: skip
    l03_stage = pl.DataFrame(schema={A.KEY: pl.Utf8, "_ano": pl.Int32}
                             | dict.fromkeys(l03_cols, pl.Utf8))  # fmt: skip
    risk_stage = pl.DataFrame(schema={A.KEY: pl.Utf8, "_ano": pl.Int32, "Mês": pl.Utf8,
                                      "Tipo Risco": pl.Utf8, "Risco": pl.Utf8})  # fmt: skip
    empty = pl.DataFrame(schema={A.KEY: pl.Utf8, A.ANO: pl.Int32, "data": pl.Date})
    start = time.perf_counter()
    l01, _ = A._l01_part(l01_stage)
    inputs = A.PatientInputs(
        l01=l01, l03=A._l03_part(l03_stage), risk=A._risk_part(risk_stage, [2024]),
        problems=problems, new_problems=empty, prescriptions=rx,
        mcdt=results("analise", mcdt_slots), biometrics=results("tipo", bio_slots),
        appointments=empty, mcdt_slots=mcdt_slots, bio_slots=bio_slots,
        has_new_problems=False, has_appointments=False, icpc_names={},
    )  # fmt: skip
    patients, _docs = A.patients_table(inputs)
    elapsed = time.perf_counter() - start
    assert patients.height == n
    assert patients.width >= 800
    assert elapsed < 30, f"{elapsed:.1f} s"
