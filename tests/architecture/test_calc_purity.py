"""06 5.5 Nr. 1: co2platform.calc stays pure (no Django, DB, IO, clock, random, float)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

CALC = Path(__file__).resolve().parents[2] / "co2platform" / "calc"
ALLOWED = frozenset(
    {
        "__future__",
        "collections",
        "collections.abc",
        "dataclasses",
        "datetime",
        "decimal",
        "enum",
        "functools",
        "itertools",
        "operator",
        "typing",
        "uuid",
    }
)
TYPES_ONLY = {"datetime": {"date", "datetime", "timedelta", "UTC"}, "uuid": {"UUID"}}
FORBIDDEN_CALLS = frozenset({"float", "print", "open", "input"})
FORBIDDEN_ATTRIBUTES = frozenset({"today", "now", "utcnow", "uuid1", "uuid4", "uuid7"})


def violations(tree: ast.AST) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name not in ALLOWED]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if (
                node.level == 0
                and module not in ALLOWED
                and not module.startswith("co2platform.calc")
            ):
                found.append(module)
            allowed_names = TYPES_ONLY.get(module)
            if allowed_names is not None:
                found += [f"{module}.{a.name}" for a in node.names if a.name not in allowed_names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, float):
            found.append(f"float literal {node.value!r}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in FORBIDDEN_CALLS:
                found.append(f"{node.func.id}()")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRIBUTES:
            found.append(f".{node.attr}")
    return found


@pytest.mark.parametrize("path", sorted(CALC.glob("*.py")), ids=lambda p: p.name)
def test_calc_module_is_pure(path: Path) -> None:
    assert violations(ast.parse(path.read_text(encoding="utf-8"))) == []


@pytest.mark.parametrize(
    "source",
    [
        "import django",
        "from os import path",
        "x = 0.5",
        "float('1')",
        "print(1)",
        "from datetime import datetime\nd = datetime.now()",
        "import random",
        "from uuid import uuid4",
    ],
)
def test_checker_finds_each_kind_of_violation(source: str) -> None:
    assert violations(ast.parse(source)) != []
