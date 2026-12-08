"""Java runtime discovery, tabula smoke test and the SClínico reader contract."""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import pytest

from mimufs.core.readers import java_runtime, sclinico_pdf, tabula_runner
from mimufs.selftest_pdf import make_table_pdf

HEADER = ["Data", "Utente", "NOP", "Profissional", "Tipo de consulta"]
ROWS = [
    [f"2024-01-{d:02d}", f"9000000{d:02d}", f"N{d}", "Médico Teste", f"Tipo {d % 3}"]
    for d in range(1, 31)
]

needs_java = pytest.mark.skipif(
    java_runtime.find_java() is None, reason="no Java runtime on this machine"
)


@pytest.fixture
def fresh_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    java_runtime.reset()
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    monkeypatch.setenv("JAVA_HOME", os.environ.get("JAVA_HOME", ""))
    yield
    java_runtime.reset()


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX shell script as fake java")
def test_bundled_jre_wins_and_goes_first_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh_runtime: None
) -> None:
    home = tmp_path / "jre"
    (home / "bin").mkdir(parents=True)
    fake = home / "bin" / "java"
    fake.write_text("#!/bin/sh\necho 'openjdk version \"21.0.0\" fake' >&2\n")
    fake.chmod(0o755)
    monkeypatch.setattr(java_runtime, "bundled_home", lambda: home)
    runtime = java_runtime.configure()
    assert runtime.bundled
    assert runtime.version == 'openjdk version "21.0.0" fake'
    assert os.environ["PATH"].split(os.pathsep)[0] == str(home / "bin")
    assert os.environ["JAVA_HOME"] == str(home)
    assert java_runtime.configure() is runtime  # idempotent


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX shell script as fake java")
def test_broken_bundled_jre_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh_runtime: None
) -> None:
    home = tmp_path / "jre"
    (home / "bin").mkdir(parents=True)
    fake = home / "bin" / "java"
    fake.write_text("#!/bin/sh\nexit 1\n")  # e.g. blocked by antivirus
    fake.chmod(0o755)
    monkeypatch.setattr(java_runtime, "bundled_home", lambda: home)
    with pytest.raises(java_runtime.JavaUnavailableError):
        java_runtime.configure()


@pytest.mark.requires_java
@needs_java
@pytest.mark.parametrize("mode", [{"lattice": True}, {"stream": True}])
def test_tabula_reads_synthetic_pdf(tmp_path: Path, mode: dict[str, bool]) -> None:
    pdf = tmp_path / "consultas.pdf"
    pdf.write_bytes(make_table_pdf(HEADER, ROWS, rows_per_page=12))
    tables = tabula_runner.read_pdf_tables(pdf, pandas_options={"dtype": str}, **mode)
    assert [t.shape for t in tables] == [(12, 5), (12, 5), (6, 5)]
    assert list(tables[0].columns) == HEADER
    assert tables[0].iloc[0].tolist() == ROWS[0]
    assert tables[2].iloc[-1]["Profissional"] == "Médico Teste"  # accents survive


