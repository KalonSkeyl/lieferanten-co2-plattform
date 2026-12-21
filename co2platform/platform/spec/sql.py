"""Expected database objects derived from the data model spec (04, `datamodel.py`).

Every function takes the packages (column `paket` of the spec) it should cover, so each work
package migrates and tests only its own tables. The migrations in `platform_db` contain the
generated SQL literally; `tests/integration/platform/test_db_objects.py` compares migrations,
catalog and this module.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from co2platform.platform.spec import datamodel

_TABLES: Final = cast(Mapping[str, Mapping[str, Any]], datamodel.T)
_GROUPS: Final = cast(Mapping[str, Sequence[tuple[str, ...]]], datamodel.GROUPS)
_SHORT_NAMES: Final = cast(Mapping[str, str], datamodel.KURZ)
_POLICY_CLASSES: Final = cast(Mapping[str, tuple[str, str, str | None]], datamodel.POLICY_CLASSES)
_POLICY_OF: Final = cast(Mapping[str, Sequence[str]], datamodel.POLICY_OF)
_STAMPS: Final = cast(Sequence[tuple[str, str, str, str]], datamodel.STAMPS)
_STAMP_RESET: Final = cast(Mapping[tuple[str, str], str], datamodel.STAMP_RESET)
_HELPERS: Final = cast(Sequence[tuple[str, str, str, str, str]], datamodel.HELPERS)
_GUARDS: Final = cast(Sequence[tuple[str, str, str, str, str, str]], datamodel.GUARDS)
_GUARD_TRIGGER: Final = cast(Mapping[str, str], datamodel.GUARD_TRIGGER)
_GROUP_CHECKS: Final = cast(
    Mapping[str, Sequence[str]],
    {"DS": datamodel.GDS_CHECKS, "LINE": datamodel.GLINE_CHECKS, "SITE": datamodel.GSITE_CHECKS},
)
_GROUP_CHECK: Final = re.compile(r"G-(DS|LINE|SITE)-Prüfungen ")

SEARCH_PATH: Final = "pg_catalog, public, pg_temp"
SEARCH_PATH_CONFIG: Final = f"search_path={SEARCH_PATH}"
_POLICY_HEAD: Final = re.compile(r"CREATE POLICY (\w+) ON public\.(\w+) FOR (\w+)")
_TRIGGER_BITS: Final = {
    "ROW": 1,
    "BEFORE": 2,
    "INSERT": 4,
    "DELETE": 8,
    "UPDATE": 16,
    "TRUNCATE": 32,
}


@dataclass(frozen=True)
class Function:
    """A trigger, context or helper function (04 4.7, 4.11); helpers take one uuid `p` and run
    as SECURITY DEFINER (DP-2)."""

    name: str
    returns: str
    language: str
    stable: bool
    body: str
    argument: bool = False

    @property
    def signature(self) -> str:
        return f"public.{self.name}({'uuid' if self.argument else ''})"

    def create_sql(self) -> str:
        volatility = " STABLE" if self.stable else ""
        definer = " SECURITY DEFINER" if self.argument else ""
        parameters = "p uuid" if self.argument else ""
        return (
            f"CREATE OR REPLACE FUNCTION public.{self.name}({parameters}) RETURNS {self.returns} "
            f"LANGUAGE {self.language}{volatility}{definer}\n"
            f"  SET search_path = {SEARCH_PATH} AS $${self.body}$$;"
        )

    def drop_sql(self) -> str:
        return f"DROP FUNCTION IF EXISTS {self.signature};"


@dataclass(frozen=True, order=True)
class Policy:
    table: str
    name: str
    command: str


@dataclass(frozen=True, order=True)
class Trigger:
    """A BEFORE trigger as stored in pg_trigger (name, events, columns, level, arguments)."""

    table: str
    name: str
    function: str
    events: tuple[str, ...]
    columns: tuple[str, ...] = ()
    row_level: bool = True
    args: tuple[str, ...] = ()
    when: str = ""

    @property
    def tgtype(self) -> int:
        value = _TRIGGER_BITS["BEFORE"] | (_TRIGGER_BITS["ROW"] if self.row_level else 0)
        for event in self.events:
            value |= _TRIGGER_BITS[event]
        return value

    def create_sql(self) -> str:
        events = " OR ".join(
            f"UPDATE OF {', '.join(self.columns)}" if event == "UPDATE" and self.columns else event
            for event in self.events
        )
        level = "ROW" if self.row_level else "STATEMENT"
        when = f" WHEN ({self.when})" if self.when else ""
        args = ", ".join(f"'{arg}'" for arg in self.args)
        return (
            f"CREATE TRIGGER {self.name} BEFORE {events} ON public.{self.table} "
            f"FOR EACH {level}{when} EXECUTE FUNCTION public.{self.function}({args});"
        )

    def drop_sql(self) -> str:
        return f"DROP TRIGGER IF EXISTS {self.name} ON public.{self.table};"


_STAMP_BODY: Final = """
DECLARE c text := TG_ARGV[0]; art text := TG_ARGV[1]; n jsonb := to_jsonb(NEW); o jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF art = 'b' THEN
      IF n->>c IS NOT NULL THEN RAISE EXCEPTION 'E_STAMP_ON_INSERT %', c USING ERRCODE = 'P0001'; END IF;
      RETURN NEW;
    END IF;
    RETURN jsonb_populate_record(NEW, jsonb_build_object(c, clock_timestamp()));
  END IF;
  o := to_jsonb(OLD);
  IF art = 'u' THEN RETURN jsonb_populate_record(NEW, jsonb_build_object(c, clock_timestamp())); END IF;
  IF n->c IS NOT DISTINCT FROM o->c THEN RETURN NEW; END IF;
  IF art = 'b' AND o->>c IS NULL THEN RETURN jsonb_populate_record(NEW, jsonb_build_object(c, clock_timestamp())); END IF;
  IF art = 'b' AND n->>c IS NULL AND TG_ARGV[2] = 'reset' THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'E_STAMP_FIXED %', c USING ERRCODE = 'P0001';
