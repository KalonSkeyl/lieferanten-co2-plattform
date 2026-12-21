"""Read side of the factor area (06 5.4); pages get plain values, never models."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from co2platform.accounts.policy import authorize, can
from co2platform.factors.imports import STATE_LABELS, is_validated, own_import
from co2platform.platform.access import Actor, acting_as


@dataclass(frozen=True, slots=True)
class ImportPage:
    import_id: uuid.UUID
    state: str
    state_label: str
    file_name: str
    file_size: int
    row_count: int
    sha256: str
    counts: dict[str, object]
    report: list[dict[str, object]]
    may_apply: bool


def import_page(actor: Actor, import_id: uuid.UUID) -> ImportPage:
    """Report or preview of an own import (RZ-79, OWNSTG); apply only from validated."""
    authorize(actor, "RZ-79")
    with acting_as(actor):
        log = own_import(actor, import_id)
    return ImportPage(
        import_id=log.import_id,
        state=log.state,
        state_label=STATE_LABELS[log.state],
        file_name=log.file_name,
        file_size=log.file_size,
        row_count=log.row_count,
        sha256=bytes(log.sha256).hex(),
        counts=dict(log.counts),
        report=list(log.report),
        may_apply=is_validated(log) and can(actor, "RZ-104"),
    )
