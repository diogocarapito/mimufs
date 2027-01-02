"""Phase 03 Agregação: the patient dataset, event tables and aggregates (TECH_SPECS §8).

Every imported file is read back from its ``raw_<report>`` table and named after its spec
(``bind_columns``), so columns are found by title whatever their position. Each row gets a
``patient_key`` (TECH_SPECS §5.3: ``SNS:<utente>``, else ``NOP:<nop>``, with a NOP → SNS
crosswalk from rows that carry both) and an ``ano`` (the project year of its file, or of its own
date when it has one). Then, with Polars only (no per-patient Python loops):

* **patients**: one row per (patient_key, ano): ``dem_*``/``mf_nome``/``in_p01`` (P01.01.L01,
  P01.01.L03), ``risco_*`` (P05.01.L02), ``novos_n`` (P04.01.L05), ``cons_*`` (SClínico),
  ``bio_<slot>``/``_data`` (P10.01.L01), ``mcdt_<slot>``/``_data`` (P07.03.01.L01), ``icpc_<CODE>``
  (P04.01.L01, 1/0, only codes some patient has) and ``med_n3_<grupo>`` (P06.01.01.L03: the
  medicines prescribed in that N3 group, ``; ``-joined);
* **event tables** ``ev_*`` (long) and **aggregates** ``agg_*`` (unit-level reports);
* the **data dictionary** (one row per column of every table);
* join diagnostics J01–J04 in ``issues`` (report code ``AGG``; counts only).

Results are stored as exported text (cleaning and typing are phase 04); dates are DATE. The
build replaces every table in one transaction, so a cancelled or failed build leaves the
previous one intact. Nothing here logs patient IDs, names or values (CLAUDE.md rule 2).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import polars as pl
import xlsxwriter  # type: ignore[import-untyped]

from mimufs.core.dictionaries import Dictionaries, slug
from mimufs.core.project import Project
from mimufs.core.readers.mimuf_header import bind_columns, is_total
from mimufs.core.specs.models import MimufReportSpec, SclinicoReportSpec, ValuesSlots
from mimufs.core.validation import messages as M
from mimufs.core.validation.result import Issue, Status, worst
from mimufs.core.validation.slots import unqualify

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]  # fraction 0..1, PT-PT message
CancelFn = Callable[[], bool]

#: report code of the join diagnostics in ``issues``
REPORT_CODE = "AGG"
EXPORT_NAME = "agregacao.xlsx"
CSV_FOLDER = "agregacao_csv"  # export_csv: one <table>.csv per table
KEY = "patient_key"
ANO = "ano"
#: personal data: kept in the project database, left out of exports unless asked for
PII_COLUMNS = frozenset({"dem_nome"})
XLSX_MAX_ROWS = 1_048_576

L01, L03, L06 = "P01.01.L01", "P01.01.L03", "P01.01.L06"
R01, R03 = "P02.01.R01", "P02.01.R03"
PROBLEMS, NEW_PROBLEMS, TOP = "P04.01.L01", "P04.01.L05", "P04.R06"
RISK, EPISODES = "P05.01.L02", "P05.R01"
PRESCRIPTIONS, MCDT, BIOMETRICS = "P06.01.01.L03", "P07.03.01.L01", "P10.01.L01"
SCLINICO = "SCLINICO.consultas"
#: what the dataset leaves out without a Lista de consultas (the data dictionary and the export
#: say so; the GUI has its own PT-PT note)
NO_APPOINTMENTS_NOTE = (
    "Não produzida: o projeto não tem a Lista de consultas (SClínico). O dataset inclui todos "
    "os utentes, mas não as consultas nem o nº e a data da última consulta por utente "
    "(cons_n, cons_ultima_data)."
)

_META_KEYS = ("dataset_built_at", "dataset_digest", "dataset_tables", "dataset_column_groups",
              "dataset_missing_pct", "dataset_skipped")  # fmt: skip


# ------------------------------------------------------------------------------ public types


@dataclass(frozen=True)
class TableSummary:
    name: str  # DuckDB table name, e.g. "patients"
    title: str  # PT-PT label, e.g. "Utentes"
    kind: str  # "patients" | "event" | "aggregate" | "dictionary"
    n_rows: int
    n_cols: int


@dataclass(frozen=True)
class BuildResult:
    built_at: datetime
    tables: tuple[TableSummary, ...]
    column_groups: dict[str, int]  # prefix ("dem", "icpc", "med", …) -> n columns in patients
    missing_pct: dict[str, float]  # prefix -> % missing cells in patients
    issues: tuple[Issue, ...]  # J01–J04
    status: Status  # worst of issues, VALID if none
    stale: bool  # True when files changed since this build
    #: outputs not produced for want of their source: "appointments" with no Lista de
    #: consultas (the Consultas table and cons_n / cons_ultima_data; Diogo, 2027-01-02)
    skipped: tuple[str, ...] = ()


class BuildCancelled(Exception):
    """The user cancelled the build; the previous dataset (if any) is unchanged."""


@dataclass(frozen=True)
class _TableDef:
    name: str
    title: str  # PT-PT; also the sheet name in the export (≤ 31 characters)
    kind: str
    source: str  # report code(s) for the data dictionary


TABLES: tuple[_TableDef, ...] = (
    _TableDef("patients", "Utentes", "patients", ""),
    _TableDef("ev_problems", "Problemas", "event", PROBLEMS),
    _TableDef("ev_new_problems", "Novos problemas", "event", NEW_PROBLEMS),
    _TableDef("ev_prescriptions", "Prescrições", "event", PRESCRIPTIONS),
    _TableDef("ev_mcdt", "Análises (MCDT)", "event", MCDT),
    _TableDef("ev_biometrics", "Biometria", "event", BIOMETRICS),
    _TableDef("ev_appointments", "Consultas", "event", SCLINICO),
    _TableDef("agg_unit_indicators", "Indicadores da unidade", "aggregate", R01),
    _TableDef("agg_doctor_indicators", "Indicadores por médico", "aggregate", R03),
    _TableDef("agg_top_problems", "Top problemas", "aggregate", TOP),
    _TableDef("agg_families", "Famílias", "aggregate", L06),
    _TableDef("agg_family_sizes", "Famílias por dimensão", "aggregate", L06),
    _TableDef("agg_new_problems_by_icpc", "Novos problemas por ICPC", "aggregate", NEW_PROBLEMS),
    _TableDef("agg_episodes", "Episódios por ICPC", "aggregate", EPISODES),
    _TableDef("data_dictionary", "Dicionário de dados", "dictionary", ""),
)
_BY_NAME = {t.name: t for t in TABLES}


# ----------------------------------------------------------------------- expression helpers


def _text(column: str | pl.Expr) -> pl.Expr:
    """Trimmed text; blank → null."""
    expr = pl.col(column) if isinstance(column, str) else column
    stripped = expr.cast(pl.Utf8).str.strip_chars()
    return pl.when(stripped != "").then(stripped).otherwise(None)


def _clean_id(column: str) -> pl.Expr:
    """An ID as text: trimmed, a float's ``.0`` dropped (``"900000001.0"`` → ``"900000001"``)."""
    return _text(pl.col(column).cast(pl.Utf8).str.replace(r"\.0+$", ""))


def _date(column: str | pl.Expr) -> pl.Expr:
    """ISO (as the readers store dates) or day-first Portuguese dates → DATE; else null."""
    expr = _text(column).str.slice(0, 10)
    formats = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d.%m.%Y")
    return pl.coalesce([expr.str.strptime(pl.Date, f, strict=False) for f in formats])


def _num(column: str | pl.Expr) -> pl.Expr:
    """``6,5`` / ``6.5`` / ``1.234,5`` → float; else null."""
    s = _text(column).str.replace_all(r"\s", "")
    both = s.str.contains(",") & s.str.contains(r"\.")
    s = pl.when(both).then(s.str.replace_all(r"\.", "")).otherwise(s).str.replace(",", ".")
    return s.cast(pl.Float64, strict=False)


def _int(column: str | pl.Expr) -> pl.Expr:
    return _num(column).round(0).cast(pl.Int64, strict=False)


def _utf8(name: str) -> pl.Expr:
    return pl.lit(None, pl.Utf8).alias(name)


def _page_col(key: str) -> str:
    return f"_page_{key}"


# -------------------------------------------------------------------------------- staging


def _file_year(months: Sequence[str], years: Sequence[int]) -> int:
    """The project year a file belongs to: the latest project year among its months; a file
    of another year (a previous-year stand-in) goes to the nearest project year."""
    found = sorted({int(m[:4]) for m in months if m[:4].isdigit()})
    inside = [y for y in found if y in years]
    if inside:
        return inside[-1]
    if found:
        return min(years, key=lambda y: (abs(y - found[-1]), -y))
    return years[-1]


