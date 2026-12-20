"""D2 of Plan P03: acting_as is entered in services and selectors, never in middleware or views."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCANNED_NAMES = ("middleware.py", "views.py")


def mentions_acting_as(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "acting_as":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "acting_as":
            return True
        if isinstance(node, ast.alias) and node.name.rpartition(".")[2] == "acting_as":
            return True
    return False


def test_acting_as_is_not_used_in_middleware_or_views() -> None:
    files = sorted(
        path for name in SCANNED_NAMES for path in (REPO_ROOT / "co2platform").rglob(name)
    )
    assert files, "no middleware.py or views.py found under co2platform/"
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in files
        if mentions_acting_as(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == []
