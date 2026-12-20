"""Role guard of 06 8.2 and ML-21: (a) default is clean, (b) owner is reported, also after
SET ROLE, (d) member_of_owner is a finding. (c) and /readyz/ come with P03 (P02 D13)."""

from __future__ import annotations

import logging

import pytest
from django.db import connections, transaction

from co2platform.platform.db_guard import (
    DatabaseRoleViolation,
    problems_from_row,
    require_app_role,
    require_owner_role,
    role_problems,
)
from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE, OWNER_ALIAS

pytestmark = pytest.mark.django_db(transaction=True)
logger = logging.getLogger(__name__)
OWNER_FINDINGS = {"is_app_role", "owns_or_member_of_owner"}


def problems(alias: str) -> list[str]:
    with connections[alias].cursor() as cursor:
        return role_problems(cursor)


def test_app_connection_has_no_problem() -> None:
    assert problems(APP_ALIAS) == []


def test_owner_connection_is_reported() -> None:
    found = set(problems(OWNER_ALIAS))
    logger.info("ML-21 member_of_owner=%s", "member_of_owner" in found)
    assert OWNER_FINDINGS <= found <= OWNER_FINDINGS | {"member_of_owner"}


def test_owner_after_set_role_also_reports_no_set_role() -> None:
    with transaction.atomic(using=OWNER_ALIAS), connections[OWNER_ALIAS].cursor() as cursor:
        cursor.execute(f"SET LOCAL ROLE {APP_ROLE}")
        found = set(role_problems(cursor))
    assert OWNER_FINDINGS | {"no_set_role"} <= found


def test_member_of_owner_is_a_finding() -> None:
    assert problems_from_row((APP_ROLE, APP_ROLE, False, False, True, False)) == ["member_of_owner"]


def test_require_app_role_passes_for_the_test_connection() -> None:
    require_app_role()


def test_require_owner_role_refuses_the_app_role() -> None:
    with pytest.raises(DatabaseRoleViolation, match="is_owner_role"):
        require_owner_role()