def _slot_id(keys: Sequence[str]) -> str | None:
    """``2024-12/altura@USF X`` → ``altura``; ``2024-12/unidade`` → ``unidade``."""
    if not keys:
        return None
    key = unqualify(keys[0])
    return key.split("/", 1)[1] if "/" in key else key


@dataclass(frozen=True)
class _Ctx:
    unit: str
    years: tuple[int, ...]
    dictionaries: Dictionaries


def _stage(project: Project, ctx: _Ctx, code: str, pages: Sequence[str] = ()) -> pl.DataFrame:
    """Every file of a report, columns named after its spec (all text, missing ones null),
    plus ``_file_id``, ``_unidade``, ``_slot``, ``_mes`` (the file's last month), ``_ano``,
    ``_valor_filtro`` (values slots) and ``_page_<key>`` (Páginas values other than Total)."""
    spec = project.specs.get(code)
    if not isinstance(spec, MimufReportSpec):
        return pl.DataFrame()
    names = [c.name for c in spec.header.columns if c.type != "ignore" and not c.drop]
    schema: dict[str, Any] = dict.fromkeys(names, pl.Utf8) | {
        "_file_id": pl.Int64, "_unidade": pl.Utf8, "_slot": pl.Utf8, "_mes": pl.Utf8,
        "_ano": pl.Int32, "_valor_filtro": pl.Utf8,
    } | {_page_col(p): pl.Utf8 for p in pages}  # fmt: skip
    values = spec.slots if isinstance(spec.slots, ValuesSlots) else None
    frames: list[pl.DataFrame] = []
    for f in project.files(code):
        raw = project.load_sheet(f.file_id)
        data = bind_columns(raw, spec).data
        slot = _slot_id(f.slot_keys)
        filter_value = None
        if values is not None:
            found = raw.effective(values.filter_key)
            filter_value = found[0] if found else None
            if slot is None and filter_value:  # an unrecognised value: the spec's best guess
                slot = next(iter(values.match(filter_value)), None)
        page_values = {p: raw.page(p) for p in pages}
        frames.append(data.select(
            *[pl.col(n).cast(pl.Utf8) if n in data.columns else _utf8(n) for n in names],
            pl.lit(f.file_id, pl.Int64).alias("_file_id"),
            pl.lit(f.unit or ctx.unit, pl.Utf8).alias("_unidade"),
            pl.lit(slot, pl.Utf8).alias("_slot"),
            pl.lit(max(f.months) if f.months else None, pl.Utf8).alias("_mes"),
            pl.lit(_file_year(f.months, ctx.years), pl.Int32).alias("_ano"),
            pl.lit(filter_value, pl.Utf8).alias("_valor_filtro"),
            *[pl.lit(None if v is None or is_total(v) else v, pl.Utf8).alias(_page_col(p))
              for p, v in page_values.items()],
        ))  # fmt: skip
    if not frames:
        return pl.DataFrame(schema=schema)
    return pl.concat(frames, how="vertical")


def has_appointments(project: Project) -> bool:
    """Has the project a Lista de consultas? Without it the build leaves out what needs it."""
    code = next((c for c, s in project.specs.items() if isinstance(s, SclinicoReportSpec)), None)
    return code is not None and bool(project.files(code))


def _stage_appointments(project: Project, ctx: _Ctx) -> pl.DataFrame:
    schema: dict[str, Any] = {
        "data": pl.Date, "hora": pl.Utf8, "tipo_consulta": pl.Utf8, "utente": pl.Utf8,
        "local": pl.Utf8, "meio_realizacao": pl.Utf8, "iniciativa": pl.Utf8,
        "forma_marcacao": pl.Utf8, "estado": pl.Utf8, "_file_id": pl.Int64, "_ano": pl.Int32,
    }  # fmt: skip
    code = next((c for c, s in project.specs.items() if isinstance(s, SclinicoReportSpec)), None)
    frames: list[pl.DataFrame] = []
    for f in project.files(code) if code else []:
        frame = project.load_appointments(f.file_id)
        frames.append(frame.select(
            *[(pl.col(n).cast(t) if n in frame.columns else pl.lit(None, t).alias(n))
              for n, t in schema.items() if not n.startswith("_")],
            pl.lit(f.file_id, pl.Int64).alias("_file_id"),
            pl.lit(_file_year(f.months, ctx.years), pl.Int32).alias("_ano"),
        ))  # fmt: skip
    if not frames:
        return pl.DataFrame(schema=schema)
    return pl.concat(frames, how="vertical")


# ----------------------------------------------------------------------------- patient key


def with_ids(frame: pl.DataFrame, sns: str = "Utente", nop: str | None = "NOP") -> pl.DataFrame:
    """Add ``_sns`` (a valid 9-digit SNS number, else null) and ``_nop`` (else null)."""
    sns_expr = _clean_id(sns)
    nop_expr = _clean_id(nop) if nop and nop in frame.columns else pl.lit(None, pl.Utf8)
    return frame.with_columns(
        pl.when(sns_expr.str.contains(r"^\d{9}$")).then(sns_expr).otherwise(None).alias("_sns"),
        nop_expr.alias("_nop"),
    )


def crosswalk(frames: Iterable[pl.DataFrame]) -> pl.DataFrame:
    """NOP → SNS, from rows that carry both; a NOP seen with two SNS numbers stays unresolved."""
    pairs = pl.concat(
        [f.select("_nop", "_sns").drop_nulls() for f in frames],
        how="vertical",
    ).unique()
    return (
        pairs.group_by("_nop")
        .agg(pl.col("_sns").first().alias("_sns_x"), pl.len().alias("_n"))
        .filter(pl.col("_n") == 1)
        .select("_nop", "_sns_x")
    )


def with_key(frame: pl.DataFrame, xwalk: pl.DataFrame) -> pl.DataFrame:
    """``patient_key``: ``SNS:`` + SNS, else the SNS the NOP resolves to, else ``NOP:`` + NOP."""
    joined = frame.join(xwalk, on="_nop", how="left")
    key = (
        pl.when(pl.col("_sns").is_not_null()).then(pl.lit("SNS:") + pl.col("_sns"))
        .when(pl.col("_sns_x").is_not_null()).then(pl.lit("SNS:") + pl.col("_sns_x"))
        .when(pl.col("_nop").is_not_null()).then(pl.lit("NOP:") + pl.col("_nop"))
        .otherwise(None)
    )  # fmt: skip
    return joined.with_columns(key.alias(KEY)).drop("_sns_x")


def _row_year(day: pl.Expr, years: Sequence[int]) -> pl.Expr:
    """The year of a dated row when it is a project year, else the file's year."""
    year = day.dt.year().cast(pl.Int32)
    return pl.when(year.is_in(list(years))).then(year).otherwise(pl.col("_ano")).alias(ANO)


# ------------------------------------------------------------------------------ event tables


def _ev_problems(stage: pl.DataFrame) -> pl.DataFrame:
    return (
        stage.filter(pl.col(KEY).is_not_null())
        .select(
            KEY,
            pl.col("_ano").alias(ANO),
            pl.col("_unidade").alias("unidade"),
            _text("ICPC").str.to_uppercase().alias("icpc"),
            _text("ICPC_Descricao").alias("icpc_descricao"),
            pl.col("_file_id").alias("file_id"),
        )
        .filter(pl.col("icpc").is_not_null())
        .unique(subset=[KEY, ANO, "icpc"], keep="first", maintain_order=True)  # batch overlaps
        .sort(KEY, ANO, "icpc")
    )


def _ev_new_problems(stage: pl.DataFrame) -> pl.DataFrame:
    return (
        stage.filter(pl.col(KEY).is_not_null())
        .select(
            KEY,
            pl.col("_ano").alias(ANO),
            pl.col("_unidade").alias("unidade"),
            pl.col("_mes").alias("mes"),
            _text("ICPC").str.to_uppercase().alias("icpc"),
            _text("ICPC_Descricao").alias("icpc_descricao"),
            _int("Nº Novos Ut").alias("n_novos"),
            pl.col("_file_id").alias("file_id"),
        )
        .filter(pl.col("icpc").is_not_null())
        .unique(subset=[KEY, "mes", "icpc"], keep="first", maintain_order=True)
        .sort(KEY, "mes", "icpc")
    )


def _ev_prescriptions(stage: pl.DataFrame, years: Sequence[int]) -> pl.DataFrame:
    day = _date("Dia Prescrição")
    frame = stage.filter(pl.col(KEY).is_not_null()).select(
        KEY,
        _row_year(day, years),
        pl.col("_unidade").alias("unidade"),
        day.alias("dia_prescricao"),
        _text("Medicamento/CNPEM").alias("medicamento"),
        _text("Embalagem/CNPEM").alias("embalagem"),
        _text("Grupo Farmoterapeutico N2/CNPEM").alias("grupo_n2"),
        _text("Grupo Farmoterapeutico N3/CNPEM").alias("grupo_n3"),
        _text("Grupo Farmoterapeutico N4/CNPEM").alias("grupo_n4"),
        _text("Grupo Farmoterapeutico N5/CNPEM").alias("grupo_n5"),
        pl.coalesce(_text("Médico"), pl.col(_page_col("Médico"))).alias("prescritor"),
        _text("Médico_2").alias("prescritor_codigo"),
        _int("Nº Receitas Prescritas").alias("n_receitas"),
        _int("Nº Embalagens Prescritas").alias("n_embalagens"),
        pl.col("_file_id").alias("file_id"),
    )
    # the same row in two files (a month and a quarter that overlap) counts once
    content = [c for c in frame.columns if c != "file_id"]
    return frame.unique(subset=content, keep="first", maintain_order=True).sort(
        KEY, "dia_prescricao", "medicamento", nulls_last=True
    )


