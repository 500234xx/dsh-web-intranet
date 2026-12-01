from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "deploy" / "platform"))

_CUSTOM_MARKERS: tuple[str, ...] = (
    "unit: fast pure-Python / Node / SQLite unit tests (no Docker stack required)",
    "contract: foundation contract tests (plugins manifest, five-stack CLI, downstream scenario APIs)",
    "migration: Alembic schema convergence and cross-version migration tests",
    "smoke: core E2E smoke subset",
    "e2e: full Docker Compose end-to-end tests",
    "linux_only: tests requiring Linux/POSIX shell execution or POSIX permission semantics",
    "py312_only: tests requiring Python 3.12+ PEP 701 syntax",
)


def pytest_configure(config: pytest.Config) -> None:
    existing = {m.split(":", 1)[0].strip() for m in config.getini("markers")}
    for marker in _CUSTOM_MARKERS:
        name = marker.split(":", 1)[0].strip()
        if name not in existing:
            config.addinivalue_line("markers", marker)


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    skip_linux = pytest.mark.skip(reason="Linux/POSIX only")
    skip_py312 = pytest.mark.skip(reason="Requires Python 3.12+ PEP 701 syntax")

    for item in items:
        filename = Path(str(item.fspath)).name
        if "unit" not in item.keywords:
            item.add_marker(pytest.mark.unit)
        if filename == "test_contracts.py" and "contract" not in item.keywords:
            item.add_marker(pytest.mark.contract)
        if (
            filename == "test_alembic_schema_convergence.py"
            or item.name.startswith("test_migration_")
        ) and "migration" not in item.keywords:
            item.add_marker(pytest.mark.migration)

        if "linux_only" in item.keywords and sys.platform == "win32":
            item.add_marker(skip_linux)
        if "py312_only" in item.keywords and sys.version_info < (3, 12):
            item.add_marker(skip_py312)
