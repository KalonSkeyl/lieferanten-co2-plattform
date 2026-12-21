"""Two-stage ERP import of 06 10.4 (03 B.1 to B.4, GR-12): parts.csv and/or bom.csv checked
together, staged in one upload, applied all or nothing, discarded. The log helpers serve every
kind of erp_import_log (erp_master here, invitations in erp.invitations)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from django.db import DatabaseError, transaction
from django.utils import timezone

from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.erp.changes import Plan, Stock, plan_changes, read_stock, write_changes
from co2platform.erp.models import ImportLog
from co2platform.erp.rows import BomFile, PartsFile, read_boms, read_parts
from co2platform.platform import limits, staging
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import Finding, capped, finding
from co2platform.platform.db_context import check_deferred_constraints
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import LockNamespace, lock_calc_inputs_shared, lock_exclusive

KIND: Final = "erp_master"
PARTS_LABEL: Final = "Teilestamm"
BOM_LABEL: Final = "Stückliste"
FILE_NAME_MAX: Final = 100
# parts and bom content in one staged upload: 4 bytes length of the parts file, then both.
LENGTH_BYTES: Final = 4
STATE_LABELS: Final = {
    "invalid": "fehlerhaft, nichts übernommen",
    "validated": "geprüft, noch nicht übernommen",
    "applied": "übernommen",
    "applied_no_changes": "übernommen, keine Änderungen",
    "discarded": "verworfen",
    "expired": "abgelaufen",
}
TEXTS: Final = {
    "E_STATUS_CHANGED": (
        "Diese Aktion ist im Status \u201a{status}' nicht möglich. Laden Sie die Seite neu."
    ),
    "ERP_NO_FILE": "Wählen Sie den Teilestamm, die Stückliste oder beide.",
    "IMP_STALE": "Seit der Prüfung haben sich die Daten geändert. Laden Sie die Datei erneut hoch.",
    "IMP_DB_CONSTRAINT": (
        "Die Übernahme ist an einer Datenprüfung gescheitert; es wurde nichts geändert. Laden Sie"
        " die Datei erneut hoch; tritt der Fehler wieder auf, nennen Sie dem Betreiber die"
        " Kennung {import_id}."
    ),
}


@dataclass(frozen=True, slots=True)
class Upload:
    name: str
    content: bytes


@dataclass(frozen=True, slots=True)
class Applied:
    """Outcome of stage 2; code is None on success, else the report or refusal to show."""

    state: str
    code: str | None = None
    findings: tuple[Finding, ...] = field(default_factory=tuple)


def labelled(findings: Sequence[Finding], label: str) -> list[Finding]:
    """The file a finding belongs to, in front of its column (two files, one report)."""
    return [replace(f, column=f"{label}, {f.column}" if f.column else label) for f in findings]


@dataclass(frozen=True, slots=True)
class _Files:
    parts: PartsFile | None
    bom: BomFile | None

    @property
    def findings(self) -> list[Finding]:
        return [
            *labelled(self.parts.findings if self.parts else (), PARTS_LABEL),
            *labelled(self.bom.findings if self.bom else (), BOM_LABEL),
        ]

    @property
    def row_count(self) -> int:
        return len(self.parts.rows if self.parts else ()) + len(self.bom.rows if self.bom else ())


def report(findings: Sequence[Finding]) -> list[dict[str, str | int]]:
    return [
        {"line": f.line, "column": f.column, "value": f.value, "code": f.code, "text": f.text}
        for f in capped(findings)
    ]


def last_applied_import_id(kind: str) -> uuid.UUID | None:
    return (
        ImportLog.objects.filter(kind=kind, state__in=("applied", "applied_no_changes"))
        .order_by("-recorded_at", "-id")
        .values_list("import_id", flat=True)
        .first()
    )


def latest_log(import_id: uuid.UUID, kind: str) -> ImportLog | None:
    return ImportLog.objects.filter(import_id=import_id, kind=kind).order_by("-version").first()


def next_log(log: ImportLog, state: str, user_id: uuid.UUID) -> ImportLog:
    return ImportLog.objects.create(
        import_id=log.import_id,
        version=log.version + 1,
        kind=log.kind,
        state=state,
        staged_upload_id=log.staged_upload_id,
        file_name=log.file_name,
        file_size=log.file_size,
        row_count=log.row_count,
        sha256=log.sha256,
        fingerprint=log.fingerprint,
        previous_applied_import_id=log.previous_applied_import_id,
        counts=log.counts,
        report=log.report,
        recorded_by_id=user_id,
    )


def own_import(actor: Actor, import_id: uuid.UUID, kind: str) -> ImportLog:
    """OWNSTG: only the user who checked the file sees the import (F02-43); else 404."""
    log = latest_log(import_id, kind)
    if log is None or log.recorded_by_id != actor.user_id:
        raise NotFound
    return log


def is_validated(log: ImportLog) -> bool:
    """FROM: apply and discard only from validated (02 FROM; invalid is final, Plan P06a D9)."""
    return log.state == "validated"


def from_validated(log: ImportLog) -> None:
    if not is_validated(log):
        text = TEXTS["E_STATUS_CHANGED"].format(status=STATE_LABELS[log.state])
        raise Conflict("E_STATUS_CHANGED", text=text)


def _pack(parts: bytes, bom: bytes) -> bytes:
    return len(parts).to_bytes(LENGTH_BYTES, "big") + parts + bom


def _unpack(content: bytes) -> tuple[bytes, bytes]:
    size = int.from_bytes(content[:LENGTH_BYTES], "big")
    return content[LENGTH_BYTES : LENGTH_BYTES + size], content[LENGTH_BYTES + size :]


def _read(parts: bytes, bom: bytes, *, has_parts: bool, has_bom: bool) -> _Files:
    """Stage 1 step 1: the files alone, without the database and before any lock. A file is
    present by its upload, not by its content: an empty one is CSV_EMPTY (R6b-04)."""
    if len(parts) + len(bom) > limits.ERP_IMPORT_MAX_BYTES:
        too_large = finding(
            "CSV_TOO_LARGE",
            limit=f"{limits.ERP_IMPORT_MAX_BYTES // 1_000_000} MB",
            rows=limits.ERP_PARTS_MAX_ROWS,
        )
        return _Files(PartsFile((), (too_large,), frozenset()), None)
    this_year = timezone.now().year
    return _Files(
        read_parts(parts, this_year=this_year) if has_parts else None,
        read_boms(bom) if has_bom else None,
    )


def _plan(files: _Files) -> tuple[Plan, Stock | None, list[Finding]]:
    """Stock part of stage 1 and 2 under the import lock; the plan only for error-free files."""
    findings = files.findings
    if any(not f.is_hint for f in findings):
        return Plan(), None, findings
    stock = read_stock()
    plan = plan_changes(stock, files.parts, files.bom)
    found = [
        *findings,
        *labelled(plan.findings, PARTS_LABEL),
        *labelled(plan.bom_findings, BOM_LABEL),
    ]
    return plan, stock, found


def _audit_state(actor: Actor, log: ImportLog, state: str, errors: int = 0) -> None:
    """AU-54: erp_import.<state> with file hash, rows and errors (02 7)."""
    audit.record(
        action=f"erp_import.{state}",
        object_type="erp_import",
        object_id=log.import_id,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        new={"sha256": bytes(log.sha256).hex(), "rows": log.row_count, "errors": errors},
    )


def _authorize(actor: Actor, *, parts: bool, bom: bool, rows: tuple[str, str]) -> None:
    """The cell of each file of the import (parts RZ-33/RZ-98, BOM RZ-35/RZ-99)."""
    if parts:
        authorize(actor, rows[0])
    if bom:
        authorize(actor, rows[1])


def check_erp_import(actor: Actor, *, parts: Upload | None, bom: Upload | None) -> uuid.UUID:
    """Stage 1 (RZ-33 parts, RZ-35 BOM): log invalid with report, or stage and log validated."""
    if parts is None and bom is None:
        raise ValidationFailed({"parts": TEXTS["ERP_NO_FILE"]})
    parts_content = b"" if parts is None else parts.content
    bom_content = b"" if bom is None else bom.content
    _authorize(actor, parts=parts is not None, bom=bom is not None, rows=("RZ-33", "RZ-35"))
    files = _read(parts_content, bom_content, has_parts=parts is not None, has_bom=bom is not None)
    names = " + ".join(upload.name for upload in (parts, bom) if upload is not None)
    content = _pack(parts_content, bom_content)
    with acting_as(actor):
        lock_exclusive(LockNamespace.ERP_IMPORT)
        plan, _stock, findings = _plan(files)
        errors = sum(1 for f in findings if not f.is_hint)
        staged: dict[str, object] = {}
        if not errors:
            staged = {
                "staged_upload_id": staging.stage(KIND, content, created_by_id=actor.user_id),
                "fingerprint": plan.fingerprint(),
                "previous_applied_import_id": last_applied_import_id(KIND),
                "counts": {
                    **plan.counts,
                    "parts_file": files.parts is not None,
                    "bom_file": files.bom is not None,
                },
            }
        log = ImportLog.objects.create(
            import_id=uuid.uuid7(),
            version=1,
            kind=KIND,
            state="invalid" if errors else "validated",
            file_name=names[:FILE_NAME_MAX],
            file_size=len(parts_content) + len(bom_content),
            row_count=files.row_count,
            sha256=staging.sha256(content),
            report=report(findings),
            recorded_by_id=actor.user_id,
            **staged,
        )
        _audit_state(actor, log, log.state, errors)
    return log.import_id


def _expire(log: ImportLog, actor: Actor) -> Applied:
    next_log(log, "expired", actor.user_id)
    staging.discard(log.staged_upload_id)
    _audit_state(actor, log, "expired")
    return Applied("expired", "IMP_STALE")


def _audit_applied(
    actor: Actor, log: ImportLog, files: _Files, plan: Plan, parts: bytes, bom: bytes
) -> None:
    """AU-21 erp.import_parts and AU-22 erp.import_boms, one per file of the import."""
    counts = plan.counts
    if files.parts is not None:
        audit.record(
            action="erp.import_parts",
            object_type="erp_import",
            object_id=log.import_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            new={
                "sha256": staging.sha256(parts).hex(),
                "rows": len(files.parts.rows),
                "new": counts["parts_new"] + counts["products_new"],
                "changed": counts["parts_changed"] + counts["products_changed"],
                "deleted": counts["parts_deleted"] + counts["products_deleted"],
                "suppliers_new": counts["suppliers_new"],
                "positions_cancelled": 0,
            },
        )
    if files.bom is not None:
        audit.record(
            action="erp.import_boms",
            object_type="erp_import",
            object_id=log.import_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            new={
                "sha256": staging.sha256(bom).hex(),
                "rows": len(files.bom.rows),
                "boms": counts["boms_changed"],
            },
        )


def apply_erp_import(actor: Actor, import_id: uuid.UUID) -> Applied:
    """Stage 2 (RZ-98 parts, RZ-99 BOM; OWNSTG FROM NEXP): recheck, then write all or nothing."""
    with acting_as(actor):
        lock_exclusive(LockNamespace.ERP_IMPORT)
        log = own_import(actor, import_id, KIND)
        _authorize(
            actor,
            parts=bool(log.counts.get("parts_file")),
            bom=bool(log.counts.get("bom_file")),
            rows=("RZ-98", "RZ-99"),
        )
        from_validated(log)
        upload = staging.load(log.staged_upload_id, KIND)
        if upload is None or upload.expired:
            return _expire(log, actor)
        parts, bom = _unpack(upload.content)
        files = _read(
            parts,
            bom,
            has_parts=bool(log.counts.get("parts_file")),
            has_bom=bool(log.counts.get("bom_file")),
        )
        plan, stock, findings = _plan(files)
        if stock is None or any(not f.is_hint for f in findings):
            return Applied("validated", "E_INVALID", tuple(capped(findings)))
        moved = last_applied_import_id(KIND) != log.previous_applied_import_id
        if moved or plan.fingerprint() != bytes(log.fingerprint or b""):
            return _expire(log, actor)
        lock_calc_inputs_shared()
        try:
            with transaction.atomic(using=APP_ALIAS):
                write_changes(plan, stock, actor=actor, import_id=import_id)
                check_deferred_constraints()
        except DatabaseError:
            failure = finding("IMP_DB_CONSTRAINT", texts=TEXTS, import_id=import_id)
            return Applied("validated", "IMP_DB_CONSTRAINT", (failure,))
        state = "applied" if plan.has_changes else "applied_no_changes"
        next_log(log, state, actor.user_id)
        staging.discard(log.staged_upload_id)
        if plan.has_changes:
            _audit_applied(actor, log, files, plan, parts, bom)
        else:
            _audit_state(actor, log, state)
    return Applied(state)


def discard_erp_import(actor: Actor, import_id: uuid.UUID) -> None:
    """Discard (RZ-98/RZ-99 OWNSTG FROM): log discarded, delete the staged file."""
    with acting_as(actor):
        lock_exclusive(LockNamespace.ERP_IMPORT)
        log = own_import(actor, import_id, KIND)
        _authorize(
            actor,
            parts=bool(log.counts.get("parts_file")),
            bom=bool(log.counts.get("bom_file")),
            rows=("RZ-98", "RZ-99"),
        )
        from_validated(log)
        next_log(log, "discarded", actor.user_id)
        staging.discard(log.staged_upload_id)
        _audit_state(actor, log, "discarded")
