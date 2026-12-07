from __future__ import annotations

import shlex

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--cli",
        required=True,
        help='command prefix for the implementation, e.g. "impl-claude/.venv/Scripts/immich-audit"',
    )


@pytest.fixture(scope="session")
def cli(request: pytest.FixtureRequest) -> list[str]:
    return shlex.split(str(request.config.getoption("--cli")), posix=True)