def _ev_results(stage: pl.DataFrame, years: Sequence[int], *, kind: str) -> pl.DataFrame:
    """P07.03.01.L01 (``kind="mcdt"``) or P10.01.L01 (``"bio"``): one row per result."""
    date_col, value_col, slot_name, value_name = (
        ("Data Último MCDT", "Resultado Último MCDT", "analise", "exame")
        if kind == "mcdt"
        else ("Data Último Registo", "Resultado Último Registo", "tipo", "tipo_dado")
    )
    day = _date(date_col)
    extra = [] if kind == "mcdt" else [_text("Método Contracetivo").alias("metodo_contracetivo")]
    frame = stage.filter(pl.col(KEY).is_not_null()).select(
        KEY,
        _row_year(day, years),
        pl.col("_unidade").alias("unidade"),
        pl.col("_slot").alias(slot_name),
        pl.col("_valor_filtro").alias(value_name),
        day.alias("data"),
        _text(value_col).alias("resultado"),  # as exported (typed in phase 04)
        *extra,
        _text("Médico Familia").alias("mf_nome"),
        pl.col("_mes").alias("mes"),
        pl.col("_file_id").alias("file_id"),
    )
    content = [c for c in frame.columns if c not in ("file_id", "mes")]
    return frame.unique(subset=content, keep="first", maintain_order=True).sort(
        KEY, slot_name, "data", nulls_last=True
    )


def _ev_appointments(stage: pl.DataFrame, years: Sequence[int],
                     in_period: pl.Expr) -> pl.DataFrame:  # fmt: skip
    frame = stage.filter(pl.col(KEY).is_not_null() & in_period).select(
        KEY,
        _row_year(pl.col("data"), years),
        "data", "hora", "tipo_consulta", "local", "meio_realizacao", "iniciativa",
        "forma_marcacao", "estado",
        pl.col("_file_id").alias("file_id"),
    )  # fmt: skip
    return frame.sort(KEY, "data", "hora", nulls_last=True)


# ------------------------------------------------------------------------- wide pivots


def latest_wide(ev: pl.DataFrame, slot_col: str, prefix: str, slots: Sequence[str]) -> pl.DataFrame:
    """``<prefix>_<slot>`` (the result) and ``<prefix>_<slot>_data`` per (patient, ano): the
    most recent date wins (then the later month's file, then the later file)."""
    best = (
        ev.filter(pl.col(slot_col).is_not_null())
        .sort(["data", "mes", "file_id"], descending=True, nulls_last=True)
        .unique(subset=[KEY, ANO, slot_col], keep="first", maintain_order=True)
    )
    found = sorted(set(best[slot_col].to_list()))
    order = list(dict.fromkeys([*slots, *found]))
    index = best.select(KEY, ANO).unique()
    if best.height:
        vals = best.pivot(on=slot_col, index=[KEY, ANO], values="resultado")
        dates = best.pivot(on=slot_col, index=[KEY, ANO], values="data")
        vals = vals.rename({s: f"{prefix}_{s}" for s in found})
        dates = dates.rename({s: f"{prefix}_{s}_data" for s in found})
        index = index.join(vals, on=[KEY, ANO], how="left").join(dates, on=[KEY, ANO], how="left")
    columns: list[pl.Expr] = []
    for s in order:
        for name, dtype in ((f"{prefix}_{s}", pl.Utf8), (f"{prefix}_{s}_data", pl.Date)):
            columns.append(
                pl.col(name) if name in index.columns else pl.lit(None, dtype).alias(name)
            )
    return index.select(KEY, ANO, *columns)


def icpc_wide(problems: pl.DataFrame) -> pl.DataFrame:
    """``icpc_<CODE>`` = 1 per active problem; only codes some patient has."""
    if problems.is_empty():
        return pl.DataFrame(schema={KEY: pl.Utf8, ANO: pl.Int32})
    cells = problems.select(
        KEY,
        ANO,
        (
            pl.lit("icpc_")
            + pl.col("icpc").str.replace_all(r"[^A-Za-z0-9]+", "_").str.strip_chars("_")
        ).alias("_col"),
        pl.lit(1, pl.UInt8).alias("_v"),
    ).unique(subset=[KEY, ANO, "_col"])
    wide = cells.pivot(on="_col", index=[KEY, ANO], values="_v")
    codes = sorted(c for c in wide.columns if c not in (KEY, ANO))
    return wide.select(KEY, ANO, *codes)


def n3_columns(prescriptions: pl.DataFrame) -> dict[str, str]:
    """N3 group name → column name (``med_n3_<slug>``; names that slug alike share a column)."""
    groups = prescriptions["grupo_n3"].drop_nulls().unique().sort().to_list()
    return {g: f"med_n3_{slug(g)}" for g in groups}


def med_wide(prescriptions: pl.DataFrame, columns: Mapping[str, str]) -> pl.DataFrame:
    """``med_n3_<slug>``: the distinct medicines prescribed in that group, sorted, ``; ``-joined."""
    rows = prescriptions.filter(pl.col("medicamento").is_not_null())
    if rows.is_empty():
        return pl.DataFrame(schema={KEY: pl.Utf8, ANO: pl.Int32})
    cells = (
        rows.select(
            KEY,
            ANO,
            pl.col("grupo_n3")
            .replace_strict(dict(columns), default="med_n3_sem_grupo", return_dtype=pl.Utf8)
            .alias("_col"),
            "medicamento",
        )
        .group_by(KEY, ANO, "_col")
        .agg(pl.col("medicamento").unique().sort().str.join("; ").alias("_v"))
    )
    wide = cells.pivot(on="_col", index=[KEY, ANO], values="_v")
    names = sorted(c for c in wide.columns if c not in (KEY, ANO))
    return wide.select(KEY, ANO, *names)


# ---------------------------------------------------------------------------- data dictionary


@dataclass(frozen=True)
class _Doc:
    group: str
    source: str
    description: str
    slot: str | None = None


_COMMON_DOCS = {
    KEY: "Chave do utente: SNS:<nº de utente>, ou NOP:<nº operacional> sem nº SNS válido.",
    ANO: "Ano do projeto a que a linha diz respeito.",
    "unidade": "Unidade funcional do ficheiro de origem.",
    "file_id": "Nº do ficheiro importado de onde vem a linha.",
    "mf_nome": "Médico de família.",
    "mes": "Mês (AAAA-MM) do ficheiro de origem.",
    "icpc": "Código ICPC-2.",
    "icpc_descricao": "Descrição ICPC-2 exportada pelo MIM@UF.",
    "descricao": "Descrição do código ICPC-2.",
}

_PATIENT_DOCS: dict[str, _Doc] = {
    KEY: _Doc("id", "", _COMMON_DOCS[KEY]),
    ANO: _Doc("id", "", _COMMON_DOCS[ANO]),
    "in_p01": _Doc("dem", L01, "1 se o utente está na lista de inscritos (P01.01.L01) deste "
                   "ano; 0 se não."),
    "dem_unidade": _Doc("dem", f"{L01} / {L03}", "Unidade funcional do utente."),
    "dem_nop": _Doc("dem", f"{L01} / {L03}", "Nº operacional (NOP) do utente."),
    "dem_nome": _Doc("dem", f"{L01} / {L03}", "Nome do utente (dado pessoal: fica fora da "
                     "exportação, salvo pedido)."),
    "dem_sexo": _Doc("dem", f"{L01} / {L03}", "Sexo."),
    "dem_idade": _Doc("dem", f"{L01} / {L03}", "Idade (anos) no mês da extração."),
    "dem_data_nascimento": _Doc("dem", f"{L01} / {L03}", "Data de nascimento."),
    "dem_freguesia": _Doc("dem", f"{L01} / {L03}", "Freguesia de habitação."),
    "mf_nome": _Doc("mf", f"{L01} / {L03}", "Médico de família."),
    "dem_tipo_inscricao": _Doc("dem", L03, "Tipo de inscrição atual."),
    "dem_motivo_isencao": _Doc("dem", L03, "Motivo de isenção da taxa moderadora."),
    "dem_nacionalidade": _Doc("dem", L03, "País de nacionalidade."),
    "dem_habilitacoes": _Doc("dem", L03, "Habilitações literárias."),
    "dem_profissao": _Doc("dem", L03, "Profissão."),
    "risco_tipo": _Doc("risco", RISK, "Tipo de risco avaliado."),
    "risco_nivel": _Doc("risco", RISK, "Nível de risco no registo mais recente."),
    "risco_mes": _Doc("risco", RISK, "Mês (AAAA-MM) do registo de risco mais recente."),
    "novos_n": _Doc("novos", NEW_PROBLEMS, "Nº de problemas novos registados no período."),
    "cons_n": _Doc("cons", SCLINICO, "Nº de consultas realizadas no período (SClínico)."),
    "cons_ultima_data": _Doc("cons", SCLINICO, "Data da última consulta realizada no período."),
}  # fmt: skip

_TABLE_DOCS: dict[str, dict[str, str]] = {
    "ev_problems": {},
    "ev_new_problems": {"n_novos": "Nº de novos utentes exportado (Nº Novos Ut)."},
    "ev_prescriptions": {
        "dia_prescricao": "Dia da prescrição.",
        "medicamento": "Medicamento/CNPEM, como exportado.",
        "embalagem": "Embalagem/CNPEM.",
        "grupo_n2": "Grupo farmacoterapêutico N2.",
        "grupo_n3": "Grupo farmacoterapêutico N3.",
        "grupo_n4": "Grupo farmacoterapêutico N4.",
        "grupo_n5": "Grupo farmacoterapêutico N5.",
        "prescritor": "Médico prescritor.",
        "prescritor_codigo": "Código do médico prescritor.",
        "n_receitas": "Nº de receitas prescritas.",
        "n_embalagens": "Nº de embalagens prescritas.",
    },
    "ev_mcdt": {
        "analise": "Variável (espaço da extração): colesterol_total, hdl, ….",
        "exame": "Exame MCDT do filtro (código:nome).",
        "data": "Data do último MCDT no ficheiro.",
        "resultado": "Resultado, tal como exportado (tipado em «04 Qualidade dos dados»).",
    },
    "ev_biometrics": {
        "tipo": "Variável (espaço da extração): peso, altura, pas, ….",
        "tipo_dado": "Tipo Dado do filtro.",
        "data": "Data do último registo no ficheiro.",
        "resultado": "Resultado, tal como exportado (tipado em «04 Qualidade dos dados»).",
        "metodo_contracetivo": "Método contracetivo.",
    },
    "ev_appointments": {
        "data": "Data da consulta.",
        "hora": "Hora da consulta.",
        "tipo_consulta": "Tipo de consulta (SClínico).",
        "local": "Local.",
        "meio_realizacao": "Meio de realização.",
        "iniciativa": "Iniciativa.",
        "forma_marcacao": "Forma de marcação.",
        "estado": "Estado.",
    },
    "agg_unit_indicators": {
        "indicador_id": "Identificador do indicador.",
        "indicador": "Nome do indicador, como exportado.",
        "num": "Numerador.",
        "den": "Denominador.",
        "valor": "Valor do indicador.",
        "nome_dicionario": "Nome do indicador no dicionário de indicadores.",
        "intervalo_esperado": "Intervalo esperado (dicionário).",
        "intervalo_aceitavel": "Intervalo aceitável (dicionário).",
        "classificacao": "esperado, aceitável ou fora (vazio sem intervalo).",
    },
    "agg_top_problems": {
        "ambito": "unidade (Médico Familia = Total) ou orientador (lista do médico orientador).",
        "top": "Posição no top.",
        "qtd_problemas": "Quantidade de problemas.",
    },
    "agg_families": {
        "local": "Local.",
        "familia": "Identificador da família.",
        "n_utentes": "Nº de utentes da família.",
    },
    "agg_family_sizes": {
        "n_membros": "Nº de membros da família.",
        "n_familias": "Nº de famílias com esse nº de membros.",
    },
    "agg_new_problems_by_icpc": {
        "capitulo": "Capítulo ICPC-2 (primeira letra).",
        "n_utentes": "Nº de utentes com este novo diagnóstico no período.",
    },
    "agg_episodes": {"qtd_consultas": "Quantidade de consultas com este código ICPC (soma)."},
    "data_dictionary": {
        "coluna": "Nome da coluna.",
        "tabela": "Tabela.",
        "grupo": "Grupo (prefixo) da coluna.",
        "relatorio": "Relatório de origem.",
        "slot": "Espaço da extração, código ou grupo de origem.",
        "tipo": "Tipo de dados.",
        "descricao": "Descrição.",
    },
}
_TABLE_DOCS["agg_doctor_indicators"] = _TABLE_DOCS["agg_unit_indicators"]


def _type_pt(dtype: pl.DataType) -> str:
    if dtype == pl.Utf8:
        return "texto"
    if dtype == pl.Date:
        return "data"
    if dtype == pl.UInt8:
        return "0/1"
    if dtype.is_integer():
        return "inteiro"
    if dtype.is_float():
        return "decimal"
    if dtype == pl.Boolean:
        return "sim/não"
    return str(dtype)


def _group(column: str) -> str:
    return column.split("_", 1)[0] if "_" in column else column


def _data_dictionary(
    tables: Mapping[str, pl.DataFrame],
    patient_docs: Mapping[str, _Doc],
    skipped: Sequence[str] = (),
) -> pl.DataFrame:
    rows: list[tuple[str, str, str, str, str | None, str, str]] = []
    for name, frame in tables.items():
        source = _BY_NAME[name].source
        for column, dtype in frame.schema.items():
            if name == "patients":
                doc = patient_docs[column]
                rows.append((column, name, doc.group, doc.source, doc.slot, _type_pt(dtype),
                             doc.description))  # fmt: skip
                continue
            text = _TABLE_DOCS.get(name, {}).get(column) or _COMMON_DOCS.get(column, "")
            rows.append((column, name, _group(column), source, None, _type_pt(dtype), text))
    rows += [(c, "data_dictionary", "", "", None, "texto", d)
             for c, d in _TABLE_DOCS["data_dictionary"].items()]  # fmt: skip
    if "appointments" in skipped:
        rows.append(("—", "ev_appointments", "cons", SCLINICO, None, "", NO_APPOINTMENTS_NOTE))
    schema = ["coluna", "tabela", "grupo", "relatorio", "slot", "tipo", "descricao"]
    return pl.DataFrame(rows, schema=schema, orient="row")


# ------------------------------------------------------------------------------- patients


def _l01_part(stage: pl.DataFrame) -> tuple[pl.DataFrame, int]:
    """The list of registered patients (first row of each) and how many keys repeat (J03)."""
    rows = stage.filter(pl.col(KEY).is_not_null()).with_columns(pl.col("_ano").alias(ANO))
    duplicates = rows.group_by(KEY, ANO).len().filter(pl.col("len") > 1).height
    part = rows.unique(subset=[KEY, ANO], keep="first", maintain_order=True).select(
        KEY,
        ANO,
        pl.lit(1, pl.UInt8).alias("in_p01"),
        pl.col("_unidade").alias("dem_unidade"),
        pl.col("_nop").alias("dem_nop"),
        _text("Nome").alias("dem_nome"),
        _text("Sexo").alias("dem_sexo"),
        _int("Idade").alias("dem_idade"),
        _date("Data Nascimento").alias("dem_data_nascimento"),
        _text("Freguesia Habitação").alias("dem_freguesia"),
        _text("Médico Familia").alias("mf_nome"),
    )
    return part, duplicates


_SHARED_DEM = ("dem_unidade", "dem_nop", "dem_nome", "dem_sexo", "dem_idade",
               "dem_data_nascimento", "dem_freguesia", "mf_nome")  # fmt: skip


def _l03_part(stage: pl.DataFrame) -> pl.DataFrame:
    rows = stage.filter(pl.col(KEY).is_not_null()).with_columns(pl.col("_ano").alias(ANO))
    return rows.unique(subset=[KEY, ANO], keep="first", maintain_order=True).select(
        KEY,
        ANO,
        pl.col("_unidade").alias("dem_unidade_l03"),
        pl.col("_nop").alias("dem_nop_l03"),
        _text("Nome").alias("dem_nome_l03"),
        _text("Sexo").alias("dem_sexo_l03"),
        _int("Idade").alias("dem_idade_l03"),
        _date("Data Nascimento").alias("dem_data_nascimento_l03"),
        _text("Freguesia Habitação").alias("dem_freguesia_l03"),
        pl.coalesce(_text("Médico Familia"), pl.col(_page_col("Médico Familia"))).alias(
            "mf_nome_l03"
        ),
        _text("Tipo de inscrição atual").alias("dem_tipo_inscricao"),
        pl.coalesce(
            _text("Motivo Isenção Tx. Moderadora"),
            pl.col(_page_col("Motivo Isenção Tx. Moderadora")),
        ).alias("dem_motivo_isencao"),
        _text("País de Nacionalidade").alias("dem_nacionalidade"),
        _text("Habilitacao Literaria").alias("dem_habilitacoes"),
        _text("Profissao").alias("dem_profissao"),
    )


