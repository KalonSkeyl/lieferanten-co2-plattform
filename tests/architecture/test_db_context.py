"""06 8.1 and P02 D2: one module writes app.* and the transaction settings.

Scanned: every .py file under co2platform/, migrations included. Migrations and the spec SQL may
only read a key, in the context functions (current_setting). No file sets anything session-wide
(connections are reused for CONN_MAX_AGE); db_context.py sets only with is_local = true. Only
access.py calls the context setters; everyone else goes through acting_as. Not scanned: tests.
The P01 catalog tests set a context by hand on purpose, because they test the database objects
without platform code; the probe tests go through acting_as.

The check reads string constants and calls from the syntax tree, so comments and docstrings do
not match. It does not see a key assembled at run time (for example by concatenation).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_CONTEXT: Final = "co2platform/platform/db_context.py"
ACCESS: Final = "co2platform/platform/access.py"
SPEC_PROSE: Final = "co2platform/platform/spec/datamodel.py"  # prose of the spec, no SQL
SET_CONFIG: Final = re.compile(r"\bset_config\s*\(", re.IGNORECASE)
SET_LOCAL: Final = re.compile(r"\bSET\s+LOCAL\b", re.IGNORECASE)
APP_KEY: Final = re.compile(r"\bapp\.(?:org_|role|user_)")
# Session-wide settings outlive the transaction on a reused connection (CONN_MAX_AGE).
SESSION_WIDE: Final = re.compile(
    r"\bSET\s+(?:SESSION\s+)?ROLE\b|\bSET\s+SESSION\b|\bUPDATE\s+(?:pg_catalog\.)?pg_settings\b",
    re.IGNORECASE,
)
# A string that starts with SET or RESET; SET LOCAL has its own check, SET CONSTRAINTS ends with
# the transaction, SET search_path is the attribute of a function definition. Case-sensitive, so
# the SET of an UPDATE in lowercase prose does not match either.
SESSION_STATEMENT: Final = re.compile(
    r"^\s*(?:SET\s+(?!CONSTRAINTS\b|LOCAL\b|search_path\b)|RESET\b)"
)
# set_config(name, value, is_local) in db_context.py; the last argument must be true.
SET_CONFIG_CALL: Final = re.compile(r"\bset_config\s*\(([^()]*)\)", re.IGNORECASE)
LOCAL_ARGUMENT: Final = re.compile(r",\s*true\s*$", re.IGNORECASE)
# Only access.py may call these; everyone else goes through acting_as (Review P02 F1).
CONTEXT_SETTERS: Final = frozenset({"set_db_context", "bind_actor", "_bind_actor"})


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


def string_constants(source: str) -> list[ast.Constant]:
    """String constants without docstrings."""
    tree = ast.parse(source)
    skipped = docstring_ids(tree)
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    ]


def session_findings(node: ast.Constant) -> list[str]:
    text = str(node.value)
    found: list[str] = []
    if SESSION_WIDE.search(text):
        found.append(f"{node.lineno}: session-wide setting in a string")
    if SESSION_STATEMENT.search(text):
        found.append(f"{node.lineno}: SET or RESET statement in a string")
    return found


def db_context_findings(source: str) -> list[str]:
    """db_context.py: every set_config is transaction-local, nothing is session-wide."""
    found: list[str] = []
    for node in string_constants(source):
        text = str(node.value)
        found.extend(session_findings(node))
        for start in SET_CONFIG.finditer(text):
            call = SET_CONFIG_CALL.match(text, start.start())
            if call is None or not LOCAL_ARGUMENT.search(call.group(1)):
                found.append(f"{node.lineno}: set_config without is_local true")
    return found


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
            found.extend(session_findings(node))
        elif isinstance(node, ast.Call) and call_name(node) == "set_config":
            found.append(f"{node.lineno}: call of set_config")
    return found


def context_setter_calls(source: str) -> list[int]:
    return sorted(
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and call_name(node) in CONTEXT_SETTERS
    )


def foreign_setter_callers(sources: Mapping[str, str]) -> set[str]:
    """Repo-relative paths other than access.py that call a context setter."""
    return {
        name for name, source in sources.items() if name != ACCESS and context_setter_calls(source)
    }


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


def test_only_access_calls_the_context_setters() -> None:
    sources = {relative(path): path.read_text(encoding="utf-8") for path in production_files()}
    assert foreign_setter_callers(sources) == set()


def test_the_setter_check_finds_every_name() -> None:
    source = "\n".join(
        [
            "with bind_actor(x):",
            "    pass",
            "access._bind_actor(x)",
            "set_db_context(None)",
            "with acting_as(x):",
            "    pass",
        ]
    )
    assert context_setter_calls(source) == [1, 3, 4]


def test_the_setter_check_flags_a_foreign_file_only() -> None:
    sources = {
        "co2platform/reporting/views.py": "with bind_actor(x):\n    pass",
        ACCESS: "with _bind_actor(actor):\n    set_db_context(outer)",
    }
    assert foreign_setter_callers(sources) == {"co2platform/reporting/views.py"}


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


def test_the_check_finds_session_wide_settings() -> None:
    source = "\n".join(
        [
            "cursor.execute('SET ROLE co2p_migrator')",
            "cursor.execute('set session statement_timeout = 0')",
            "cursor.execute(\"UPDATE pg_catalog.pg_settings SET setting = '0' WHERE name = 'x'\")",
            "cursor.execute('SET lock_timeout = 0')",
            "cursor.execute('RESET ALL')",
        ]
    )
    assert {finding.split(":")[0] for finding in findings(source)} == {"1", "2", "3", "4", "5"}


def test_the_check_allows_update_set_and_function_search_path() -> None:
    source = "\n".join(
        [
            "cursor.execute('UPDATE public.x SET label = %s')",
            "SQL = '  SET search_path = pg_catalog'",
            "cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')",
        ]
    )
    assert findings(source) == []


def test_db_context_sets_only_transaction_local_values() -> None:
    source = (REPO_ROOT / DB_CONTEXT).read_text(encoding="utf-8")
    assert SET_CONFIG.search(source)
    assert db_context_findings(source) == []


def test_the_db_context_check_finds_session_wide_forms() -> None:
    source = "\n".join(
        [
            "cursor.execute(\"SELECT set_config('lock_timeout', %s, false)\")",
            "cursor.execute(\"SELECT set_config('a', %s, true), set_config('b', %s, false)\")",
            "cursor.execute(\"SELECT set_config('a', %s, is_local)\")",
            "cursor.execute('SET SESSION ROLE co2p_migrator')",
            "cursor.execute(\"SELECT set_config('a', %s, true), set_config('b', %s, true)\")",
        ]
    )
    assert {finding.split(":")[0] for finding in db_context_findings(source)} == {
        "1",
        "2",
        "3",
        "4",
    }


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
