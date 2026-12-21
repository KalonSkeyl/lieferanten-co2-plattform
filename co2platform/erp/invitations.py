"""Sammeleinladung of 03 D.7 (F02-28) as a two-stage import of 06 10.4: the ERP number leads to
the supplier organization (erp_supplier_number), the account rules come from accounts.services;
all invitations or none."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import replace
from typing import Final

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import setup_complete
from co2platform.erp.imports import (
    Applied,
    from_validated,
    last_applied_import_id,
    next_log,
    own_import,
    report,
)
from co2platform.erp.models import ImportLog, SupplierNumber
from co2platform.platform import limits, staging
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import CsvTable, Finding, capped, finding, read_table
from co2platform.platform.errors import Conflict
from co2platform.platform.locks import LockNamespace, lock_exclusive

KIND: Final = "invitations"
FILE_NAME_MAX: Final = 100
NUMBER: Final = "erp-lieferantennummer"
EMAIL: Final = "e-mail-adresse"
# The German header of 03 D.7; read_table compares lower case.
LABELS: Final = {NUMBER: "ERP-Lieferantennummer", EMAIL: "E-Mail-Adresse"}
FIELDS: Final = {"number": LABELS[NUMBER], "email": LABELS[EMAIL]}
TEXTS: Final = {"INV_SUPPLIER_UNKNOWN": "Lieferantennummer {number} ist unbekannt."}


def _read(content: bytes) -> CsvTable:
    return read_table(
        content,
        columns=(NUMBER, EMAIL),
        delimiters=";",
        max_bytes=limits.INVITATION_IMPORT_MAX_BYTES,
        max_rows=limits.INVITATION_IMPORT_MAX_ROWS,
    )


def _labelled(found: Finding) -> Finding:
    """File findings name the column as the header of 03 D.7 writes it."""
    return replace(found, column=LABELS.get(found.column, found.column))


def _lines(table: CsvTable) -> tuple[list[accounts.BulkLine], list[Finding]]:
    """Rows with a known ERP number (the highest version, not deleted) and the other findings."""
    numbers = {row.cells[NUMBER] for row in table.rows}
    latest = (
        SupplierNumber.objects.filter(supplier_no__in=numbers)
        .order_by("supplier_no", "-version")
        .distinct("supplier_no")
    )
    orgs = {n.supplier_no: n.supplier_org_id for n in latest if not n.deleted}
    lines: list[accounts.BulkLine] = []
    findings = [_labelled(f) for f in table.findings]
    for row in table.rows:
        number, email = row.cells[NUMBER], row.cells[EMAIL]
        empty = [column for column in (NUMBER, EMAIL) if not row.cells[column]]
        findings += [
            finding("VAL_REQUIRED", line=row.line, column=LABELS[column], label=LABELS[column])
            for column in empty
        ]
        if empty:
            continue
        if number not in orgs:
            findings.append(
                finding(
                    "INV_SUPPLIER_UNKNOWN",
                    line=row.line,
                    column=LABELS[NUMBER],
                    value=number,
                    texts=TEXTS,
                    number=number,
                )
            )
            continue
        lines.append(accounts.BulkLine(row.line, number, orgs[number], email))
    return lines, findings


def _check(content: bytes, *, lock: bool) -> tuple[list[accounts.BulkRow], list[Finding], int]:
    """Rows to invite, findings and the number of data rows of the file."""
    table = _read(content)
    lines, findings = _lines(table)
    rows, refusals = accounts.check_bulk_invitations(lines, lock=lock)
    findings += [
        finding(
            r.code,
            line=r.line,
            column=FIELDS[r.field],
            value=r.value,
            texts=accounts.BULK_TEXTS,
            **r.params,
        )
        for r in refusals
    ]
    return rows, findings, len(table.rows)


def _fingerprint(rows: Sequence[accounts.BulkRow]) -> bytes:
    canonical = [[r.line, str(r.org_id), r.email, r.role] for r in rows]
    return hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).digest()


def _setup() -> None:
    """SETUP for the whole file (RZ-17): 409 before any row is looked at."""
    if not setup_complete():
        raise Conflict("E_SETUP_INCOMPLETE")


def check_invitation_import(actor: Actor, *, file_name: str, content: bytes) -> uuid.UUID:
    """Stage 1 (RZ-17 ACT SETUP NOADM NDUP NCONF): invalid with report or validated with staging."""
    authorize(actor, "RZ-17")
    with acting_as(actor):
        lock_exclusive(LockNamespace.INVITATION_IMPORT)
        _setup()
        rows, findings, row_count = _check(content, lock=False)
        errors = any(not f.is_hint for f in findings)
        staged: dict[str, object] = {}
        if not errors:
            staged = {
                "staged_upload_id": staging.stage(KIND, content, created_by_id=actor.user_id),
                "fingerprint": _fingerprint(rows),
                "previous_applied_import_id": last_applied_import_id(KIND),
                "counts": {
                    "invitations": len(rows),
                    "suppliers": len({row.org_id for row in rows}),
                },
            }
        log = ImportLog.objects.create(
            import_id=uuid.uuid7(),
            version=1,
            kind=KIND,
            state="invalid" if errors else "validated",
            file_name=file_name[:FILE_NAME_MAX],
            file_size=len(content),
            row_count=row_count,
            sha256=staging.sha256(content),
            report=report(findings),
            recorded_by_id=actor.user_id,
            **staged,
        )
    return log.import_id


def _expire(log: ImportLog, actor: Actor) -> Applied:
    next_log(log, "expired", actor.user_id)
    staging.discard(log.staged_upload_id)
    return Applied("expired", "IMP_STALE")


def apply_invitation_import(actor: Actor, import_id: uuid.UUID) -> Applied:
    """Stage 2 (RZ-101 OWNSTG FROM NEXP): the RZ-17 rules again under the row locks, then all
    invitations; a changed result (roles, rows) makes the preview stale."""
    authorize(actor, "RZ-101")
    with acting_as(actor):
        lock_exclusive(LockNamespace.INVITATION_IMPORT)
        log = own_import(actor, import_id, KIND)
        from_validated(log)
        _setup()
        upload = staging.load(log.staged_upload_id, KIND)
        if upload is None or upload.expired:
            return _expire(log, actor)
        rows, findings, _rows = _check(upload.content, lock=True)
        if any(not f.is_hint for f in findings):
            return Applied("validated", "E_INVALID", tuple(capped(findings)))
        if _fingerprint(rows) != bytes(log.fingerprint or b""):
            return _expire(log, actor)
        accounts.create_bulk_invitations(
            actor,
            rows,
            import_id=import_id,
            sha256_hex=bytes(log.sha256).hex(),
            row_count=log.row_count,
        )
        next_log(log, "applied", actor.user_id)
        staging.discard(log.staged_upload_id)
    return Applied("applied")


def discard_invitation_import(actor: Actor, import_id: uuid.UUID) -> None:
    """Discard (RZ-101 OWNSTG FROM): log discarded, delete the staged file."""
    authorize(actor, "RZ-101")
    with acting_as(actor):
        lock_exclusive(LockNamespace.INVITATION_IMPORT)
        log = own_import(actor, import_id, KIND)
        from_validated(log)
        next_log(log, "discarded", actor.user_id)
        staging.discard(log.staged_upload_id)
