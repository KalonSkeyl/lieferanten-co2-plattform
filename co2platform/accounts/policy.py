"""Rights matrix of 02 7 as data (06 7.2 Nr. 5): deny by default, conditions by code.

authorize decides the cell and logs a refusal; the service checks each condition the cell names.
"""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

from co2platform.platform.access import Actor, Role
from co2platform.platform.errors import Forbidden
from co2platform.platform.logging import log_event

logger = logging.getLogger(__name__)
MATRIX_PATH: Final = Path(__file__).with_name("matrix.toml")
CONDITIONS: Final = frozenset(
    {
        "SETUP",
        "IMP",
        "SUPR",
        "ACT",
        "NOADM",
        "FIRST",
        "NDUP",
        "NCONF",
        "SELF",
        "FLD",
        "ORG",
        "FROM",
        "OWNSTG",
        "FSDRAFT",
        "FSPUB",
        "NEXP",
        "NSELF",
        "LAST",
        "OWNLOCK",
        "PSUP",
        "QREQ",
        "EDIT",
        "OPEN",
        "DRAFT",
        "COMPLETE",
        "INREV",
        "SUB",
        "RUNC",
        "RUNP",
    }
)
type Matrix = dict[str, dict[Role, tuple[str, ...]]]


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    row: str
    role: Role
    conditions: tuple[str, ...] = ()


def parse_matrix(text: str) -> Matrix:
    """Rows with their cells; an unknown role or condition stops the load."""
    parsed: Matrix = {}
    for row, cells in tomllib.loads(text).get("rows", {}).items():
        parsed[row] = {}
        for key, value in cells.items():
            if key == "title":
                continue
            role = Role(key)
            if not isinstance(value, list) or not set(value) <= CONDITIONS:
                raise ValueError(f"{row}.{key}: unknown condition in {value!r}")
            parsed[row][role] = tuple(str(code) for code in value)
    return parsed


@cache
def matrix() -> Matrix:
    return parse_matrix(MATRIX_PATH.read_text(encoding="utf-8"))


def decide(actor: Actor, row: str) -> Decision:
    cells = matrix().get(row, {})
    if actor.role not in cells:
        return Decision(allowed=False, row=row, role=actor.role)
    return Decision(allowed=True, row=row, role=actor.role, conditions=cells[actor.role])


def can(actor: Actor, row: str) -> bool:
    return decide(actor, row).allowed


def authorize(actor: Actor, row: str) -> Decision:
    """The decision of the cell; a refusal is logged as authz_denied and raised as Forbidden."""
    decision = decide(actor, row)
    if not decision.allowed:
        log_event(
            logger,
            "authz_denied",
            level=logging.WARNING,
            row=row,
            role=actor.role.value,
            org_kind=actor.org_kind.value,
        )
        raise Forbidden()
    return decision
