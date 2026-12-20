"""Migration operations for rights and CHECK constraints (06 8.2 Nr. 1-3, 04 1.3); no database."""

from __future__ import annotations

import pytest

from co2platform.platform.migration_ops import (
    add_check_constraints,
    grant_app_rights,
    grant_schema_usage,
    same_org_fk,
)


def test_grant_app_rights_builds_grant_and_revoke() -> None:
    operation = grant_app_rights("audit_event", ["INSERT", "SELECT"])
    assert operation.sql == ["GRANT SELECT, INSERT ON TABLE public.audit_event TO co2p_app;"]
    assert operation.reverse_sql == [
        "REVOKE SELECT, INSERT ON TABLE public.audit_event FROM co2p_app;"
    ]


def test_grant_app_rights_supports_column_updates() -> None:
    operation = grant_app_rights("probe", ["SELECT"], update_columns=["lock_anchor"])
    assert operation.sql == [
        "GRANT SELECT, UPDATE (lock_anchor) ON TABLE public.probe TO co2p_app;"
    ]


@pytest.mark.parametrize(
    ("table", "privileges", "columns"),
    [
        ("audit_event; DROP TABLE x", ["SELECT"], ()),
        ("audit_event", ["TRUNCATE"], ()),
        ("audit_event", [], ()),
        ("audit_event", ["UPDATE"], ("status",)),
    ],
)
def test_grant_app_rights_rejects_invalid_input(
    table: str, privileges: list[str], columns: tuple[str, ...]
) -> None:
    with pytest.raises(ValueError, match=r"identifier|privileges|UPDATE"):
        grant_app_rights(table, privileges, update_columns=columns)


def test_grant_schema_usage_builds_grant_and_revoke() -> None:
    operation = grant_schema_usage()
    assert operation.sql == ["GRANT USAGE ON SCHEMA public TO co2p_app;"]
    assert operation.reverse_sql == ["REVOKE USAGE ON SCHEMA public FROM co2p_app;"]


def test_add_check_constraints_builds_add_and_reverse_drop() -> None:
    operation = add_check_constraints(
        "audit_event", [("aud_one_check", "CHECK (x > 0)"), ("aud_two_check", "CHECK (y > 0)")]
    )
    assert operation.sql == [
        "ALTER TABLE public.audit_event ADD CONSTRAINT aud_one_check CHECK (x > 0);",
        "ALTER TABLE public.audit_event ADD CONSTRAINT aud_two_check CHECK (y > 0);",
    ]
    assert operation.reverse_sql == [
        "ALTER TABLE public.audit_event DROP CONSTRAINT IF EXISTS aud_two_check;",
        "ALTER TABLE public.audit_event DROP CONSTRAINT IF EXISTS aud_one_check;",
    ]


def test_add_check_constraints_rejects_other_conditions() -> None:
    with pytest.raises(ValueError, match="not a CHECK condition"):
        add_check_constraints("audit_event", [("aud_bad_check", "UNIQUE (x)")])


def test_same_org_fk_builds_a_composite_key_and_its_drop() -> None:
    operation = same_org_fk(
        "probe_record", "parent_id", "probe_parent", name="probe_record_parent_same_org_fk"
    )
    assert operation.sql == [
        "ALTER TABLE public.probe_record ADD CONSTRAINT probe_record_parent_same_org_fk"
        " FOREIGN KEY (supplier_org_id, parent_id)"
        " REFERENCES public.probe_parent (supplier_org_id, id);"
    ]
    assert operation.reverse_sql == [
        "ALTER TABLE public.probe_record DROP CONSTRAINT IF EXISTS probe_record_parent_same_org_fk;"
    ]


def test_same_org_fk_rejects_a_non_identifier() -> None:
    with pytest.raises(ValueError, match="not a plain SQL identifier"):
        same_org_fk("probe_record", "parent_id; DROP", "probe_parent", name="x_fk")
