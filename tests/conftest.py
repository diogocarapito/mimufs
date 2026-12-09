from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.fixtures import broken, make_fixtures

# Qt widget tests never need a display (CI runners have none on Linux).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def header_example_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each sheet of docs/reference/MIMUF_Header_examples.xlsx as its own .xls file."""
    return make_fixtures.split_header_examples(tmp_path_factory.mktemp("headers"))


@pytest.fixture(scope="session")
def header_example_rows() -> dict[str, list[list[object]]]:
    return make_fixtures.header_example_rows()


@pytest.fixture(scope="session")
def synthetic_fixtures(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, make_fixtures.Fixture]:
    """Every synthetic fixture (valid files per slot, variants, SClínico), generated once."""
    return make_fixtures.generate(tmp_path_factory.mktemp("synthetic"))


#: a second unit for multi-unit projects (PRD §6.2)
OTHER_UNIT = "UCSP Sintética Norte"


@pytest.fixture(scope="session")
def other_unit_fixtures(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, make_fixtures.Fixture]:
    """The same synthetic set, exported for :data:`OTHER_UNIT`."""
    return make_fixtures.generate(tmp_path_factory.mktemp("other_unit"), unit=OTHER_UNIT)


@pytest.fixture(scope="session")
def broken_scenarios(tmp_path_factory: pytest.TempPathFactory) -> dict[str, broken.Scenario]:
    """Deliberately broken fixtures, one per check (M1), generated once."""
    return broken.generate_scenarios(tmp_path_factory.mktemp("broken"))
