"""Actor (06 7.4): the role must belong to the kind of the organization; no database."""

from __future__ import annotations

import uuid

import pytest

from co2platform.platform.access import Actor, OrgKind, Role

VALID = [
    (OrgKind.OPERATOR, Role.OPERATOR_ADMIN),
    (OrgKind.OPERATOR, Role.OPERATOR_MEMBER),
    (OrgKind.SUPPLIER, Role.SUPPLIER_ADMIN),
    (OrgKind.SUPPLIER, Role.SUPPLIER_MEMBER),
]
MISMATCHED = [
    (OrgKind.OPERATOR, Role.SUPPLIER_ADMIN),
    (OrgKind.OPERATOR, Role.SUPPLIER_MEMBER),
    (OrgKind.SUPPLIER, Role.OPERATOR_ADMIN),
    (OrgKind.SUPPLIER, Role.OPERATOR_MEMBER),
]


def actor(org_kind: OrgKind, role: Role) -> Actor:
    return Actor(user_id=uuid.uuid7(), org_id=uuid.uuid7(), org_kind=org_kind, role=role)


@pytest.mark.parametrize(("org_kind", "role"), VALID)
def test_actor_takes_a_role_of_its_org_kind(org_kind: OrgKind, role: Role) -> None:
    assert actor(org_kind, role).role is role


@pytest.mark.parametrize(("org_kind", "role"), MISMATCHED)
def test_actor_refuses_a_role_of_the_other_org_kind(org_kind: OrgKind, role: Role) -> None:
    with pytest.raises(ValueError, match="does not belong to org kind"):
        actor(org_kind, role)


def test_the_cases_cover_every_combination() -> None:
    assert {*VALID, *MISMATCHED} == {(kind, role) for kind in OrgKind for role in Role}
