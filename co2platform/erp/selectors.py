"""Pages of the ERP area (RZ-33, RZ-35); reads inside acting_as, decisions in shared helpers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from co2platform.accounts.policy import authorize, can
from co2platform.erp import invitations
from co2platform.erp.imports import KIND, STATE_LABELS, is_validated, own_import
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
    hints: int
    may_apply: bool


def import_page(actor: Actor, import_id: uuid.UUID) -> ImportPage:
    """Report or change preview of an own ERP import (OWNSTG); apply only from validated."""
    with acting_as(actor):
        log = own_import(actor, import_id, KIND)
    parts, bom = bool(log.counts.get("parts_file")), bool(log.counts.get("bom_file"))
    authorize(actor, "RZ-33" if parts or not bom else "RZ-35")
    rows = ("RZ-98",) * parts + ("RZ-99",) * bom
    report = list(log.report)
    return ImportPage(
        import_id=log.import_id,
        state=log.state,
        state_label=STATE_LABELS[log.state],
        file_name=log.file_name,
        file_size=log.file_size,
        row_count=log.row_count,
        sha256=bytes(log.sha256).hex(),
        counts=dict(log.counts),
        report=report,
        hints=sum(1 for line in report if str(line["code"]).startswith("H_")),
        may_apply=is_validated(log) and all(can(actor, row) for row in rows),
    )


@dataclass(frozen=True, slots=True)
class InvitationImportPage:
    import_id: uuid.UUID
    state: str
    state_label: str
    file_name: str
    row_count: int
    sha256: str
    invitations: int
    suppliers: int
    report: list[dict[str, object]]
    may_apply: bool


def invitation_upload_page(actor: Actor) -> None:
    """The upload page shows only to whom RZ-17 allows the check (AK-119: 403 otherwise)."""
    authorize(actor, "RZ-17")


def invitation_import_page(actor: Actor, import_id: uuid.UUID) -> InvitationImportPage:
    """Report or preview of an own Sammeleinladung (RZ-17, OWNSTG); confirm under RZ-101."""
    authorize(actor, "RZ-17")
    with acting_as(actor):
        log = own_import(actor, import_id, invitations.KIND)
    return InvitationImportPage(
        import_id=log.import_id,
        state=log.state,
        state_label=STATE_LABELS[log.state],
        file_name=log.file_name,
        row_count=log.row_count,
        sha256=bytes(log.sha256).hex(),
        invitations=int(log.counts.get("invitations", 0)),
        suppliers=int(log.counts.get("suppliers", 0)),
        report=list(log.report),
        may_apply=is_validated(log) and can(actor, "RZ-101"),
    )