def _risk_part(stage: pl.DataFrame, years: Sequence[int]) -> pl.DataFrame:
    month = _text("Mês")
    year = month.str.slice(0, 4).cast(pl.Int32, strict=False)
    return (
        stage.filter(pl.col(KEY).is_not_null())
        .select(
            KEY,
            pl.when(year.is_in(list(years))).then(year).otherwise(pl.col("_ano")).alias(ANO),
            _text("Tipo Risco").alias("risco_tipo"),
            _text("Risco").alias("risco_nivel"),
            month.alias("risco_mes"),
        )
        .sort("risco_mes", descending=True, nulls_last=True)
        .unique(subset=[KEY, ANO], keep="first", maintain_order=True)
    )


@dataclass(frozen=True)
class PatientInputs:
    """What the patients table is made of (all keyed; empty frames for missing reports)."""

    l01: pl.DataFrame
    l03: pl.DataFrame
    risk: pl.DataFrame
    problems: pl.DataFrame  # ev_problems
    new_problems: pl.DataFrame  # ev_new_problems
    prescriptions: pl.DataFrame  # ev_prescriptions
    mcdt: pl.DataFrame  # ev_mcdt
    biometrics: pl.DataFrame  # ev_biometrics
    appointments: pl.DataFrame  # ev_appointments
    mcdt_slots: tuple[str, ...]
    bio_slots: tuple[str, ...]
    has_new_problems: bool
    has_appointments: bool
    icpc_names: Mapping[str, str]  # code → short name (data dictionary)


def patients_table(inputs: PatientInputs) -> tuple[pl.DataFrame, dict[str, _Doc]]:
    """The wide patients table and the data-dictionary entry of each of its columns."""
    i = inputs
    keyed = [i.l01, i.l03, i.risk, i.problems, i.new_problems, i.prescriptions, i.mcdt,
             i.biometrics, i.appointments]  # fmt: skip
    spine = (
        pl.concat([f.select(pl.col(KEY), pl.col(ANO).cast(pl.Int32)) for f in keyed])
        .unique()
        .sort(KEY, ANO)
    )
    on = [KEY, ANO]
    docs = dict(_PATIENT_DOCS)
    out = spine.join(i.l01, on=on, how="left").join(i.l03, on=on, how="left")
    out = out.with_columns(
        pl.col("in_p01").fill_null(0),
        *[pl.coalesce(pl.col(c), pl.col(f"{c}_l03")).alias(c) for c in _SHARED_DEM],
    ).drop([f"{c}_l03" for c in _SHARED_DEM])
    out = out.join(i.risk, on=on, how="left")

    if i.has_new_problems:
        novos = (
            i.new_problems.group_by(KEY, ANO)
            .len()
            .select(KEY, ANO, pl.col("len").cast(pl.Int32).alias("novos_n"))
        )
        out = out.join(novos, on=on, how="left").with_columns(pl.col("novos_n").fill_null(0))
    if i.has_appointments:
        cons = i.appointments.group_by(KEY, ANO).agg(
            pl.len().cast(pl.Int32).alias("cons_n"), pl.col("data").max().alias("cons_ultima_data")
        )
        out = out.join(cons, on=on, how="left").with_columns(pl.col("cons_n").fill_null(0))

    bio = latest_wide(i.biometrics, "tipo", "bio", i.bio_slots)
    mcdt = latest_wide(i.mcdt, "analise", "mcdt", i.mcdt_slots)
    icpc = icpc_wide(i.problems)
    n3 = n3_columns(i.prescriptions)
    med = med_wide(i.prescriptions, n3)
    for wide in (bio, mcdt, icpc, med):
        out = out.join(wide, on=on, how="left")
    icpc_cols = [c for c in icpc.columns if c not in on]
    out = out.with_columns(pl.col(icpc_cols).fill_null(0))

    for col in bio.columns:
        if col.startswith("bio_"):
            s = col.removeprefix("bio_").removesuffix("_data")
            what = "Data do registo" if col.endswith("_data") else "Resultado (texto exportado)"
            docs[col] = _Doc("bio", BIOMETRICS, f"{what} mais recente de «{s}».", s)
    for col in mcdt.columns:
        if col.startswith("mcdt_"):
            s = col.removeprefix("mcdt_").removesuffix("_data")
            what = "Data" if col.endswith("_data") else "Resultado (texto exportado)"
            docs[col] = _Doc("mcdt", MCDT, f"{what} do MCDT mais recente de «{s}».", s)
    for col in icpc_cols:
        code = col.removeprefix("icpc_")
        name = f" ({i.icpc_names[code]})" if code in i.icpc_names else ""
        text = f"1 se o utente tem o problema ativo {code}{name}; 0 se não."
        docs[col] = _Doc("icpc", PROBLEMS, text, code)
    by_column: dict[str, list[str]] = {}
    for group, column in n3.items():
        by_column.setdefault(column, []).append(group)
    by_column.setdefault("med_n3_sem_grupo", ["(sem grupo)"])
    for col in med.columns:
        if col.startswith("med_n3_"):
            groups = " / ".join(by_column.get(col, [col]))
            text = (
                f"Medicamentos prescritos do grupo N3 «{groups}» "
                "(nomes distintos, separados por «; »)."
            )
            docs[col] = _Doc("med", PRESCRIPTIONS, text, groups)

    order = [KEY, ANO, "in_p01", *[c for c in out.columns if c.startswith("dem_")], "mf_nome",
             "risco_tipo", "risco_nivel", "risco_mes"]  # fmt: skip
    order += [c for c in ("novos_n", "cons_n", "cons_ultima_data") if c in out.columns]
    order += [c for c in out.columns if c.startswith(("bio_", "mcdt_"))]
    order += icpc_cols + [c for c in med.columns if c not in on]
    out = out.select(order)
    return out, {c: docs[c] for c in out.columns}


# -------------------------------------------------------------------------------- aggregates


def _indicators(stage: pl.DataFrame, dictionary: pl.DataFrame, *, doctor: bool) -> pl.DataFrame:
    ranges = dictionary.select(
        _clean_id("id_indicador").alias("indicador_id"),
        pl.col("nome_indicador").alias("nome_dicionario"),
        pl.col("intervalo_esperado"),
        pl.col("intervalo_aceitavel"),
        *[_num(c).alias(f"_{c}") for c in ("min_esperado", "max_esperado", "min_aceitavel",
                                            "max_aceitavel")],
    ).unique(subset=["indicador_id"], keep="first")  # fmt: skip
    who = (
        [pl.coalesce(_text("Médico Familia"), pl.col(_page_col("Médico Familia"))).alias("mf_nome")]
        if doctor
        else []
    )
    frame = (
        stage.select(
            pl.col("_unidade").alias("unidade"),
            *who,
            pl.col("_mes").alias("mes"),
            _clean_id("Indicador").alias("indicador_id"),
            _text("Indicador_2").alias("indicador"),
            _num("Num.").alias("num"),
            _num("Den.").alias("den"),
            _num("Valor").alias("valor"),
        )
        .filter(pl.col("indicador_id").is_not_null())
        .join(ranges, on="indicador_id", how="left")
    )

    def within(lo: str, hi: str) -> pl.Expr:
        v = pl.col("valor")
        return (
            (pl.col(lo).is_not_null() | pl.col(hi).is_not_null())
            & (v >= pl.col(lo)).fill_null(True)
            & (v <= pl.col(hi)).fill_null(True)
        )

    any_range = pl.any_horizontal(
        pl.col(c).is_not_null()
        for c in ("_min_esperado", "_max_esperado", "_min_aceitavel", "_max_aceitavel")
    )
    label = (
        pl.when(pl.col("valor").is_null() | ~any_range).then(None)
        .when(within("_min_esperado", "_max_esperado")).then(pl.lit("esperado"))
        .when(within("_min_aceitavel", "_max_aceitavel")).then(pl.lit("aceitável"))
        .otherwise(pl.lit("fora"))
    )  # fmt: skip
    return frame.with_columns(label.cast(pl.Utf8).alias("classificacao")).drop(
        "_min_esperado", "_max_esperado", "_min_aceitavel", "_max_aceitavel"
    )


def _top_problems(stage: pl.DataFrame) -> pl.DataFrame:
    page = pl.col(_page_col("Médico Familia"))
    scope = (
        pl.when(pl.col("_slot").is_in(["unidade", "orientador"])).then(pl.col("_slot"))
        .when(page.is_not_null()).then(pl.lit("orientador"))
        .otherwise(pl.lit("unidade"))
    )  # fmt: skip
    return (
        stage.select(
            scope.alias("ambito"),
            pl.col("_unidade").alias("unidade"),
            pl.col("_mes").alias("mes"),
            page.alias("mf_nome"),
            _int("TOP").alias("top"),
            _text("ICPC").str.to_uppercase().alias("icpc"),
            _text("ICPC_Descricao").alias("descricao"),
            _int("Qtd Problemas").alias("qtd_problemas"),
        )
        .filter(pl.col("icpc").is_not_null())
        .sort("ambito", "unidade", "mes", "top", nulls_last=True)
    )


