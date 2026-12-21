"""Rights matrix of 02 7 as data (06 7.2 Nr. 5): exact cells, deny by default, logged refusal."""

from __future__ import annotations

import logging
import uuid

import pytest

from co2platform.accounts.policy import authorize, can, matrix, parse_matrix
from co2platform.platform.access import Actor, OrgKind, Role
from co2platform.platform.errors import Forbidden
from co2platform.platform.logging import FIELDS_ATTRIBUTE

INVITE = ("SETUP", "SUPR", "ACT", "NOADM", "FIRST", "NDUP", "NCONF")
IMPORT_APPLY = ("OWNSTG", "FROM", "NEXP")
ORG: tuple[str, ...] = ("ORG",)
ORG_EDIT: tuple[str, ...] = ("ORG", "EDIT")
ORG_FLD: tuple[str, ...] = ("ORG", "FLD")
SUPPLIERS_ORG = {Role.SUPPLIER_ADMIN: ORG, Role.SUPPLIER_MEMBER: ORG}
SUPPLIERS_EDIT = {Role.SUPPLIER_ADMIN: ORG_EDIT, Role.SUPPLIER_MEMBER: ORG_EDIT}
ORG_OPEN: tuple[str, ...] = ("ORG", "OPEN")
SUBMIT: tuple[str, ...] = ("ORG", "DRAFT", "COMPLETE")
EXPECTED: dict[str, dict[Role, tuple[str, ...]]] = {
    "RZ-02": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-04": {Role.OPERATOR_ADMIN: ("IMP",), Role.OPERATOR_MEMBER: ("IMP",)},
    "RZ-05": {Role.OPERATOR_ADMIN: ()},
    "RZ-33": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-35": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-98": {Role.OPERATOR_ADMIN: IMPORT_APPLY, Role.OPERATOR_MEMBER: IMPORT_APPLY},
    "RZ-99": {Role.OPERATOR_ADMIN: IMPORT_APPLY, Role.OPERATOR_MEMBER: IMPORT_APPLY},
    "RZ-03": {Role.OPERATOR_ADMIN: ()},
    "RZ-16": {Role.OPERATOR_ADMIN: INVITE, Role.OPERATOR_MEMBER: INVITE},
    "RZ-17": {Role.OPERATOR_ADMIN: ("ACT", "SETUP", "NOADM", "NDUP", "NCONF")},
    "RZ-101": {Role.OPERATOR_ADMIN: IMPORT_APPLY},
    "RZ-24": {role: ("SELF",) for role in Role},
    "RZ-79": {Role.OPERATOR_ADMIN: ()},
    "RZ-81": {Role.OPERATOR_ADMIN: ()},
    "RZ-104": {Role.OPERATOR_ADMIN: ("OWNSTG", "FROM", "NEXP")},
    "RZ-92": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-93": {Role.OPERATOR_ADMIN: ()},
    "RZ-112": {Role.OPERATOR_ADMIN: ()},
    "RZ-78": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-80": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-96": {Role.OPERATOR_ADMIN: ("FSDRAFT",)},
    "RZ-82": {Role.OPERATOR_ADMIN: ("FSPUB",)},
    "RZ-06": {Role.OPERATOR_ADMIN: ("FROM",)},
    "RZ-09": {Role.OPERATOR_ADMIN: ("FLD",)},
    "RZ-12": {Role.OPERATOR_ADMIN: ("FROM", "NSELF", "LAST")},
    "RZ-13": {Role.OPERATOR_ADMIN: ("FROM",)},
    "RZ-14": {Role.OPERATOR_ADMIN: ("FROM", "LAST")},
    "RZ-15": {
        Role.OPERATOR_ADMIN: ("FLD",),
        Role.OPERATOR_MEMBER: ("FLD",),
        Role.SUPPLIER_ADMIN: ("ORG", "FLD"),
        Role.SUPPLIER_MEMBER: ("ORG", "FLD"),
    },
    "RZ-19": {
        Role.OPERATOR_ADMIN: ("FROM",),
        Role.SUPPLIER_ADMIN: ("ORG", "FROM", "NSELF", "LAST"),
    },
    "RZ-20": {Role.OPERATOR_ADMIN: ("FROM",), Role.SUPPLIER_ADMIN: ("ORG", "FROM", "OWNLOCK")},
    "RZ-21": {
        Role.OPERATOR_ADMIN: ("FROM",),
        Role.SUPPLIER_ADMIN: ("ORG", "FROM", "LAST", "OWNLOCK"),
    },
    "RZ-41": {Role.OPERATOR_ADMIN: ("PSUP",), Role.OPERATOR_MEMBER: ("PSUP",)},
    "RZ-105": {Role.OPERATOR_ADMIN: ("QREQ",), Role.OPERATOR_MEMBER: ("QREQ",)},
    "RZ-40": {Role.SUPPLIER_ADMIN: ORG_FLD, Role.SUPPLIER_MEMBER: ORG_FLD},
    "RZ-48": SUPPLIERS_ORG,
    "RZ-49": SUPPLIERS_EDIT,
    "RZ-51": SUPPLIERS_EDIT,
    "RZ-65": SUPPLIERS_ORG,
    "RZ-67": SUPPLIERS_ORG,
    "RZ-47": {Role.SUPPLIER_ADMIN: ORG_OPEN, Role.SUPPLIER_MEMBER: ORG_OPEN},
    "RZ-50": SUPPLIERS_EDIT,
    "RZ-102": {Role.SUPPLIER_ADMIN: IMPORT_APPLY, Role.SUPPLIER_MEMBER: IMPORT_APPLY},
    "RZ-54": {Role.SUPPLIER_ADMIN: SUBMIT, Role.SUPPLIER_MEMBER: SUBMIT},
    "RZ-57": {Role.SUPPLIER_ADMIN: ("ORG", "INREV"), Role.SUPPLIER_MEMBER: ("ORG", "INREV")},
    "RZ-60": {Role.OPERATOR_ADMIN: ("INREV",), Role.OPERATOR_MEMBER: ("INREV",)},
    "RZ-61": {Role.OPERATOR_ADMIN: ("INREV",), Role.OPERATOR_MEMBER: ("INREV",)},
    "RZ-56": {Role.OPERATOR_ADMIN: ("SUB",), Role.OPERATOR_MEMBER: ("SUB",)},
    "RZ-85": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-86": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-87": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-89": {Role.OPERATOR_ADMIN: ("RUNC",), Role.OPERATOR_MEMBER: ("RUNC",)},
    "RZ-84": {Role.OPERATOR_ADMIN: (), Role.OPERATOR_MEMBER: ()},
    "RZ-88": {Role.OPERATOR_ADMIN: ("RUNP",), Role.OPERATOR_MEMBER: ("RUNP",)},
}


