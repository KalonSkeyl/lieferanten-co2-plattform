"""Import contracts of 06 5.4 for the modules that exist in P01 (P01 D12)."""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_CONTRACTS = {
    "module-layers",
    "accounts-internals",
    "audit-internals",
    "runs-internals",
    "reporting-internals",
    "staging-internals",
    "pure-domain",
    "no-psycopg-outside-platform",
}
LAYERS = [
    "co2platform.config",
    "co2platform.reporting",
    "co2platform.runs",
    "co2platform.suppliers",
    "co2platform.erp",
    "co2platform.factors",
    "co2platform.accounts",
    "co2platform.audit",
    "co2platform.platform",
    "co2platform.calc",
]


def contracts() -> list[dict[str, Any]]:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    result: list[dict[str, Any]] = data["tool"]["importlinter"]["contracts"]
    return result


def test_p01_contracts_are_configured() -> None:
    assert {contract["id"] for contract in contracts()} == EXPECTED_CONTRACTS


def test_layers_follow_06() -> None:
    layers = next(c for c in contracts() if c["id"] == "module-layers")["layers"]
    assert layers == LAYERS


def test_lint_imports_keeps_every_contract() -> None:
    result = subprocess.run(
        ["lint-imports"],  # noqa: S607
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Contracts: 8 kept, 0 broken." in result.stdout