def _families(stage: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    families = stage.select(
        pl.col("_unidade").alias("unidade"),
        _text("Local").alias("local"),
        _text("Família").alias("familia"),
        _int("Nº Utentes Familia").alias("n_utentes"),
    ).filter(pl.col("familia").is_not_null())
    sizes = (
        families.group_by("unidade", "n_utentes")
        .len()
        .select(
            "unidade",
            pl.col("n_utentes").alias("n_membros"),
            pl.col("len").cast(pl.Int64).alias("n_familias"),
        )
        .sort("unidade", "n_membros", nulls_last=True)
    )
    return families, sizes


def _icpc_short(codes: Iterable[str], dictionaries: Dictionaries) -> dict[str, str]:
    """ICPC code → short PT name (only codes the dictionary knows)."""
    out = {}
    for code in codes:
        name = dictionaries.icpc_name(code, short=True)
        if name != code:
            out[code] = name
    return out


def _new_by_icpc(new_problems: pl.DataFrame, names: Mapping[str, str]) -> pl.DataFrame:
    grouped = new_problems.group_by(ANO, "icpc").agg(
        pl.col(KEY).n_unique().cast(pl.Int64).alias("n_utentes"),
        pl.col("icpc_descricao").drop_nulls().first().alias("_exported"),
    )
    named = pl.DataFrame(
        {"icpc": list(names), "_dict": list(names.values())},
        schema={"icpc": pl.Utf8, "_dict": pl.Utf8},
    )
    return (
        grouped.join(named, on="icpc", how="left")
        .select(
            ANO,
            pl.col("icpc").str.slice(0, 1).alias("capitulo"),
            "icpc",
            pl.coalesce("_dict", "_exported").alias("descricao"),
            "n_utentes",
        )
        .sort([ANO, "n_utentes", "icpc"], descending=[False, True, False])
    )


def _episodes(stage: pl.DataFrame) -> pl.DataFrame:
    return (
        stage.select(
            pl.col("_unidade").alias("unidade"),
            _text("ICPC").str.to_uppercase().alias("icpc"),
            _text("ICPC_Descricao").alias("descricao"),
            _int("Qtd Consultas ICPC").alias("qtd_consultas"),
        )
        .filter(pl.col("icpc").is_not_null())
        .group_by("unidade", "icpc")
        .agg(pl.col("descricao").drop_nulls().first(), pl.col("qtd_consultas").sum())
        .sort(["unidade", "qtd_consultas", "icpc"], descending=[False, True, False])
    )


# ------------------------------------------------------------------------- diagnostics


def _issue(template: str, severity: Status, location: str, **values: object) -> Issue:
    message, hint = M.text(template, **values)
    return Issue(template.split(".")[0], severity, message, location, hint, None, template)


@dataclass(frozen=True)
class _IdStats:
    fallback: int  # distinct NOPs used for want of an SNS number
    resolved: int  # of those, resolved to an SNS number by the crosswalk
    fallback_reports: tuple[str, ...]
    no_id: int  # rows with neither
    no_id_reports: tuple[str, ...]


def _id_stats(frames: Mapping[str, pl.DataFrame], xwalk: pl.DataFrame) -> _IdStats:
    fallback: set[str] = set()
    fb_reports: list[str] = []
    no_id = 0
    no_id_reports: list[str] = []
    for code, frame in frames.items():
        nops = set(frame.filter(pl.col("_sns").is_null())["_nop"].drop_nulls().to_list())
        if nops:
            fallback |= nops
            fb_reports.append(code)
        missing = frame.filter(pl.col("_sns").is_null() & pl.col("_nop").is_null()).height
        if missing:
            no_id += missing
            no_id_reports.append(code)
    resolved = len(fallback & set(xwalk["_nop"].to_list()))
    return _IdStats(len(fallback), resolved, tuple(fb_reports), no_id, tuple(no_id_reports))


def diagnostics(
    stats: _IdStats, *, has_l01: bool, not_in_list: int, duplicates: int
) -> list[Issue]:
    """J01–J04 (counts only, never IDs)."""
    issues: list[Issue] = []
    if stats.fallback:
        issues.append(_issue("J01.nop_fallback", Status.WARNING, ", ".join(stats.fallback_reports),
                             n=stats.fallback, resolved=stats.resolved))  # fmt: skip
    if stats.no_id:
        issues.append(_issue("J01.no_id", Status.WARNING, ", ".join(stats.no_id_reports),
                             n=stats.no_id))  # fmt: skip
    if has_l01 and not_in_list:
        issues.append(_issue("J02.not_in_list", Status.WARNING, L01, n=not_in_list))
    if duplicates:
        issues.append(_issue("J03.duplicates", Status.ERROR, L01, n=duplicates))
    unresolved = stats.fallback - stats.resolved
    if unresolved:
        issues.append(_issue("J04.unresolved_nop", Status.WARNING,
                             ", ".join(stats.fallback_reports), n=unresolved))  # fmt: skip
    return issues


# --------------------------------------------------------------------------------- gate


def can_build(project: Project) -> tuple[bool, list[str]]:
    """True when every report passes the phase 02 gate; else PT-PT reasons naming them."""
    reasons: list[str] = []
    for code, state in project.overview().items():
        if state.passes:
            continue
        if state.status is Status.ERROR:
            why = "tem erros por corrigir"
        elif state.status is Status.WARNING:
            why = "tem avisos por confirmar («Continuar mesmo assim»)"
        else:
            why = "ainda não foi importado"
        reasons.append(f"{code} · {state.spec.nav_title}: {why}.")
    return not reasons, reasons


# -------------------------------------------------------------------------------- build


def _inputs_digest(project: Project) -> str:
    """Changes whenever the imported files, their placement or the project fields do."""
    with project.connect() as con:
        files = con.execute(
            "SELECT file_id, sha256, report_code, slot_keys, months, unit, status FROM files "
            "ORDER BY file_id"
        ).fetchall()
        meta = con.execute(
            "SELECT key, value FROM meta WHERE key IN ('unit', 'extra_units', 'periods', "
            "'orientadores') ORDER BY key"
        ).fetchall()
    text = json.dumps([files, meta], default=str, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _period_filter(project: Project) -> pl.Expr:
    """Appointments inside the project periods (whole-month exports are cut to the exact
    days); a row whose date could not be read is kept."""
    expr = pl.lit(False)
    for p in project.info.periods:
        expr = expr | pl.col("data").is_between(pl.lit(p.start), pl.lit(p.end))
    return expr | pl.col("data").is_null()


def _missing(
    frame: pl.DataFrame, docs: Mapping[str, _Doc]
) -> tuple[dict[str, int], dict[str, float]]:
    groups: dict[str, list[str]] = {}
    for column in frame.columns:
        groups.setdefault(docs[column].group, []).append(column)
    nulls = frame.null_count().row(0, named=True) if frame.height else {}
    counts = {g: len(cols) for g, cols in groups.items()}
    pct: dict[str, float] = {}
    for g, cols in groups.items():
        cells = frame.height * len(cols)
        pct[g] = round(100 * sum(int(nulls.get(c, 0)) for c in cols) / cells, 2) if cells else 0.0
    return counts, pct


def build_dataset(project: Project, progress: ProgressFn | None = None,
                  cancel: CancelFn | None = None) -> BuildResult:  # fmt: skip
    """Build every dataset table (one transaction) and the join diagnostics."""

    def step(fraction: float, message: str) -> None:
        if cancel is not None and cancel():
            raise BuildCancelled
        if progress is not None:
            progress(fraction, message)

    info = project.info
    ctx = _Ctx(info.unit, tuple(info.years), Dictionaries())
    years = ctx.years
    stage_plan: list[tuple[str, tuple[str, ...]]] = [
        (L01, ()), (L03, ("Médico Familia", "Motivo Isenção Tx. Moderadora")), (L06, ()),
        (R01, ()), (R03, ("Médico Familia",)), (PROBLEMS, ()), (NEW_PROBLEMS, ()),
        (TOP, ("Médico Familia",)), (RISK, ()), (EPISODES, ()), (PRESCRIPTIONS, ("Médico",)),
        (MCDT, ()), (BIOMETRICS, ()),
    ]  # fmt: skip
    stages: dict[str, pl.DataFrame] = {}
    for n, (code, pages) in enumerate(stage_plan):
        step(0.5 * n / len(stage_plan), f"A ler {code}…")
        stages[code] = _stage(project, ctx, code, pages)
    step(0.5, "A ler a lista de consultas…")
    appointments = _stage_appointments(project, ctx)

    step(0.55, "A identificar os utentes…")
    patient_codes = (L01, L03, PROBLEMS, NEW_PROBLEMS, RISK, PRESCRIPTIONS, MCDT, BIOMETRICS)
    ided: dict[str, pl.DataFrame] = {}
    for code in patient_codes:
        if stages[code].width == 0:
            continue
        nop = "NOP" if "NOP" in stages[code].columns else None
        ided[code] = with_ids(stages[code], "Utente", nop)
    ided[SCLINICO] = with_ids(appointments, "utente", None)
    xwalk = crosswalk(ided.values())
    stats = _id_stats(ided, xwalk)
    keyed = {code: with_key(frame, xwalk) for code, frame in ided.items()}

    def get(code: str) -> pl.DataFrame:
        return keyed.get(code, pl.DataFrame())

    step(0.6, "A construir as tabelas de eventos…")
    ev_problems = _ev_problems(_ensure(get(PROBLEMS), PROBLEMS, project))
    ev_new = _ev_new_problems(_ensure(get(NEW_PROBLEMS), NEW_PROBLEMS, project))
    ev_rx = _ev_prescriptions(_ensure(get(PRESCRIPTIONS), PRESCRIPTIONS, project, ("Médico",)),
                              years)  # fmt: skip
    ev_mcdt = _ev_results(_ensure(get(MCDT), MCDT, project), years, kind="mcdt")
    ev_bio = _ev_results(_ensure(get(BIOMETRICS), BIOMETRICS, project), years, kind="bio")
    ev_appts = _ev_appointments(keyed[SCLINICO], years, _period_filter(project))

    step(0.7, "A juntar os utentes…")
    l01, duplicates = _l01_part(_ensure(get(L01), L01, project))
    l03 = _l03_part(_ensure(get(L03), L03, project,
                            ("Médico Familia", "Motivo Isenção Tx. Moderadora")))  # fmt: skip
    risk = _risk_part(_ensure(get(RISK), RISK, project), years)
    icpc_names = _icpc_short(ev_problems["icpc"].unique().to_list(), ctx.dictionaries)
    inputs = PatientInputs(
        l01=l01, l03=l03, risk=risk, problems=ev_problems, new_problems=ev_new,
        prescriptions=ev_rx, mcdt=ev_mcdt.drop("exame"), biometrics=ev_bio.drop("tipo_dado"),
        appointments=ev_appts, mcdt_slots=_required_slots(project, MCDT),
        bio_slots=_required_slots(project, BIOMETRICS),
        has_new_problems=stages[NEW_PROBLEMS].height > 0,
        has_appointments=appointments.height > 0, icpc_names=icpc_names,
    )  # fmt: skip
    patients, patient_docs = patients_table(inputs)
    has_l01 = stages[L01].height > 0
    not_in_list = patients.filter(pl.col("in_p01") == 0)[KEY].n_unique() if has_l01 else 0

    step(0.8, "A construir os agregados…")
    indicators = ctx.dictionaries.table("indicadores")
    unit_ind = _indicators(_ensure(stages[R01], R01, project), indicators, doctor=False)
    doctor_ind = _indicators(_ensure(stages[R03], R03, project, ("Médico Familia",)), indicators,
                             doctor=True)  # fmt: skip
    families, sizes = _families(_ensure(stages[L06], L06, project))
    new_names = _icpc_short(ev_new["icpc"].unique().to_list(), ctx.dictionaries)
    tables: dict[str, pl.DataFrame] = {
        "patients": patients,
        "ev_problems": ev_problems,
        "ev_new_problems": ev_new,
        "ev_prescriptions": ev_rx,
        "ev_mcdt": ev_mcdt.drop("mes"),
        "ev_biometrics": ev_bio.drop("mes"),
        "ev_appointments": ev_appts,
        "agg_unit_indicators": unit_ind,
        "agg_doctor_indicators": doctor_ind,
        "agg_top_problems": _top_problems(_ensure(stages[TOP], TOP, project, ("Médico Familia",))),
        "agg_families": families,
        "agg_family_sizes": sizes,
        "agg_new_problems_by_icpc": _new_by_icpc(ev_new, new_names),
        "agg_episodes": _episodes(_ensure(stages[EPISODES], EPISODES, project)),
    }
    skipped: tuple[str, ...] = ()
    if not has_appointments(project):  # no empty, misleading Consultas table
        del tables["ev_appointments"]
        skipped = ("appointments",)
    tables["data_dictionary"] = _data_dictionary(tables, patient_docs, skipped)
    issues = diagnostics(stats, has_l01=has_l01, not_in_list=not_in_list, duplicates=duplicates)
    column_groups, missing_pct = _missing(patients, patient_docs)

    step(0.9, "A gravar o dataset…")
    built_at = datetime.now().replace(microsecond=0)
    built = [t for t in TABLES if t.name in tables]
    summaries = tuple(TableSummary(t.name, t.title, t.kind, tables[t.name].height,
                                   tables[t.name].width) for t in built)  # fmt: skip
    meta = {
        "dataset_built_at": built_at.isoformat(),
        "dataset_digest": _inputs_digest(project),
        "dataset_tables": json.dumps([[t.name, t.title, t.kind] for t in built]),
        "dataset_skipped": json.dumps(list(skipped)),
        "dataset_column_groups": json.dumps(column_groups),
        "dataset_missing_pct": json.dumps(missing_pct),
    }
    step(0.92, "A gravar o dataset…")  # the last chance to cancel: the write is atomic
    _write(project, tables, issues, meta)
    if progress is not None:
        progress(1.0, "Dataset construído.")
    log.info("dataset built: %d patient rows x %d columns, %d issue(s)",
             patients.height, patients.width, len(issues))  # fmt: skip
    project.log_event("OK", REPORT_CODE, f"Dataset construído: {patients.height} linhas de "
                      f"utentes, {patients.width} colunas.")  # fmt: skip
    return BuildResult(built_at, summaries, column_groups, missing_pct, tuple(issues),
                       worst(i.severity for i in issues), False, skipped)  # fmt: skip


def _ensure(frame: pl.DataFrame, code: str, project: Project,
            pages: Sequence[str] = ()) -> pl.DataFrame:  # fmt: skip
    """A staged frame with every column its builder reads, even for a report that is hidden
    (``enabled: false``) or not in this build of the specs."""
    if frame.width and all(_page_col(p) in frame.columns for p in pages):
        return frame
    spec = project.specs.get(code)
    names = [c.name for c in spec.header.columns] if isinstance(spec, MimufReportSpec) else []
    schema: dict[str, Any] = dict.fromkeys(names, pl.Utf8) | {
        "_file_id": pl.Int64, "_unidade": pl.Utf8, "_slot": pl.Utf8, "_mes": pl.Utf8,
        "_ano": pl.Int32, "_valor_filtro": pl.Utf8, "_sns": pl.Utf8, "_nop": pl.Utf8, KEY: pl.Utf8,
    } | {_page_col(p): pl.Utf8 for p in pages}  # fmt: skip
    present = frame.schema
    return (
        frame.select(
            *[pl.col(n) if n in present else pl.lit(None, t).alias(n) for n, t in schema.items()],
            *[pl.col(n) for n in present if n not in schema],
        )
        if frame.width
        else pl.DataFrame(schema=schema)
    )


def _required_slots(project: Project, code: str) -> tuple[str, ...]:
    spec = project.specs.get(code)
    if not isinstance(spec, MimufReportSpec) or not isinstance(spec.slots, ValuesSlots):
        return ()
    return tuple(s for s in spec.slots.values if s not in spec.slots.optional)


def _write(project: Project, tables: Mapping[str, pl.DataFrame], issues: Sequence[Issue],
           meta: Mapping[str, str]) -> None:  # fmt: skip
    with project.connect() as con:
        con.execute("BEGIN TRANSACTION")
        try:
            for t in TABLES:
                con.execute(f'DROP TABLE IF EXISTS "{t.name}"')
            for name, frame in tables.items():
                con.register("_incoming", frame.to_arrow())
                try:
                    con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM _incoming')
                finally:
                    con.unregister("_incoming")
            con.execute("DELETE FROM issues WHERE report_code = ?", [REPORT_CODE])
            for issue in issues:
                con.execute(
                    "INSERT INTO issues (issue_id, report_code, file_id, check_id, severity, "
                    "message, location, fix_hint, rule) "
                    "VALUES (nextval('issue_id_seq'), ?, NULL, ?, ?, ?, ?, ?, ?)",
                    [REPORT_CODE, issue.check_id, int(issue.severity), issue.message,
                     issue.location, issue.fix_hint, issue.rule],
                )  # fmt: skip
            for key, value in meta.items():
                con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", [key, value])
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise


# ------------------------------------------------------------------------------- read back


def _existing_tables(project: Project) -> set[str]:
    with project.connect() as con:
        rows = con.execute("SELECT table_name FROM information_schema.tables").fetchall()
    return {r[0] for r in rows}


def last_build(project: Project) -> BuildResult | None:
    """The last build as stored in the project; None if the dataset was never built."""
    with project.connect() as con:
        meta = dict(con.execute(
            "SELECT key, value FROM meta WHERE key IN (" + ", ".join("?" * len(_META_KEYS)) + ")",
            list(_META_KEYS),
        ).fetchall())  # fmt: skip
    if "dataset_built_at" not in meta:
        return None
    existing = _existing_tables(project)
    summaries: list[TableSummary] = []
    for name, title, kind in json.loads(meta.get("dataset_tables") or "[]"):
        if name not in existing:
            continue
        with project.connect() as con:
            (n_rows,) = con.execute(f'SELECT count(*) FROM "{name}"').fetchall()[0]
            (n_cols,) = con.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_name = ?", [name]
            ).fetchall()[0]
        summaries.append(TableSummary(name, title, kind, int(n_rows), int(n_cols)))
    issues = tuple(project.issues(REPORT_CODE))
    return BuildResult(
        built_at=datetime.fromisoformat(meta["dataset_built_at"]),
        tables=tuple(summaries),
        column_groups={
            k: int(v) for k, v in json.loads(meta.get("dataset_column_groups") or "{}").items()
        },
        missing_pct={
            k: float(v) for k, v in json.loads(meta.get("dataset_missing_pct") or "{}").items()
        },
        issues=issues,
        status=worst(i.severity for i in issues),
        stale=meta.get("dataset_digest") != _inputs_digest(project),
        skipped=tuple(json.loads(meta.get("dataset_skipped") or "[]")),
    )


def table_frame(project: Project, name: str, limit: int | None = None) -> pl.DataFrame:
    """A built table (or its first ``limit`` rows) for previews; empty if not built yet."""
    if name not in _BY_NAME:
        raise KeyError(name)
    if name not in _existing_tables(project):
        return pl.DataFrame()
    sql = f'SELECT * FROM "{name}"'
    if limit is not None:
        sql += f" LIMIT {max(0, int(limit))}"
    with project.connect() as con:
        frame: pl.DataFrame = con.sql(sql).pl()
    return frame


# ------------------------------------------------------------------------------------ export


def _sheet_names(title: str, n_rows: int) -> list[str]:
    """One sheet, or ``Título (2)``… when a table has more rows than a sheet holds."""
    per_sheet = XLSX_MAX_ROWS - 1
    parts = max(1, -(-n_rows // per_sheet))
    if parts == 1:
        return [title[:31]]
    return [title[:31]] + [f"{title[: 31 - len(f' ({n})')]} ({n})" for n in range(2, parts + 1)]


def export_xlsx(project: Project, path: Path | None = None, include_names: bool = False,
                progress: ProgressFn | None = None) -> Path:  # fmt: skip
    """Every dataset table in one workbook (``exports/agregacao.xlsx`` by default), one sheet
    per table: patients, events, aggregates, data dictionary. Names (``dem_nome``) only with
    ``include_names``. Written to a temporary file first, then moved into place."""
    existing = _existing_tables(project)
    present = [t for t in TABLES if t.name in existing]
    if not present:
        raise ValueError("O dataset ainda não foi construído: construa-o antes de exportar.")
    target = path or project.exports_dir / EXPORT_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".agregacao-", suffix=".xlsx", dir=target.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        workbook = xlsxwriter.Workbook(str(tmp), {
            "constant_memory": True,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "nan_inf_to_errors": True,
        })  # fmt: skip
        bold = workbook.add_format({"bold": True})
        day = workbook.add_format({"num_format": "yyyy-mm-dd"})
        sizes = {t.name: max(1, _count(project, t.name)) for t in present}
        total, done = sum(sizes.values()), 0
        for table in present:
            message = f"A exportar «{table.title}»…"

            def tick(rows: int, message: str = message, before: int = done) -> None:
                if progress is not None:
                    progress(min(0.99, (before + rows) / total), message)

            tick(0)
            frame = _export_frame(project, table.name, include_names)
            _write_sheets(workbook, table.title, frame, bold, day, tick)
            done += sizes[table.name]
        workbook.close()
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if progress is not None:
        progress(1.0, "Exportação concluída.")
    log.info("dataset exported to xlsx (%d tables)", len(present))
    return target


def _export_frame(project: Project, name: str, include_names: bool) -> pl.DataFrame:
    """A table as exported: without names (``dem_nome``) unless ``include_names``, and then
    without their rows in the data dictionary either."""
    frame = table_frame(project, name)
    if not include_names:
        frame = frame.drop([c for c in PII_COLUMNS if c in frame.columns])
        if name == "data_dictionary" and frame.height:
            frame = frame.filter(~(pl.col("coluna").is_in(list(PII_COLUMNS))
                                   & (pl.col("tabela") == "patients")))  # fmt: skip
    return frame


def _flat(frame: pl.DataFrame) -> pl.DataFrame:
    """CSV holds no nested values: a list column becomes its items joined with "; "."""
    lists = [c for c, t in frame.schema.items() if isinstance(t, pl.List)]
    if not lists:
        return frame
    return frame.with_columns(pl.col(c).list.eval(pl.element().cast(pl.Utf8)).list.join("; ")
                              for c in lists)  # fmt: skip


def export_csv(project: Project, folder: Path | None = None, include_names: bool = False,
               progress: ProgressFn | None = None) -> Path:  # fmt: skip
    """Every dataset table as its own CSV file (``<table>.csv``) in ``folder``
    (``exports/agregacao_csv/`` by default), for analysis in R, Python or Stata: UTF-8 with a
    BOM (Excel then reads the accents), comma-separated, ``.`` decimals, ISO dates. Names only
    with ``include_names``. Each file goes to a temporary name first, then moves into place;
    other files in the folder are left alone. Returns the folder."""
    existing = _existing_tables(project)
    present = [t for t in TABLES if t.name in existing]
    if not present:
        raise ValueError("O dataset ainda não foi construído: construa-o antes de exportar.")
    target = folder or project.exports_dir / CSV_FOLDER
    target.mkdir(parents=True, exist_ok=True)
    for n, table in enumerate(present):
        if progress is not None:
            progress(n / len(present), f"A exportar «{table.title}»…")
        frame = _flat(_export_frame(project, table.name, include_names))
        fd, tmp_name = tempfile.mkstemp(prefix=f".{table.name}-", suffix=".csv", dir=target)
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            frame.write_csv(tmp, include_bom=True, date_format="%Y-%m-%d")
            os.replace(tmp, target / f"{table.name}.csv")
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    if progress is not None:
        progress(1.0, "Exportação concluída.")
    log.info("dataset exported to csv (%d tables)", len(present))
    return target


def _count(project: Project, name: str) -> int:
    with project.connect() as con:
        return int(con.execute(f'SELECT count(*) FROM "{name}"').fetchall()[0][0])


def _cell_writers(
    sheet: Any, frame: pl.DataFrame, day: Any
) -> list[Callable[[int, int, Any], Any]]:
    """One XlsxWriter method per column, by dtype: skips ``write()``'s per-cell type checks
    (a 30k × 800 sheet is ~24 M cells)."""

    def as_date(r: int, c: int, v: Any) -> Any:
        return sheet.write_datetime(r, c, v, day)

    writers: list[Callable[[int, int, Any], Any]] = []
    for dtype in frame.dtypes:
        if dtype == pl.Date or isinstance(dtype, pl.Datetime):
            writers.append(as_date)
        elif dtype == pl.Boolean:
            writers.append(sheet.write_boolean)
        elif dtype.is_numeric():
            writers.append(sheet.write_number)
        elif dtype == pl.Utf8:
            writers.append(sheet.write_string)
        else:
            writers.append(sheet.write)
    return writers


def _write_sheets(workbook: Any, title: str, frame: pl.DataFrame, bold: Any, day: Any,
                  tick: Callable[[int], None]) -> None:  # fmt: skip
    per_sheet = XLSX_MAX_ROWS - 1
    for part, name in enumerate(_sheet_names(title, frame.height)):
        sheet = workbook.add_worksheet(name)
        sheet.freeze_panes(1, 0)
        sheet.write_row(0, 0, frame.columns, bold)
        writers = _cell_writers(sheet, frame, day)
        chunk = frame.slice(part * per_sheet, per_sheet)
        for r, row in enumerate(chunk.iter_rows(), start=1):
            for c, value in enumerate(row):
                if value is not None:
                    writers[c](r, c, value)
            if r % 2000 == 0:
                tick(part * per_sheet + r)


__all__ = [
    "CSV_FOLDER",
    "EXPORT_NAME",
    "NO_APPOINTMENTS_NOTE",
    "PII_COLUMNS",
    "REPORT_CODE",
    "TABLES",
    "BuildCancelled",
    "BuildResult",
    "CancelFn",
    "ProgressFn",
    "TableSummary",
    "build_dataset",
    "can_build",
    "export_csv",
    "export_xlsx",
    "has_appointments",
    "last_build",
    "table_frame",
]