def actor(role: Role) -> Actor:
    kind = OrgKind.OPERATOR if role.value.startswith("operator_") else OrgKind.SUPPLIER
    return Actor(user_id=uuid.uuid7(), org_id=uuid.uuid7(), org_kind=kind, role=role)


def test_matrix_file_has_exactly_the_cells_built_so_far() -> None:
    assert matrix() == EXPECTED


def test_every_cell_not_in_the_matrix_is_denied() -> None:
    for row in EXPECTED:
        for role in Role:
            assert can(actor(role), row) is (role in EXPECTED[row]), (row, role)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[rows.RZ-02]\nsystem = []\n", "'system' is not a valid Role"),
        ('[rows.RZ-02]\noperator_admin = ["SETUPX"]\n', "unknown condition"),
    ],
)
def test_parse_matrix_refuses_unknown_roles_and_conditions(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_matrix(text)


def test_authorize_logs_and_refuses_a_missing_cell(caplog: pytest.LogCaptureFixture) -> None:
    with (
        caplog.at_level(logging.WARNING, logger="co2platform.accounts.policy"),
        pytest.raises(Forbidden),
    ):
        authorize(actor(Role.OPERATOR_MEMBER), "RZ-03")
    fields = getattr(caplog.records[-1], FIELDS_ATTRIBUTE)
    assert caplog.records[-1].getMessage() == "authz_denied"
    assert fields == {"row": "RZ-03", "role": "operator_member", "org_kind": "operator"}


def test_authorize_returns_the_conditions_of_the_cell() -> None:
    decision = authorize(actor(Role.OPERATOR_MEMBER), "RZ-16")
    assert decision.conditions == INVITE
