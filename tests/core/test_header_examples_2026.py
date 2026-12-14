"""The specs accept the real MIM@UF headers of 2026 (tests/fixtures/header_examples_2026.txt).

MIM@UF changed some exports since the 2000-dated header workbook: «Flag Médico Família» now
reads «Médico Família», some doctor and exemption columns moved to «Páginas», P06.01.01.L03
gained the N2/N4/N5 pharmacological groups, P10.01.L01 «Método Contracetivo», and doctors are
also written «NOME M:00000». Older exports must keep passing too (the synthetic fixtures).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mimufs.core.discover import discover
from mimufs.core.period import Period
from mimufs.core.readers.excel import FileFormat, sniff
from mimufs.core.readers.mimuf_header import parse_filter, read_mimuf_file
from mimufs.core.specs import mimuf_specs
from mimufs.core.validation.checks import check_file
from mimufs.core.validation.context import doctor_key, same_doctor
from tests.fixtures import header_examples_2026 as hx

CODES = sorted(hx.examples())
#: issues left on purpose (none: Biometria takes any month of the period since 2026-12-14)
EXPECTED: dict[str, list[str]] = {}


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return hx.write_all(tmp_path_factory.mktemp("headers_2026"))


@pytest.mark.parametrize("code", CODES)
def test_text_export_is_read(tmp_path: Path, code: str) -> None:
    """Large exports come as tab-separated UTF-16 text. Its metadata lines hold no tab, and the
    P04.01.L01 filter alone is >20 KB: it was refused as «não é um Excel verdadeiro» (V01)."""
    path = hx.write_all(tmp_path, text=True)[code]
    assert sniff(path) is FileFormat.TEXT
    raw = read_mimuf_file(path)
    assert raw.code == code
    result = check_file(raw, mimuf_specs()[code], hx.PROJECT, path.name)
    assert [i.rule for i in result.issues] == EXPECTED.get(code, [])


def test_twelve_reports() -> None:
    assert len(CODES) == 12


@pytest.mark.parametrize("code", CODES)
def test_header_is_accepted(files: dict[str, Path], code: str) -> None:
    raw = read_mimuf_file(files[code])
    assert raw.code == code
    assert raw.code_source == "title"
    result = check_file(raw, mimuf_specs()[code], hx.PROJECT, files[code].name)
    assert [i.rule for i in result.issues] == EXPECTED.get(code, [])
    if code not in EXPECTED:
        assert result.placement.slot_keys


def test_columns_moved_to_pages_are_optional(files: dict[str, Path]) -> None:
    raw = read_mimuf_file(files["P06.01.01.L03"])
    result = check_file(raw, mimuf_specs()["P06.01.01.L03"], hx.PROJECT, "f.xls")
    data = result.bound.data
    assert "Médico" not in data.columns
    assert {"Grupo Farmoterapeutico N2/CNPEM", "Grupo Farmoterapeutico N5/CNPEM"} <= set(
        data.columns
    )


def test_icpc_sub_codes_are_list_items() -> None:
    (clause,) = parse_filter("(ICPC = K86:HTA, K86.001:HTA - GRAU 1, K87:HTA C)")
    assert clause.values == ("K86:HTA", "K86.001:HTA - GRAU 1", "K87:HTA C")


def test_icpc_set_with_sub_codes_fills_its_slot(files: dict[str, Path]) -> None:
    raw = read_mimuf_file(files["P04.01.L01"])
    assert {"K01", "K86", "S73"} <= raw.icpc_codes()
    assert not any("." in code for code in raw.icpc_codes())  # sub-codes are not set codes


@pytest.mark.parametrize(
    ("found", "name", "same"),
    [
        ("NOME MEDICO M:00001", "NOME MEDICO: M 00001", True),
        ("Nome Médico: M 00001", "NOME MEDICO", True),
        ("NOME MEDICO M:00001", "NOME MEDICO: M 00002", False),
        ("OUTRO MEDICO: M 00001", "NOME MEDICO: M 00001", False),
        ("Total", "", False),
    ],
)
def test_doctor_name_formats(found: str, name: str, same: bool) -> None:
    assert same_doctor(found, name) is same


def test_doctor_key() -> None:
    assert doctor_key("MEDICO REGISTO M:00000") == ("medico registo", "00000")
    assert doctor_key("NOME: M 01234") == ("nome", "01234")
    assert doctor_key("MEDICO ORIENTADOR") == ("medico orientador", "")


def test_discover_on_the_2026_headers(files: dict[str, Path]) -> None:
    found = discover(list(files.values()))
    assert found.units == (hx.UNIT,)
    assert found.orientador == hx.ORIENTADOR  # the «Médico Familia» page
    assert found.doctor in hx.OTHER_DOCTORS  # Médico de Registo / Médico Consulta
    assert found.periods == (Period.year(hx.YEAR),)
    assert found.recognised == 12
