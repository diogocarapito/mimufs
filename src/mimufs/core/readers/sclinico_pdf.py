"""SClínico "Lista de consultas realizadas": PDF (tabula) or CSV fallback (TECH_SPECS §10.1).

The PDF path is Diogo's working script (``main_consultas_sclinico``), split in two:

* :func:`read_pdf` makes the same tabula call (``pages="all"``; every cell kept as text);
* :func:`assemble` does its clean-up, step by step, on plain rows (no Java needed to test it):

  1. Each page table has 11 columns, or 10 when the ``Estado`` column is empty on that page;
     tables of any other width are not part of the list and are skipped. tabula turns each
     page's header row into the table's column names, which drops the repeated page headers.
  2. Rows with no name are dropped.
  3. A long name that wrapped onto a second line comes as an extra row with only the name:
     it is joined to the appointment above it.
  4. Names in title case (``MARIA DA SILVA`` → ``Maria Da Silva``).
  5. Cells tabula cut or merged are repaired: ``Meio de realização`` "Telefone ou" →
     "Teleconsulta", "Através do" → "Secretariado"; ``Forma de marcação`` "Telefone Realizado",
     "PresenciaRealizado", "E-mail Realizado" and "Realizado" are split back into the form and
     ``Estado = Realizado``.

The rest of the script belongs to later phases and is not done here: the appointment-type
dictionary (normalisation), ages and age bands (aggregation), and the manual appointments CSV.

Output contract (same for the PDF and the CSV fallback):

====================  ================================================  ========
column                content                                           required
====================  ================================================  ========
``data``              appointment date (``pl.Date``)                    yes
``hora``              time, ``HH:MM`` (text)                            no
``tipo_consulta``     raw appointment type (text; mapped in phase 04)   yes
``nome``              patient's name (text)                             no
``utente``            SNS number (text)                                 yes
``data_nascimento``   date of birth (``pl.Date``)                       no
``local``             place (text)                                      no
``meio_realizacao``   how it happened (presencial, teleconsulta…)       no
``iniciativa``        whose initiative (utente, serviço…)               no
``forma_marcacao``    how it was booked (text)                          no
``estado``            state (``Realizado``…)                            no
====================  ================================================  ========
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path

import polars as pl

log = logging.getLogger(__name__)

#: True since Diogo's script was ported (2026-12-08): the SClínico report can be imported.
PDF_READER_READY = True

OUTPUT_COLUMNS = (
    "data",
    "hora",
    "tipo_consulta",
    "nome",
    "utente",
    "data_nascimento",
    "local",
    "meio_realizacao",
    "iniciativa",
    "forma_marcacao",
    "estado",
)
REQUIRED_COLUMNS = ("data", "utente", "tipo_consulta")
DATE_COLUMNS = ("data", "data_nascimento")
PDF_MAGIC = b"%PDF-"

#: The PDF's columns by position; a 10-column page has no ``Estado``.
PDF_COLUMNS_11 = OUTPUT_COLUMNS
PDF_COLUMNS_10 = OUTPUT_COLUMNS[:10]

#: Cells tabula cuts at a line break, and what they mean (Diogo's ``subs_tipo_contacto``).
MEIO_FIXES = {"Telefone ou": "Teleconsulta", "Através do": "Secretariado"}
#: ``Forma de marcação`` cells that swallowed the ``Estado`` next to them → (form, state).
FORMA_FIXES: dict[str, tuple[str | None, str]] = {
    "Telefone Realizado": ("Telefone", "Realizado"),
    "PresenciaRealizado": ("Presencial", "Realizado"),
    "E-mail Realizado": ("E-mail", "Realizado"),
    "Realizado": (None, "Realizado"),
}

#: CSV header (normalised) → contract column, for the names people and older versions use.
CSV_ALIASES = {
    "data_consulta": "data",
    "data_da_consulta": "data",
    "tipo_de_consulta": "tipo_consulta",
    "tipo_consutlta": "tipo_consulta",
    "nome_utente": "nome",
    "nome_do_utente": "nome",
    "n_utente": "utente",
    "no_utente": "utente",
    "n_o_utente": "utente",
    "numero_utente": "utente",
    "numero_de_utente": "utente",
    "data_nasc": "data_nascimento",
    "data_de_nascimento": "data_nascimento",
    "meio_de_realizacao": "meio_realizacao",
    "forma_de_marcacao": "forma_marcacao",
}

_DATE_FORMATS = ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d")

Cell = str | None
Table = Sequence[Sequence[Cell]]


class SclinicoReadError(ValueError):
    """The appointments file cannot be used. ``reason`` is a stable code; safe to log."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def is_pdf(data: bytes) -> bool:
    return data[:5] == PDF_MAGIC


def read_appointments(path: Path) -> pl.DataFrame:
    """Read an appointments PDF or CSV into the output contract."""
    with path.open("rb") as fh:
        head = fh.read(5)
    if is_pdf(head):
        return read_pdf(path)
    return read_csv(path)


