"""Two-stage factor import of 06 10.4 (03 L.1, GR-12): check and stage, apply all or nothing,
discard. One log version per state; the staged file lives only until apply, discard or expiry."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from django.db import DatabaseError, transaction

from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.factors.changes import ChangeSet, plan_changes, write_changes
from co2platform.factors.models import FactorSet, ImportLog
from co2platform.factors.rows import COLUMNS, FactorRow, check_rows
from co2platform.platform import limits, staging
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import Finding, capped, finding, read_table
from co2platform.platform.db_context import check_deferred_constraints
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import LockNamespace, lock_calc_inputs_shared, lock_exclusive

KIND: Final = "factors"
FILE_NAME_MAX: Final = 100
FACTOR_SET_ID: Final = re.compile(r"^[A-Z0-9-]{3,40}$")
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
    "VAL_PATTERN": (
        "Die Kennung darf nur Großbuchstaben, Ziffern und Bindestriche enthalten, 3 bis 40 Zeichen."
    ),
    "FS_ID_TAKEN": "Die Kennung {id} gibt es bereits.",
    "FS_DUPLICATE_ENTRY": "Für {activity}, {region} gibt es zwei Einträge.",
    "IMP_STALE": "Seit der Prüfung haben sich die Daten geändert. Laden Sie die Datei erneut hoch.",
    "IMP_DB_CONSTRAINT": (
        "Die Übernahme ist an einer Datenprüfung gescheitert; es wurde nichts geändert. Laden Sie"
        " die Datei erneut hoch; tritt der Fehler wieder auf, nennen Sie dem Betreiber die"
        " Kennung {import_id}."
    ),
}


@dataclass(frozen=True, slots=True)
class Applied:
    """Outcome of stage 2; code is None on success, else the report or refusal to show."""

    state: str
    code: str | None = None
    findings: tuple[Finding, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class _Checked:
    rows: list[FactorRow]
    findings: list[Finding]
    row_count: int

    @property
    def valid(self) -> bool:
        return not any(not f.is_hint for f in self.findings)


def clean_factor_set_id(text: str) -> str:
    """The draft requested with the upload (03 PR-A Nr. 6); empty means no draft."""
    value = text.strip()
    if value and not FACTOR_SET_ID.match(value):
        raise ValidationFailed({"factor_set_id": TEXTS["VAL_PATTERN"]})
    return value


def _draft_findings(rows: Sequence[FactorRow]) -> list[Finding]:
    """FS_DUPLICATE_ENTRY: a draft takes one factor per (activity_key, region, processing)."""
    seen: set[tuple[str, str, bool]] = set()
    found: list[Finding] = []
    for row in rows:
        triple = (row.activity_key, row.region, row.includes_processing)
        if triple in seen:
            found.append(
                finding(
                    "FS_DUPLICATE_ENTRY",
                    line=row.line,
                    column="activity_key",
                    value=row.activity_key,
                    texts=TEXTS,
                    activity=row.activity_key,
                    region=row.region,
                )
            )
        seen.add(triple)
    return found


def _check_file(content: bytes, factor_set_id: str) -> _Checked:
    """Stage 1 step 1: the file alone, without the database and before any lock."""
    table = read_table(
        content,
        columns=COLUMNS,
        delimiters=";,",
        max_bytes=limits.FACTOR_IMPORT_MAX_BYTES,
        max_rows=limits.FACTOR_IMPORT_MAX_ROWS,
    )
    rows, findings = check_rows(table)
    if factor_set_id:
        findings += _draft_findings(rows)
    return _Checked(rows, findings, len(table.rows))


def _taken(factor_set_id: str) -> Conflict | None:
    if factor_set_id and FactorSet.objects.filter(factor_set_id=factor_set_id).exists():
        return Conflict("FS_ID_TAKEN", text=TEXTS["FS_ID_TAKEN"].format(id=factor_set_id))
    return None


def _report(findings: Sequence[Finding]) -> list[dict[str, str | int]]:
    return [
        {"line": f.line, "column": f.column, "value": f.value, "code": f.code, "text": f.text}
        for f in capped(findings)
    ]


def last_applied_import_id() -> uuid.UUID | None:
    return (
        ImportLog.objects.filter(state__in=("applied", "applied_no_changes"))
        .order_by("-recorded_at", "-id")
        .values_list("import_id", flat=True)
        .first()
    )


def latest_log(import_id: uuid.UUID) -> ImportLog | None:
    return ImportLog.objects.filter(import_id=import_id).order_by("-version").first()


def _next(log: ImportLog, state: str, user_id: uuid.UUID) -> ImportLog:
    return ImportLog.objects.create(
        import_id=log.import_id,
        version=log.version + 1,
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


def check_import(actor: Actor, *, file_name: str, content: bytes, factor_set_id: str) -> uuid.UUID:
    """Stage 1 (RZ-79): log invalid with report, or stage the file and log validated."""
    authorize(actor, "RZ-79")
    draft = clean_factor_set_id(factor_set_id)
    checked = _check_file(content, draft)
    with acting_as(actor):
        lock_exclusive(LockNamespace.FACTOR_IMPORT)
        if refusal := _taken(draft):
            raise refusal
        changes = plan_changes(checked.rows) if checked.valid else ChangeSet((), ())
        findings = [*checked.findings, *changes.findings]
        valid = not any(not f.is_hint for f in findings)
        staged: dict[str, object] = {}
        if valid:
            staged = {
                "staged_upload_id": staging.stage(KIND, content, created_by_id=actor.user_id),
                "fingerprint": changes.fingerprint(draft),
                "previous_applied_import_id": last_applied_import_id(),
                "counts": {**changes.counts(), "factor_set_id": draft},
            }
        log = ImportLog.objects.create(
            import_id=uuid.uuid7(),
            version=1,
            state="validated" if valid else "invalid",
            file_name=file_name[:FILE_NAME_MAX],
            file_size=len(content),
            row_count=checked.row_count,
            sha256=staging.sha256(content),
            report=_report(findings),
            recorded_by_id=actor.user_id,
            **staged,
        )
    return log.import_id


def own_import(actor: Actor, import_id: uuid.UUID) -> ImportLog:
    """OWNSTG: only the user who checked the file sees the import (F02-43); else 404."""
    log = latest_log(import_id)
    if log is None or log.recorded_by_id != actor.user_id:
        raise NotFound
    return log


def is_validated(log: ImportLog) -> bool:
    """FROM: apply and discard only from validated (02 FROM)."""
    return log.state == "validated"


def _from_validated(log: ImportLog) -> None:
    if not is_validated(log):
        text = TEXTS["E_STATUS_CHANGED"].format(status=STATE_LABELS[log.state])
        raise Conflict("E_STATUS_CHANGED", text=text)


def _expire(log: ImportLog, actor: Actor) -> Applied:
    _next(log, "expired", actor.user_id)
    staging.discard(log.staged_upload_id)
    return Applied("expired", "IMP_STALE")


def apply_import(actor: Actor, import_id: uuid.UUID) -> Applied:
    """Stage 2 (RZ-104 OWNSTG FROM NEXP): recheck, then write all or nothing."""
    authorize(actor, "RZ-104")
    with acting_as(actor):
        lock_exclusive(LockNamespace.FACTOR_IMPORT)
        log = own_import(actor, import_id)
        _from_validated(log)
        upload = staging.load(log.staged_upload_id, KIND)
        if upload is None or upload.expired:
            return _expire(log, actor)
        draft = str(log.counts.get("factor_set_id", ""))
        checked = _check_file(upload.content, draft)
        changes = plan_changes(checked.rows) if checked.valid else ChangeSet((), ())
        findings = [*checked.findings, *changes.findings]
        if any(not f.is_hint for f in findings):
            return Applied("validated", "E_INVALID", tuple(capped(findings)))
        moved = last_applied_import_id() != log.previous_applied_import_id
        if moved or changes.fingerprint(draft) != bytes(log.fingerprint or b""):
            return _expire(log, actor)
        if refusal := _taken(draft):
            raise refusal
        lock_calc_inputs_shared()
        try:
            with transaction.atomic(using=APP_ALIAS):
                created = write_changes(changes, user_id=actor.user_id, draft_id=draft or None)
                check_deferred_constraints()
        except DatabaseError:
            failure = finding("IMP_DB_CONSTRAINT", texts=TEXTS, import_id=import_id)
            return Applied("validated", "IMP_DB_CONSTRAINT", (failure,))
        state = "applied" if changes.has_changes or draft else "applied_no_changes"
        _next(log, state, actor.user_id)
        staging.discard(log.staged_upload_id)
        if created is not None:
            audit.record(
                action="factor_set.created",
                object_type="factor_set",
                object_id=created.factor_set_ref_id,
                actor_user_id=actor.user_id,
                actor_org_id=actor.org_id,
                new={
                    "factor_set_id": draft,
                    "version": created.version,
                    "status": created.status,
                    "entries": len(changes.changes),
                },
            )
        audit.record(
            action="factor_import.applied",
            object_type="factor_import",
            object_id=import_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            new={
                "state": state,
                "rows": log.row_count,
                "new": changes.counts()["new"],
                "versions": changes.counts()["version"],
                "factor_set_id": draft or None,
            },
        )
    return Applied(state)


def discard_import(actor: Actor, import_id: uuid.UUID) -> None:
    """Discard (RZ-104 OWNSTG FROM): log discarded, delete the staged file. An invalid import is
    final already (partial index factors_import_log_final), so FROM is validated here too."""
    authorize(actor, "RZ-104")
    with acting_as(actor):
        lock_exclusive(LockNamespace.FACTOR_IMPORT)
        log = own_import(actor, import_id)
        _from_validated(log)
        _next(log, "discarded", actor.user_id)
        staging.discard(log.staged_upload_id)
