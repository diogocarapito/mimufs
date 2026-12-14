"""Real MIM@UF headers of 2026 (Diogo, 2026-12-14), as exports with one synthetic row.

``header_examples_2026.txt`` holds the metadata block and header of 12 reports exactly as
copied from MIM@UF, anonymised (unit ``USF Teste``, doctors ``MEDICO …``), with no patient rows.
Header lines are tab-separated cells in quotes; the copy turned each tab into 4 spaces, so an
empty cell shows as a double gap. :func:`write_all` turns each example into an OOXML ``.xls``
with one synthetic data row (CLAUDE.md rule 2), the way MIM@UF exports it, so the specs can be
tested against what MIM@UF writes today.
"""

from __future__ import annotations

import re
from pathlib import Path

from mimufs.core.period import Period
from mimufs.core.validation.context import ProjectCtx
from tests.fixtures.make_fixtures import write_rows, write_text_export

SOURCE = Path(__file__).with_name("header_examples_2026.txt")
SEPARATOR = "—"
UNIT = "USF Teste"
YEAR = 2026
ORIENTADOR = "MEDICO ORIENTADOR"
#: doctors named in the doctor pages of the examples: the project's (author / other orientador)
OTHER_DOCTORS = ("MEDICO REGISTO M:00000", "MEDICO CONSULTA M:00000")
PROJECT = ProjectCtx(
    unit=UNIT,
    doctor=OTHER_DOCTORS[0],
    periods=(Period.year(YEAR),),
    orientadores=(ORIENTADOR, OTHER_DOCTORS[1]),
)

#: synthetic values for the data row, by header text (anything else: "1")
VALUES = {
    "NOP": "12345",
    "Utente": "900000001",
    "Sexo": "F",
    "Idade": "50",
    "Data Nascimento": "1976-01-01",
    "Médico Familia": ORIENTADOR,
    "Freguesia Habitação": "Freguesia Sintética",
    "Unidade Funcional / Polo Hospitalar": UNIT,
    "Indicador": "Indicador sintético",
    "ICPC": "K86",
    "Mês": f"{YEAR}-12",
    "Local": "Local sintético",
    "Família": "Família 0001",
    "Tipo de inscrição atual": "Inscrito",
    "Medicamento/CNPEM": "Medicamento sintético",
    "Dia Prescrição": f"{YEAR}-09-15",
    "Tipo Risco": "Diabetes",
    "Risco": "Baixo",
}
TEXT_AFTER = {"Utente": "Utente Sintético", "ICPC": "Descrição sintética"}
_CELL_GAP = re.compile(r" {4}")


def _cells(line: str) -> list[str]:
    return [cell.strip().strip('"') for cell in _CELL_GAP.split(line)]


def _is_header(line: str) -> bool:
    return line.lstrip().startswith('"')


def examples() -> dict[str, list[list[str]]]:
    """Report code -> the rows of its metadata block and header (blank lines = empty rows)."""
    out: dict[str, list[list[str]]] = {}
    for block in SOURCE.read_text(encoding="utf-8").split(f"\n{SEPARATOR}\n"):
        lines = block.strip("\n").split("\n")
        code = lines[0].split(". ", 1)[0]
        out[code] = [_cells(line) if _is_header(line) else ([line] if line else [])
                     for line in lines]  # fmt: skip
    return out


def data_row(header: list[str]) -> list[str]:
    row: list[str] = []
    for n, cell in enumerate(header):
        if cell:
            row.append(VALUES.get(cell, "1"))
        else:
            before = header[n - 1] if n else ""
            row.append(TEXT_AFTER.get(before, "texto"))
    return row


def write_all(out_dir: Path, *, text: bool = False, n_rows: int = 1) -> dict[str, Path]:
    """Every example as ``<code>.xls`` with ``n_rows`` synthetic data rows: an OOXML workbook,
    or (``text``) MIM@UF's tab-separated UTF-16 text export, which is what large exports are."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    write = write_text_export if text else write_rows
    for code, rows in examples().items():
        headers = [r for r in rows if r and len(r) > 1]
        row = data_row(headers[0])
        files[code] = write(out_dir / f"{code}.xls", [*rows, *([row] * n_rows)])
    return files