# ------------------------------------------------------------------------------------- PDF


def read_pdf(path: Path) -> pl.DataFrame:
    """Diogo's ``tabula.read_pdf(file_name, pages="all")``, every cell read as text.

    Raises :class:`java_runtime.JavaUnavailableError` or :class:`tabula_runner.TabulaError`
    when Java can't read the file, and :class:`SclinicoReadError` when it holds no appointments.
    """
    from mimufs.core.readers import tabula_runner  # imports tabula lazily (Java, pandas)

    frames = tabula_runner.read_pdf_tables(path, pages="all", pandas_options={"dtype": str})
    tables: list[list[list[Cell]]] = []
    for frame in frames:
        tables.append(
            [[_cell(v) for v in row] for row in frame.astype(object).itertuples(index=False)]
        )
    return assemble(tables)


def _cell(value: object) -> Cell:
    if value is None or value != value:  # None or NaN
        return None
    text = " ".join(str(value).split())
    return text or None


def assemble(tables: Sequence[Table]) -> pl.DataFrame:
    """The clean-up of Diogo's script, on the page tables tabula returned (see module doc)."""
    rows: list[dict[str, Cell]] = []
    skipped = 0
    for table in tables:
        width = len(table[0]) if table else 0
        names = {11: PDF_COLUMNS_11, 10: PDF_COLUMNS_10}.get(width)
        if names is None:
            skipped += bool(table)
            continue
        for raw in table:
            row = dict(zip(names, (_cell(v) for v in raw), strict=True))
            if row["data"] == "Data":  # a header row tabula kept as data
                continue
            rows.append(row)
    if skipped:
        log.info("sclinico pdf: %d table(s) of another width skipped", skipped)
    if not rows and skipped:
        raise SclinicoReadError("no_table", "no table with 10 or 11 columns")

    appointments: list[dict[str, Cell]] = []
    for row in rows:
        if row["nome"] is None:
            continue
        if row["data"] is None:
            # the rest of a name that wrapped onto the next line
            if appointments:
                previous = appointments[-1]
                previous["nome"] = f"{previous['nome']} {row['nome']}"
            continue
        appointments.append(dict(row))

    for row in appointments:
        meio = row["meio_realizacao"]
        if meio in MEIO_FIXES:
            row["meio_realizacao"] = MEIO_FIXES[meio]
        forma = row["forma_marcacao"]
        if forma in FORMA_FIXES:
            row["forma_marcacao"], row["estado"] = FORMA_FIXES[forma]

    frame = pl.DataFrame(
        {c: [r.get(c) for r in appointments] for c in OUTPUT_COLUMNS},
        schema=dict.fromkeys(OUTPUT_COLUMNS, pl.Utf8),
    )
    frame = frame.with_columns(pl.col("nome").str.to_titlecase())
    return typed(frame)


# ------------------------------------------------------------------------------------- CSV


def _normalise_name(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise SclinicoReadError("encoding", "not UTF-8 or Windows-1252")


def read_csv(path: Path) -> pl.DataFrame:
    """The manual fallback: a CSV (``;`` or ``,``) with the contract's columns."""
    text = _decode(path.read_bytes())
    first_line = text.splitlines()[0] if text.strip() else ""
    if not first_line:
        raise SclinicoReadError("empty")
    separator = ";" if first_line.count(";") > first_line.count(",") else ","
    try:
        frame = pl.read_csv(io.StringIO(text), separator=separator, infer_schema=False)
    except Exception as exc:  # polars ComputeError etc.; message may quote file contents
        raise SclinicoReadError("unparseable", type(exc).__name__) from None
    names = {c: _normalise_name(c) for c in frame.columns}
    names = {c: CSV_ALIASES.get(n, n) for c, n in names.items()}
    if len(set(names.values())) < len(names):
        raise SclinicoReadError("duplicate_columns")
    frame = frame.rename(names)
    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        raise SclinicoReadError("missing_columns", ", ".join(missing))
    frame = frame.with_columns(
        pl.lit(None, dtype=pl.Utf8).alias(c) for c in OUTPUT_COLUMNS if c not in frame.columns
    )
    frame = frame.select(
        pl.col(c).cast(pl.Utf8).str.strip_chars().replace("", None).alias(c) for c in OUTPUT_COLUMNS
    )
    return typed(frame)


# ---------------------------------------------------------------------------------- shared


def typed(frame: pl.DataFrame) -> pl.DataFrame:
    """Text dates (as read, or ISO as stored) back to ``pl.Date``."""
    return frame.with_columns(_parse_date(pl.col(c)).alias(c) for c in DATE_COLUMNS)


def _parse_date(column: pl.Expr) -> pl.Expr:
    parsed = [column.str.strptime(pl.Date, fmt, strict=False) for fmt in _DATE_FORMATS]
    return pl.coalesce(parsed)
