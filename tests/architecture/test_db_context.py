"""06 8.1 and P02 D2: one module writes app.* and the transaction settings.

Scanned: every .py file under co2platform/, migrations included. Migrations and the spec SQL may
only read a key, in the context functions (current_setting). Not scanned: tests. The P01 catalog
tests set a context by hand on purpose, because they test the database objects without platform
code; the probe tests go through acting_as.

The check reads string constants and calls from the syntax tree, so comments and docstrings do
not match. It does not see a key assembled at run time (for example by concatenation).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Final

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_CONTEXT: Final = "co2platform/platform/db_context.py"
ACCESS: Final = "co2platform/platform/access.py"
SPEC_PROSE: Final = "co2platform/platform/spec/datamodel.py"  # prose of the spec, no SQL
SET_CONFIG: Final = re.compile(r"\bset_config\s*\(", re.IGNORECASE)
SET_LOCAL: Final = re.compile(r"\bSET\s+LOCAL\b", re.IGNORECASE)
APP_KEY: Final = re.compile(r"\bapp\.(?:org_|role|user_)")


def docstring_ids(tree: ast.AST) -> set[int]:
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skipped.add(id(first.value))
    return skipped


def call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def findings(source: str, *, spec_prose: bool = False) -> list[str]:
    """Findings as "line: what"; empty for a file that may stay."""
    tree = ast.parse(source)
    skipped = docstring_ids(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in skipped:
                continue
            text = node.value
            if SET_CONFIG.search(text):
                found.append(f"{node.lineno}: set_config in a string")
            if SET_LOCAL.search(text):
                found.append(f"{node.lineno}: SET LOCAL in a string")
            if APP_KEY.search(text) and "current_setting(" not in text and not spec_prose:
                found.append(f"{node.lineno}: app.* key outside a current_setting read")
        elif isinstance(node, ast.Call) and call_name(node) == "set_config":
            found.append(f"{node.lineno}: call of set_config")
    return found


def set_db_context_calls(source: str) -> list[int]:
    return sorted(
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and call_name(node) == "set_db_context"
    )


def production_files() -> list[Path]:
    return sorted((REPO_ROOT / "co2platform").rglob("*.py"))


def relative(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def test_only_db_context_writes_database_settings() -> None:
    offenders = [
        f"{relative(path)}:{finding}"
        for path in production_files()
        if relative(path) != DB_CONTEXT
        for finding in findings(
            path.read_text(encoding="utf-8"), spec_prose=relative(path) == SPEC_PROSE
        )
    ]
    assert offenders == []


def test_only_access_calls_set_db_context() -> None:
    callers = {
        relative(path)
        for path in production_files()
        if set_db_context_calls(path.read_text(encoding="utf-8"))
    }
    assert callers - {ACCESS} == set()


def test_the_check_finds_the_forbidden_forms() -> None:
    source = "\n".join(
        [
            "cursor.execute(\"SELECT set_config ('app.org_id', %s, true)\")",
            "cursor.execute('SET LOCAL ROLE x')",
            "KEY = 'app.role'",
            "set_config('statement_timeout', '1', True)",
        ]
    )
    assert {finding.split(":")[0] for finding in findings(source)} == {"1", "2", "3", "4"}


def test_the_check_ignores_comments_docstrings_reads_and_spec_prose() -> None:
    source = "\n".join(
        [
            '"""Mentions set_config( and SET LOCAL in the module docstring."""',
            "# set_config('app.org_id', 'x', true) in a comment",
            "def read() -> str:",
            '    """Docstring with app.org_id."""',
            "    return \"SELECT NULLIF(current_setting('app.org_id', true), '')::uuid\"",
        ]
    )
    assert findings(source) == []
    prose = "TEXT = 'created_by = app.user_id'"
    assert findings(prose, spec_prose=True) == []
    assert len(findings(prose)) == 1