END """

_IMMUTABLE_BODY: Final = """
BEGIN
  RAISE EXCEPTION 'E_IMMUTABLE %', TG_TABLE_NAME USING ERRCODE = 'P0001';
END """

_NO_TRUNCATE_BODY: Final = """
BEGIN
  IF current_user = 'co2p_migrator' AND current_setting('co2p.test_flush', true) = 'on' THEN
    RETURN NULL;
  END IF;
  RAISE EXCEPTION 'E_NO_TRUNCATE %', TG_TABLE_NAME USING ERRCODE = 'P0001';
END """

FUNCTIONS: Final = (
    Function(
        "co2p_ctx_org",
        "uuid",
        "sql",
        True,
        " SELECT NULLIF(current_setting('app.org_id', true), '')::uuid ",
    ),
    Function(
        "co2p_ctx_user",
        "uuid",
        "sql",
        True,
        " SELECT NULLIF(current_setting('app.user_id', true), '')::uuid ",
    ),
    Function(
        "co2p_ctx_kind",
        "text",
        "sql",
        True,
        " SELECT NULLIF(current_setting('app.org_kind', true), '') ",
    ),
    Function(
        "co2p_ctx_role",
        "text",
        "sql",
        True,
        " SELECT NULLIF(current_setting('app.role', true), '') ",
    ),
    Function("co2p_20_stamp", "trigger", "plpgsql", False, _STAMP_BODY),
    Function("co2p_40_immutable", "trigger", "plpgsql", False, _IMMUTABLE_BODY),
    Function("co2p_41_no_truncate", "trigger", "plpgsql", False, _NO_TRUNCATE_BODY),
)


def _hash8(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]


def tables(packages: Iterable[str]) -> list[str]:
    wanted = frozenset(packages)
    return sorted(name for name, table in _TABLES.items() if table["paket"] in wanted)


def columns(table: str) -> list[tuple[str, ...]]:
    """Columns of a table with column groups (`\u2026G-VER`) expanded."""
    result: list[tuple[str, ...]] = []
    for column in _TABLES[table]["cols"]:
        if column[0].startswith("\u2026"):
            result.extend(_GROUPS[column[0][1:]])
        else:
            result.append(tuple(column))
    return result


def short_name(table: str) -> str:
    return _SHORT_NAMES.get(table, table.lower().replace("-", ""))


def _expanded_checks(table: str) -> list[str]:
    """The CHECK list of a table with the group placeholders (`G-DS-Prüfungen …`) replaced by
    the checks of the column group (04 3.1)."""
    result: list[str] = []
    for check in _TABLES[table]["checks"]:
        group = _GROUP_CHECK.match(check)
        result.extend(_GROUP_CHECKS[group.group(1)] if group else [check])
    return result


def check_constraints(table: str) -> list[tuple[str, str]]:
    """(name, condition) of every CHECK constraint, named `<short>_<hash8>_check` (04 1.3)."""
    return [
        (f"{short_name(table)}_{_hash8(check)}_check", check) for check in _expanded_checks(table)
    ]


def _index_columns(spec: str) -> list[str]:
    match = re.search(r"\(([^()]*)\)", spec.replace("((true))", "(true)"))
    if match is None:
        return []
    return [part.strip().split(" ")[0] for part in match.group(1).split(",")]


def unique_name(table: str, spec: str) -> str:
    named = re.match(r"UNIQUE INDEX (\S+)", spec)
    if named:
        return named.group(1)
    name = f"{table}_{'_'.join(_index_columns(spec))}_uniq"
    return name if len(name) <= 63 else f"{table}_{_hash8(spec)}_uniq"


def index_name(table: str, spec: str) -> str:
    if spec.startswith("UNIQUE") and not spec.startswith("UNIQUE INDEX"):
        return unique_name(table, spec)
    if spec.startswith("PRIMARY KEY"):
        return f"{table}_pkey"
    name = f"{short_name(table)}_{'_'.join(_index_columns(spec))}_idx"
    if len(name) <= 30 and " WHERE " not in spec:
        return name
    return f"{short_name(table)}_{_hash8(table + spec)}_idx"


def index_names(table: str) -> list[str]:
    """Names of all unique and plain indexes of a table, without the primary key (04 1.3)."""
    spec = _TABLES[table]
    return [
        *(unique_name(table, unique) for unique in spec["uniq"]),
        *(
            index_name(table, index)
            for index, _purpose in spec["idx"]
            if not index.startswith("PRIMARY KEY")
        ),
    ]


def _policy_text(table: str) -> list[str]:
    statements: list[str] = []
    for klass in _POLICY_OF.get(table, ()):
        text = _POLICY_CLASSES[klass][2]
        if text is None:
            continue
        for statement in text.replace("<t>", f"public.{table}").split(";"):
            if statement.strip():
                statements.append(statement.strip() + ";")
    return statements


def _policy_name(statement: str) -> str:
    head = _POLICY_HEAD.match(statement)
    if head is None:
        raise ValueError(f"unexpected policy text: {statement[:40]}")
    return head.group(1)


def rls_tables(packages: Iterable[str]) -> list[str]:
    return rls_tables_of(tables(packages))


def rls_tables_of(names: Sequence[str]) -> list[str]:
    return [table for table in names if _policy_text(table)]


def policies(packages: Iterable[str]) -> list[Policy]:
    return policies_of(tables(packages))


def policies_of(names: Sequence[str]) -> list[Policy]:
    result: list[Policy] = []
    for table in rls_tables_of(names):
        for statement in _policy_text(table):
            head = _POLICY_HEAD.match(statement)
            if head is None:
                raise ValueError(f"unexpected policy text for {table}")
            result.append(Policy(table=head.group(2), name=head.group(1), command=head.group(3)))
    return result


def policy_sql(packages: Iterable[str]) -> list[str]:
    return policy_sql_of(tables(packages))


def policy_sql_of(names: Sequence[str]) -> list[str]:
    statements: list[str] = []
    for table in rls_tables_of(names):
        statements.append(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")
        statements.extend(_policy_text(table))
    return statements


def policy_reverse_sql(packages: Iterable[str]) -> list[str]:
    return policy_reverse_sql_of(tables(packages))


def policy_reverse_sql_of(names: Sequence[str]) -> list[str]:
    statements: list[str] = []
    for table in reversed(rls_tables_of(names)):
        names = [_policy_name(statement) for statement in _policy_text(table)]
        statements.extend(
            f"DROP POLICY IF EXISTS {name} ON public.{table};" for name in reversed(names)
        )
        statements.append(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;")
    return statements


def stamp_columns(table: str) -> list[tuple[str, str]]:
    """(column, kind) stamped by co2p_20: STAMPS plus every `recorded_at`, `created_at`,
    `updated_at` and every `timezone.now` default (04 4.7; kind a, b or u)."""
    found = {column: kind for name, column, kind, _source in _STAMPS if name == table}
    for column in columns(table):
        name, data_type, default = column[0], column[1], column[3]
        if data_type == "timestamptz" and (
            "timezone.now" in default or name in ("recorded_at", "created_at", "updated_at")
        ):
            found.setdefault(name, "u" if name == "updated_at" else "a")
    return list(found.items())


def immutable_tables(packages: Iterable[str]) -> list[str]:
    return immutable_tables_of(tables(packages))


def immutable_tables_of(names: Sequence[str]) -> list[str]:
    """co2p_40 and co2p_41: every `runs_*` table except `runs_run_batch`, plus `audit_event` (04 4.7)."""
    return [
        table
        for table in names
        if table == "audit_event" or (table.startswith("runs_") and table != "runs_run_batch")
    ]


def _stamp_trigger(table: str, column: str, kind: str) -> Trigger:
    name = f"co2p_20_stamp_{column}"
    if kind == "a":
        return Trigger(
            table, name, "co2p_20_stamp", ("INSERT", "UPDATE"), (column,), args=(column, "a")
        )
    if kind == "u":
        return Trigger(table, name, "co2p_20_stamp", ("INSERT", "UPDATE"), args=(column, "u"))
    reset = ("reset",) if (table, column) in _STAMP_RESET else ()
    return Trigger(
        table, name, "co2p_20_stamp", ("INSERT", "UPDATE"), (column,), args=(column, "b", *reset)
    )


def triggers(packages: Iterable[str]) -> list[Trigger]:
    return triggers_of(tables(packages))


def triggers_of(names: Sequence[str]) -> list[Trigger]:
    """co2p_20, co2p_40 and co2p_41 of the tables; the guards come from guard_triggers_of."""
    immutable = set(immutable_tables_of(names))
    result: list[Trigger] = []
    for table in names:
        result.extend(_stamp_trigger(table, column, kind) for column, kind in stamp_columns(table))
        if table in immutable:
            result.append(
                Trigger(
                    table, f"co2p_40_immutable_{table}", "co2p_40_immutable", ("UPDATE", "DELETE")
                )
            )
            result.append(
                Trigger(
                    table,
                    f"co2p_41_no_truncate_{table}",
                    "co2p_41_no_truncate",
                    ("TRUNCATE",),
                    row_level=False,
                )
            )
    return result


def trigger_migration_sql(packages: Iterable[str]) -> list[str]:
    return [*(f.create_sql() for f in FUNCTIONS), *(t.create_sql() for t in triggers(packages))]


def trigger_migration_reverse_sql(packages: Iterable[str]) -> list[str]:
    return [
        *(t.drop_sql() for t in reversed(triggers(packages))),
        *(f.drop_sql() for f in reversed(FUNCTIONS)),
    ]


_HELPER_CALL: Final = re.compile(r"public\.(co2p_[a-z0-9_]+)\(")
_MACRO: Final = re.compile(r"\b(CNT|ONE|MAX)\(")
_GUARD_RETURN: Final = {"I": "NEW", "U": "NEW", "D": "OLD"}
APP_ONLY: Final = "current_user = 'co2p_app'"


def _guards_of(names: Sequence[str]) -> list[tuple[str, str, str, str, str, str]]:
    wanted = set(names)
    return [guard for guard in _GUARDS if guard[1] in wanted and guard[2] in _GUARD_RETURN]


def _child_query(macro: str, argument: str) -> str:
    """CNT(t.fk [WHERE …]) count, ONE(t.fk, column) smallest and MAX(t.fk, column) largest value
    of the child rows `c` of `x` (macros of 04 4.7)."""
    if macro == "CNT":
        reference, _, condition = argument.partition(" WHERE ")
        selected = "count(*)"
    else:
        reference, _, column = argument.partition(", ")
        selected = f"{'min' if macro == 'ONE' else 'max'}(c.{column})"
        condition = ""
    table, _, key = reference.partition(".")
    extra = f" AND ({condition})" if condition else ""
    return f"(SELECT {selected} FROM public.{table} c WHERE c.{key} = x.id{extra})"  # noqa: S608 - spec text, no input


def _closing(text: str, start: int) -> int:
    """Index of the bracket that closes the one opened just before `start`."""
    depth = 0
    for index in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if depth < 0:
            return index
    raise ValueError(f"unbalanced macro in {text!r}")


def expand_macros(expression: str) -> str:
    """The expression of a helper with every macro replaced by its subquery."""
    while match := _MACRO.search(expression):
        end = _closing(expression, match.end())
        query = _child_query(match.group(1), expression[match.end() : end])
        expression = expression[: match.start()] + query + expression[end + 1 :]
    return expression


def _called_helpers(names: Sequence[str]) -> set[str]:
    """Helpers the guards of the tables call, with the helpers those helpers call (04 4.7)."""
    expressions = {name: expression for name, _returns, _table, expression, _ in _HELPERS}
    todo = [name for guard in _guards_of(names) for name in _HELPER_CALL.findall(guard[3])]
    called: set[str] = set()
    while todo:
        name = todo.pop()
        if name in called or name not in expressions:
            continue
        called.add(name)
        todo.extend(_HELPER_CALL.findall(expressions[name]))
    return called


def helper_functions_of(names: Sequence[str]) -> list[Function]:
    """Helpers of 04 4.7 that the row guards of the tables call, in spec order (a helper comes
    after the helpers it calls); one row `x`, its children `c`, no RLS, no lock."""
    called = _called_helpers(names)
    result: list[Function] = []
    for name, returns, table, expression, scope in _HELPERS:
        if name not in called:
            continue
        where = f" AND {datamodel.ORG_FILTER}" if scope == "org" else ""
        body = f" SELECT {expand_macros(expression)} FROM public.{table} x WHERE x.id = p{where} "  # noqa: S608 - spec text, no input
        result.append(Function(name, returns, "sql", False, body, argument=True))
    return result


def guard_functions_of(names: Sequence[str]) -> list[Function]:
    """co2p_45, co2p_46 and co2p_50 (04 4.7): one function per table and event, every rule of
    spec.GUARDS in it; P0001 with the condition code and the rule number in DETAIL."""
    grouped: dict[tuple[str, str], list[tuple[str, str, str, str, str, str]]] = {}
    for guard in _guards_of(names):
        grouped.setdefault((guard[1], guard[2]), []).append(guard)
    result: list[Function] = []
    for (table, event), rules in grouped.items():
        checks = " ".join(
            f"IF ({condition}) IS NOT TRUE THEN RAISE EXCEPTION '{code}' USING ERRCODE = 'P0001',"
            f" DETAIL = '{number}'; END IF; /* {meaning} */"
            for number, _table, _event, condition, code, meaning in rules
        )
        body = f" BEGIN {checks} RETURN {_GUARD_RETURN[event]} ; END "
        result.append(
            Function(f"{_GUARD_TRIGGER[event]}_{table}", "trigger", "plpgsql", False, body)
        )
    return result


def guard_triggers_of(names: Sequence[str]) -> list[Trigger]:
    events = {"co2p_45": "INSERT", "co2p_46": "DELETE", "co2p_50": "UPDATE"}
    result: list[Trigger] = []
    for function in guard_functions_of(names):
        table = function.name.split("_guard_", 1)[1]
        event = events[function.name[:7]]
        result.append(Trigger(table, function.name, function.name, (event,), when=APP_ONLY))
    return result


def functions_of(names: Sequence[str], *, earlier: Sequence[str] = ()) -> list[Function]:
    """Helpers and guards of the tables; helpers that a migration of the `earlier` tables
    created already stay there, so rolling back one migration keeps the guards of the earlier
    ones working (Plan P08 D2)."""
    created = {helper.name for helper in helper_functions_of(earlier)} if earlier else set()
    helpers = [helper for helper in helper_functions_of(names) if helper.name not in created]
    return [*helpers, *guard_functions_of(names)]


def table_migration_sql(names: Sequence[str], *, earlier: Sequence[str] = ()) -> list[str]:
    """One platform_db migration for tables of a later package (Plan P06a D2): policies, helpers
    with their rights, guard functions, then stamp and guard triggers. `earlier` are the tables
    of the later migrations before this one."""
    functions = functions_of(names, earlier=earlier)
    helpers = [function for function in functions if function.argument]
    grants = (
        [
            f"REVOKE ALL ON FUNCTION {', '.join(h.signature for h in helpers)} FROM PUBLIC;",
            f"GRANT EXECUTE ON FUNCTION {', '.join(h.signature for h in helpers)} TO co2p_app;",
        ]
        if helpers
        else []
    )
    return [
        *policy_sql_of(names),
        *(function.create_sql() for function in functions),
        *grants,
        *(trigger.create_sql() for trigger in [*triggers_of(names), *guard_triggers_of(names)]),
    ]


def table_migration_reverse_sql(names: Sequence[str], *, earlier: Sequence[str] = ()) -> list[str]:
    return [
        *(t.drop_sql() for t in reversed([*triggers_of(names), *guard_triggers_of(names)])),
        *(function.drop_sql() for function in reversed(functions_of(names, earlier=earlier))),
        *policy_reverse_sql_of(names),
    ]