@pytest.mark.requires_java
@needs_java
def test_tabula_error_does_not_leak_contents(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nnot really a pdf 900000001")
    with pytest.raises(tabula_runner.TabulaError) as info:
        tabula_runner.read_pdf_tables(bad)
    assert "900000001" not in str(info.value)


# --------------------------------------------------------------------------- SClínico CSV


def _csv(tmp_path: Path, text: str, encoding: str = "utf-8") -> Path:
    path = tmp_path / "consultas.csv"
    path.write_bytes(text.encode(encoding))
    return path


def test_csv_fallback_semicolon_cp1252(tmp_path: Path) -> None:
    path = _csv(
        tmp_path,
        "Data Consulta;Nº Utente;Tipo de Consulta;Local\n"
        "15/03/2024;900000001;Domicílio;Sede\n"
        "2024-03-16;900000002;Programada;\n",
        "cp1252",
    )
    frame = sclinico_pdf.read_appointments(path)
    assert frame.columns == list(sclinico_pdf.OUTPUT_COLUMNS)
    assert frame["data"].to_list() == [dt.date(2024, 3, 15), dt.date(2024, 3, 16)]
    assert frame["utente"].to_list() == ["900000001", "900000002"]
    assert frame["tipo_consulta"].to_list() == ["Domicílio", "Programada"]
    assert frame["local"].to_list() == ["Sede", None]
    assert frame["estado"].to_list() == [None, None]  # optional columns are added empty


def test_csv_missing_required_columns(tmp_path: Path) -> None:
    path = _csv(tmp_path, "data,utente\n2024-01-02,900000001\n")
    with pytest.raises(sclinico_pdf.SclinicoReadError) as info:
        sclinico_pdf.read_appointments(path)
    assert info.value.reason == "missing_columns"
    assert "tipo_consulta" in info.value.detail


# ------------------------------------------------------------- SClínico PDF (Diogo's script)

ROW = ["07-01-2024", "11:20", "Consulta Aberta", "MARIA DOS", "900000001", "11-05-1940", "Sede",
       "Presencial", "Utente", "Presencial", "Realizado"]  # fmt: skip


def _row(**changes: str | None) -> list[str | None]:
    names = sclinico_pdf.OUTPUT_COLUMNS
    return [changes.get(n, v) for n, v in zip(names, ROW, strict=True)]


def test_assemble_joins_wrapped_names_and_drops_blank_rows() -> None:
    continuation = [None, None, None, "SANTOS SILVA", None, None, None, None, None, None, None]
    blank: list[str | None] = [None] * 11
    frame = sclinico_pdf.assemble([[_row(), continuation, blank, _row(nome="JOSÉ")]])
    assert frame["nome"].to_list() == ["Maria Dos Santos Silva", "José"]
    assert frame["data"].to_list() == [dt.date(2024, 1, 7)] * 2
    assert frame["data_nascimento"].to_list() == [dt.date(1940, 5, 11)] * 2


def test_assemble_names_10_and_11_column_pages_and_skips_others() -> None:
    ten = _row()[:10]
    other = [["Página 1 de 3", "x"]]
    frame = sclinico_pdf.assemble([[_row()], [ten], other])
    assert frame.height == 2
    assert frame["estado"].to_list() == ["Realizado", None]
    with pytest.raises(sclinico_pdf.SclinicoReadError) as info:
        sclinico_pdf.assemble([other])
    assert info.value.reason == "no_table"


@pytest.mark.parametrize(
    ("forma", "expected"),
    [
        ("Telefone Realizado", ("Telefone", "Realizado")),
        ("PresenciaRealizado", ("Presencial", "Realizado")),
        ("E-mail Realizado", ("E-mail", "Realizado")),
        ("Realizado", (None, "Realizado")),
        ("Presencial", ("Presencial", None)),
    ],
)
def test_assemble_repairs_merged_cells(forma: str, expected: tuple[str | None, str]) -> None:
    frame = sclinico_pdf.assemble([[_row(forma_marcacao=forma, estado=None)]])
    assert (frame["forma_marcacao"][0], frame["estado"][0]) == expected


def test_assemble_repairs_cut_cells() -> None:
    rows = [_row(meio_realizacao="Telefone ou"), _row(meio_realizacao="Através do")]
    frame = sclinico_pdf.assemble([rows])
    assert frame["meio_realizacao"].to_list() == ["Teleconsulta", "Secretariado"]


def test_assemble_drops_repeated_header_rows() -> None:
    header = ["Data", "Hora", "Tipo", "Nome", "Utente", "Nasc.", "Local", "Meio", "Inic.",
              "Forma", "Estado"]  # fmt: skip
    assert sclinico_pdf.assemble([[header, _row()]]).height == 1


@pytest.mark.requires_java
@needs_java
def test_sclinico_pdf_reader(tmp_path: Path) -> None:
    from tests.fixtures.make_fixtures import SCLINICO_PDF_HEADER, SCLINICO_PDF_WIDTHS

    rows = [_row(data=f"{d:02d}-01-2024") for d in range(1, 31)]
    rows[4] = _row(data="05-01-2024", forma_marcacao="Telefone Realizado", estado="")
    pdf = tmp_path / "consultas.pdf"
    lines = [[c or "" for c in r] for r in rows]
    pdf.write_bytes(make_table_pdf(SCLINICO_PDF_HEADER, lines, widths=SCLINICO_PDF_WIDTHS))
    frame = sclinico_pdf.read_appointments(pdf)
    assert frame.height == len(rows)  # every page, its header row dropped
    assert frame["data"].to_list() == [dt.date(2024, 1, d) for d in range(1, 31)]
    assert (frame["forma_marcacao"][4], frame["estado"][4]) == ("Telefone", "Realizado")


@pytest.mark.requires_java
@needs_java
def test_accents_survive_a_non_utf8_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows' Java prints to stdout in the console code page (cp1252) unless told otherwise.

    JAVA_TOOL_OPTIONS reproduces that default on any OS; tabula_runner's own options win.
    """
    monkeypatch.setenv("JAVA_TOOL_OPTIONS", "-Dstdout.encoding=windows-1252")
    pdf = tmp_path / "consultas.pdf"
    pdf.write_bytes(make_table_pdf(HEADER, ROWS, rows_per_page=40))
    (table,) = tabula_runner.read_pdf_tables(pdf, lattice=True, pandas_options={"dtype": str})
    assert table.iloc[0]["Profissional"] == "Médico Teste"
