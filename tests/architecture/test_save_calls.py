"""P02 D1: production code writes existing rows only with save(update_fields=[...]) without a
stamp column, or with QuerySet.update().

Checked per call of .save() and .asave(): update_fields must be a literal list or tuple of
strings and none of them a stamp column (04 4.7). Exceptions: save(force_insert=True) with the
literal True and nothing else, which inserts a freshly built instance; super().save(...), where an
override passes its caller's arguments on; request.session; and a form receiver (named form or
ending in _form). Migrations are not scanned: they follow the migration rule of 06 11.8 for stamps
(ML-10), not this one.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

from co2platform.platform.inventory import LATER_SPEC_TABLES, SPEC_PACKAGES
from co2platform.platform.spec import sql as spec_sql

REPO_ROOT = Path(__file__).resolve().parents[2]
SAVE_METHODS: Final = frozenset({"save", "asave"})
# Receivers that are not models: request.session.save() writes the session store, and
# form.save() runs a Django form whose model write happens inside Django and is invisible here.
ALLOWED_RECEIVERS: Final = frozenset({"session", "form"})
FORM_SUFFIX: Final = "_form"
# co2p_20 stamps these names on every table (04 4.7), plus every stamp column of the spec tables
# (spec.sql.stamp_columns; a test model outside the spec would need its own entry).
STAMP_COLUMNS: Final = frozenset({"created_at", "recorded_at", "updated_at"}).union(
    column
    for table in [
        *spec_sql.tables(SPEC_PACKAGES),
        *(t for ts in LATER_SPEC_TABLES.values() for t in ts),
    ]
    for column, _kind in spec_sql.stamp_columns(table)
)


def receiver_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def is_allowed_receiver(node: ast.expr) -> bool:
    name = receiver_name(node)
    return name is not None and (name in ALLOWED_RECEIVERS or name.endswith(FORM_SUFFIX))


def is_plain_insert(call: ast.Call) -> bool:
    """True for save(force_insert=True) with the literal True and no other argument."""
    if call.args or len(call.keywords) != 1:
        return False
    keyword = call.keywords[0]
    return (
        keyword.arg == "force_insert"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
    )


def is_super_call(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "super"
    )


def has_partial_fields(call: ast.Call) -> bool:
    """True if update_fields is a literal list or tuple of strings without a stamp column."""
    for keyword in call.keywords:
        if keyword.arg != "update_fields":
            continue
        value = keyword.value
        if not isinstance(value, ast.List | ast.Tuple):
            return False
        names = [
            element.value
            for element in value.elts
            if isinstance(element, ast.Constant) and isinstance(element.value, str)
        ]
        return len(names) == len(value.elts) and STAMP_COLUMNS.isdisjoint(names)
    return False


def full_save_lines(source: str) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr not in SAVE_METHODS:
            continue
        receiver = node.func.value
        if is_super_call(receiver) or is_allowed_receiver(receiver):
            continue
        if not (has_partial_fields(node) or is_plain_insert(node)):
            lines.append(node.lineno)
    return sorted(lines)


def test_production_code_has_no_full_save() -> None:
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{line}"
        for path in sorted((REPO_ROOT / "co2platform").rglob("*.py"))
        if "migrations" not in path.parts
        for line in full_save_lines(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_the_check_finds_every_forbidden_form() -> None:
    source = "\n".join(
        [
            "obj.save()",
            "obj.save(update_fields=fields)",
            'obj.save(update_fields=["label", "created_at"])',
            "obj.save(**kwargs)",
            "obj.asave()",
            'obj.save(update_fields=["label", name])',
            "obj.save(force_insert=flag)",
            "self.get_form().save()",
            "obj.save(force_insert=True, **kwargs)",
        ]
    )
    assert full_save_lines(source) == [1, 2, 3, 4, 5, 6, 7, 8, 9]


def test_the_check_accepts_the_allowed_forms() -> None:
    source = "\n".join(
        [
            'obj.save(update_fields=["label"])',
            'obj.asave(update_fields=("label", "kind"))',
            "super().save(*args, **kwargs)",
            "request.session.save()",
            "self.form.save()",
            'Model.objects.filter(pk=1).update(label="x")',
            "obj.save(force_insert=True)",
            "invite_form.save(commit=False)",
        ]
    )
    assert full_save_lines(source) == []


def test_stamp_columns_come_from_the_spec() -> None:
    assert {
        "created_at",
        "recorded_at",
        "updated_at",
        "occurred_at",
        "published_at",
    } <= STAMP_COLUMNS
