"""Supplier CSV of 03 F (Vorlage 2 "Rechenhilfe", Plan P07b D4) in the two stages of 06 10.4.

check_supplier_csv reads the file, checks every part with the functions of the form
(suppliers.fields: clean_*, check_share, check_draft; Plan P07b D1) and stages it;
apply_supplier_csv checks it again and writes all drafts or none through the store of the form
(entry.write_draft); discard_supplier_csv drops it. The planned
draft of a part is the document the form would store after "Weiter" on every step; the form's
codes keep their texts and get the names of 03 CT-F (CSV_CODES, Plan P07b D3). Lock order:
SUPPLIER_IMPORT of the request first (06 10.5), the shared calc input lock and the organization
lock only where drafts are written (06 6.5, P07a rule 7).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize, can
from co2platform.audit import api as audit
from co2platform.calc.allocation import Allocation, AllocationKey
from co2platform.factors.catalog import material_choices
from co2platform.platform import csvio, limits, staging
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import CsvRow, CsvTable, Finding, capped, finding
from co2platform.platform.errors import Conflict, NotFound
from co2platform.platform.locks import LockNamespace, lock_calc_inputs_shared, lock_exclusive
from co2platform.suppliers.entry import (
    base_content,
    other_allocations,
    request_of,
    site_values,
    write_draft,
)
from co2platform.suppliers.fields import (
    LINES_MAX,
    FieldErrors,
    SiteValues,
    check_draft,
    clean_share,
)
from co2platform.suppliers.fields import TEXTS as FIELD_TEXTS
from co2platform.suppliers.models import DataRequest, DataRequestItem, DatasetDraft, ImportLog
from co2platform.suppliers.status import ItemStatus, item_states
from co2platform.suppliers.template import (
    CHECKED,
    COLUMNS,
    DISPLAY,
    EXAMPLE,
    ITEM_REF,
    LINE_COLUMNS,
    LINE_TYPE,
    MASS,
    MATERIAL,
    MATERIAL_LINE,
    OPTIONAL,
    OUTPUT,
    PART_COLUMNS,
    SITE,
    UNITS,
    YEAR,
    YES,
    prefill_rows,
)

KIND: Final = "supplier_values"
# Rows of a submitted or approved part are refused whole (03 F.3; Plan P08 D5).
LOCKED: Final[Mapping[ItemStatus, str]] = {
    ItemStatus.SUBMITTED: "CONS_PART_LOCKED",
    ItemStatus.APPROVED: "CONS_PART_APPROVED",
}
FILE_NAME_MAX: Final = 100
ITEM_REF_PATTERN: Final = re.compile(r"P-[A-HJ-NP-Z2-9]{6}")
LINE_FIELD: Final = re.compile(r"line-([0-9]+)-(material_key|input_mass_kg)")
STATE_LABELS: Final[Mapping[str, str]] = {
    "invalid": "fehlerhaft, nichts übernommen",
    "validated": "geprüft, noch nicht übernommen",
    "applied": "übernommen",
    "applied_no_changes": "übernommen, keine Änderungen",
    "discarded": "verworfen",
    "expired": "abgelaufen",
}
TEXTS: Final[Mapping[str, str]] = {
    "VAL_REQUIRED": csvio.TEXTS["VAL_REQUIRED"],
    "VAL_YEAR": csvio.TEXTS["VAL_YEAR"],
    "VAL_ENUM": csvio.TEXTS["VAL_ENUM"],
    "VAL_PATTERN": "Die Positionskennung hat nicht die Form P- und sechs Zeichen.",
    "REF_ITEM_UNKNOWN": "Diese Positionskennung gehört nicht zu Ihrer Anfrage.",
    "REF_ITEM_CANCELLED": "Die Anfrage für dieses Teil wurde storniert.",
    "REF_SITE_DATASET_MISSING": "Standortangaben für {site} {year} fehlen.",
    "CONS_DUPLICATE_ROW": "Dateizeile {n} ist identisch mit Dateizeile {m}.",
    "CONS_PART_FIELDS_DIFFER": "{name} weicht von Dateizeile {n} ab.",
    "CONS_UNITS_OUTPUT": "Bei Verteilung nach Stückzahl ist der Anteil immer 1.",
    "CONS_LINES_TOO_MANY": FIELD_TEXTS["E_LINES_TOO_MANY"],
    "CONS_PART_LOCKED": "Teil ist eingereicht und in Prüfung.",
    "CONS_PART_APPROVED": "Teil ist freigegeben; eine Korrektur ist noch nicht möglich.",
    "CSV_NOTHING_TO_APPLY": "Die Datei enthält keine ausgefüllten Zeilen.",
    "H_EXAMPLE_ROW_IGNORED": "Beispielzeile übersprungen.",
    "H_ROW_EMPTY_SKIPPED": "Für dieses Teil ist nichts eingetragen. Es bleibt offen.",
    "ANF_CLOSED": "Diese Datenanfrage ist nicht mehr offen.",
    "E_STATUS_CHANGED": (
        "Diese Aktion ist im Status \u201a{status}' nicht möglich. Laden Sie die Seite neu."
    ),
    "IMP_STALE": "Seit der Prüfung haben sich die Daten geändert. Laden Sie die Datei erneut hoch.",
    "IMP_DRAFT_CHANGED": (
        "Seit der Prüfung wurden die Entwürfe von {n} Teilen geändert: {parts}. Übernehmen Sie"
        " die Datei trotzdem, ersetzt sie diese Änderungen."
    ),
    "IMP_DRAFT_CHANGED_ONE": (
        "Seit der Prüfung wurde der Entwurf von 1 Teil geändert: {parts}. Übernehmen Sie die"
        " Datei trotzdem, ersetzt sie diese Änderung."
    ),
}
# The codes of the form as the CSV report names them (03 CT-F); a finding that only warns in
# the form is a hint (H_) in the CSV, so the file can be applied (Plan P07b D3).
CSV_CODES: Final[Mapping[str, str]] = {
    "E_SITE_DATASET_MISSING": "REF_SITE_DATASET_MISSING",
    "E_MASS_BELOW_PART": "H_MASS_BELOW_PART",
    "ALLOC_MASS_MISMATCH": "H_ALLOC_MASS_MISMATCH",
    "E_LINES_TOO_MANY": "CONS_LINES_TOO_MANY",
}
FIELD_COLUMNS: Final[Mapping[str, str]] = {
    "entry_path": SITE,
    "part_output": OUTPUT,
    "units_per_year": UNITS,
    "lines": MATERIAL,
    "material_key": MATERIAL,
    "input_mass_kg": MASS,
}
SKIPPED_HINTS: Final = frozenset(name.lower() for name in (*DISPLAY, CHECKED))


@dataclass(frozen=True, slots=True)
class Upload:
    name: str
    content: bytes


@dataclass(frozen=True, slots=True)
class PartPlan:
    """The draft one part gets: `content` as the form stores it, `lock_version` as seen."""

    item_id: uuid.UUID
    part_no: str
    replaces: bool
    lock_version: int
    content: dict[str, object]


@dataclass(frozen=True, slots=True)
class Checked:
    plans: tuple[PartPlan, ...]
    findings: tuple[Finding, ...]
    unchanged: int = 0

    @property
    def errors(self) -> int:
        return sum(1 for f in self.findings if not f.is_hint)

    def fingerprint(self) -> bytes:
        """SHA-256 of the planned drafts (06 10.4): a changed file plan expires the preview."""
        planned = sorted([str(p.item_id), p.content] for p in self.plans)
        text = json.dumps(planned, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).digest()

    def counts(self, request_id: uuid.UUID) -> dict[str, object]:
        return {
            "request_id": str(request_id),
            "unchanged": self.unchanged,
            "parts": [
                {
                    "item_id": str(p.item_id),
                    "part_no": p.part_no,
                    "replaces": p.replaces,
                    "lines": len(_lines(p.content)),
                    "lock_version": p.lock_version,
                }
                for p in self.plans
            ],
        }


@dataclass(frozen=True, slots=True)
class Applied:
    """Outcome of stage 2; code is None on success, else the report or refusal to show."""

    state: str
    code: str | None = None
    findings: tuple[Finding, ...] = ()


@dataclass(slots=True)
class _Candidate:
    item: DataRequestItem
    draft: DatasetDraft | None
    rows: list[CsvRow]
    raw: dict[str, str]
    lines: list[tuple[int, dict[str, str], int]] = field(default_factory=list)


def csv_code(code: str) -> str:
    """The name of a form code in the CSV report (03 CT-F)."""
    return CSV_CODES.get(code, code)


def report(findings: Sequence[Finding]) -> list[dict[str, str | int]]:
    return [
        {"line": f.line, "column": f.column, "value": f.value, "code": f.code, "text": f.text}
        for f in capped(findings)
    ]


def _cell(row: CsvRow, column: str) -> str:
    return row.cells.get(column.lower(), "")


def _lines(content: Mapping[str, object]) -> list[object]:
    lines = content.get("lines", [])
    return lines if isinstance(lines, list) else []


def read(content: bytes) -> CsvTable:
    """Stage 1 step 1: the file alone, before any lock (03 GR-10)."""
    return csvio.read_table(
        content,
        columns=[name.lower() for name in COLUMNS],
        delimiters=";",
        max_bytes=limits.SUPPLIER_CSV_MAX_BYTES,
        max_rows=limits.SUPPLIER_CSV_MAX_ROWS,
        optional=[name.lower() for name in OPTIONAL],
    )


def _open(request: DataRequest) -> None:
    if request.status != "open":
        raise Conflict("ANF_CLOSED", text=TEXTS["ANF_CLOSED"])


def _groups(rows: Sequence[CsvRow], found: list[Finding]) -> dict[str, list[CsvRow]]:
    """F.3 Nr. 1: example rows skipped, identical rows refused, the rows of a part together."""
    seen: dict[tuple[tuple[str, str], ...], int] = {}
    groups: dict[str, list[CsvRow]] = {}
    for row in rows:
        ref = _cell(row, ITEM_REF).upper()
        if ref == EXAMPLE:
            found.append(finding("H_EXAMPLE_ROW_IGNORED", line=row.line, texts=TEXTS))
            continue
        key = tuple(sorted(row.cells.items()))
        if key in seen:
            found.append(
                finding("CONS_DUPLICATE_ROW", line=row.line, texts=TEXTS, n=row.line, m=seen[key])
            )
            continue
        seen[key] = row.line
        if not ref:
            found.append(
                finding("VAL_REQUIRED", line=row.line, column=ITEM_REF, texts=TEXTS, label=ITEM_REF)
            )
        elif not ITEM_REF_PATTERN.fullmatch(ref):
            found.append(
                finding("VAL_PATTERN", line=row.line, column=ITEM_REF, value=ref, texts=TEXTS)
            )
        else:
            groups.setdefault(ref, []).append(row)
    return groups


def _part_values(rows: Sequence[CsvRow], found: list[Finding]) -> dict[str, str] | None:
    """F.1: the part columns are filled in one row of the part; another value is refused."""
    values: dict[str, str] = {}
    differ = False
    for column in PART_COLUMNS:
        filled = [(row.line, _cell(row, column)) for row in rows if _cell(row, column)]
        values[column] = filled[0][1] if filled else ""
        for line, value in filled[1:]:
            if value != values[column]:
                found.append(
                    finding(
                        "CONS_PART_FIELDS_DIFFER",
                        line=line,
                        column=column,
                        value=value,
                        texts=TEXTS,
                        name=column,
                        n=filled[0][0],
                    )
                )
                differ = True
    return None if differ else values


def _line_cells(rows: Sequence[CsvRow]) -> list[tuple[str, ...]]:
    return [
        cells
        for cells in (tuple(_cell(row, c) for c in LINE_COLUMNS) for row in rows)
        if any(cells)
    ]


def _skipped(
    item: DataRequestItem,
    content: Mapping[str, object],
    site: SiteValues | None,
    year: int,
    rows: Sequence[CsvRow],
    part: Mapping[str, str],
    has_units: bool,
) -> bool:
    """F.1: a part left as the template gave it, or emptied, is no entry; every part cell is
    empty or the prefill (an absent column reads as empty); "Vorbelegung geprüft" = ja takes the
    prefill as the entry."""
    lines = _line_cells(rows)
    if not part[OUTPUT] and not part[UNITS] and not lines:
        return True
    if part[CHECKED].casefold() == YES:
        return False
    prefill = prefill_rows(item, content, site, year)
    compared = (SITE, YEAR, OUTPUT, UNITS) if has_units else (SITE, YEAR, OUTPUT)
    template = [prefill[0].get(column, "") for column in compared]
    template_lines = [
        cells
        for cells in (tuple(row.get(c, "") for c in LINE_COLUMNS) for row in prefill)
        if any(cells)
    ]
    return (
        all(not part[c] or _same(part[c], text) for c, text in zip(compared, template, strict=True))
        and len(template_lines) == len(lines)
        and all(
            _same(cell, text)
            for mine, theirs in zip(lines, template_lines, strict=True)
            for cell, text in zip(mine, theirs, strict=True)
        )
    )


def _same(cell: str, written: str) -> bool:
    """A cell the template wrote: as is or with the protection of `csvio.write_excel_csv`."""
    return cell in (written, csvio.protect(written))


def _candidate(
    item: DataRequestItem,
    draft: DatasetDraft | None,
    rows: list[CsvRow],
    part: Mapping[str, str],
    context: _Context,
    found: list[Finding],
) -> _Candidate | None:
    """F.3 Nr. 2 to 4: year, site, the share for the key units, the lines; the values stay raw
    text for check_draft, as the form passes them."""
    first = rows[0].line
    errors: list[Finding] = []
    year = str(context.year)
    if not part[YEAR]:
        errors.append(finding("VAL_REQUIRED", line=first, column=YEAR, texts=TEXTS, label=YEAR))
    elif part[YEAR] != year:
        errors.append(
            finding(
                "VAL_YEAR",
                line=first,
                column=YEAR,
                value=part[YEAR],
                texts=TEXTS,
                label=YEAR,
                min=year,
                max=year,
            )
        )
    site = context.site
    if part[SITE] and (site is None or not _same(part[SITE], site.site_ref)):
        errors.append(
            finding(
                "REF_SITE_DATASET_MISSING",
                line=first,
                column=SITE,
                value=part[SITE],
                texts=TEXTS,
                site=part[SITE],
                year=year,
            )
        )
    units_key = site is not None and site.allocation_key is AllocationKey.UNITS
    if units_key and part[OUTPUT] and not _is_one(part[OUTPUT]):
        errors.append(
            finding("CONS_UNITS_OUTPUT", line=first, column=OUTPUT, value=part[OUTPUT], texts=TEXTS)
        )
    raw = {"entry_path": "hybrid_site"}
    if not units_key:
        raw["part_output"] = part[OUTPUT]
    content = {} if draft is None else dict(draft.content)
    stored_units = content.get("units_per_year", "")
    raw["units_per_year"] = part[UNITS] if context.has_units else str(stored_units)
    candidate = _Candidate(item, draft, rows, raw)
    for row in rows:
        line_type, material, mass = (_cell(row, c) for c in LINE_COLUMNS)
        if not (line_type or material or mass):
            continue  # 03 E.7: empty lines are dropped
        if not line_type:  # CT-F: no row type next to material columns
            errors.append(
                finding(
                    "VAL_REQUIRED", line=row.line, column=LINE_TYPE, texts=TEXTS, label=LINE_TYPE
                )
            )
            continue
        if line_type.casefold() != MATERIAL_LINE.casefold():
            errors.append(
                finding(
                    "VAL_ENUM",
                    line=row.line,
                    column=LINE_TYPE,
                    value=line_type,
                    texts=TEXTS,
                    choices=MATERIAL_LINE,
                )
            )
            continue
        key = context.materials.get(material.casefold(), material)
        line_id = len(candidate.lines) + 1
        candidate.lines.append((line_id, {"material": key, "mass_kg_per_unit": mass}, row.line))
    if len(candidate.lines) > LINES_MAX:
        errors.append(finding("CONS_LINES_TOO_MANY", line=first, column=MATERIAL, texts=TEXTS))
    found.extend(errors)
    return None if errors else candidate


def _is_one(text: str) -> bool:
    try:
        value = csvio.parse_number(text, scale=6, minimum=Decimal(0), maximum=Decimal(10**12))
    except csvio.NumberError:
        return False
    return value == 1


@dataclass(frozen=True, slots=True)
class _Context:
    year: int
    site: SiteValues | None
    materials: Mapping[str, str]
    has_units: bool


def _content(candidate: _Candidate) -> dict[str, object]:
    """The draft document the form stores for these inputs (suppliers.entry, P07a)."""
    return {
        **candidate.raw,
        "lines": [
            {"line_id": line_id, "line_type": "material", **values}
            for line_id, values, _row in candidate.lines
        ],
        "next_line_id": len(candidate.lines) + 1,
    }


def _allocation(candidate: _Candidate, key: AllocationKey) -> Allocation | None:
    try:
        allocation = clean_share(candidate.raw, key=key)
    except FieldErrors:
        return None
    return allocation if allocation.units_per_year is not None else None


def _draft_findings(
    candidate: _Candidate, context: _Context, others: tuple[Allocation, ...]
) -> list[Finding]:
    """check_draft of the form (K82-02) for the planned draft, placed on the file rows."""
    keys = set(context.materials.values())
    result = check_draft(
        candidate.raw,
        [(line_id, values) for line_id, values, _row in candidate.lines],
        site=context.site,
        year=context.year,
        others=others,
        part_mass=candidate.item.kg_per_base_unit,
        base_unit=candidate.item.base_unit,
        materials=keys,
    )
    lines = {line_id: line for line_id, _values, line in candidate.lines}
    rows = {row.line: row for row in candidate.rows}
    first = candidate.rows[0].line
    placed: list[Finding] = []
    for f in result:
        line, name = first, f.field
        match = LINE_FIELD.fullmatch(f.field)
        if match is not None:
            line, name = lines.get(int(match[1]), first), match[2]
        column = FIELD_COLUMNS.get(name, "")
        value = _cell(rows[line], column) if column else ""
        if len(value) > csvio.VALUE_SHOWN_MAX:
            value = value[: csvio.VALUE_SHOWN_MAX] + "\u2026"
        placed.append(Finding(line, column, value, csv_code(f.code), f.text))
    return placed


def check_rows(request: DataRequest, table: CsvTable) -> Checked:
    """Stage 1 and 2 under the import lock: every row and every part of the file."""
    found = [
        f
        for f in table.findings
        if not (f.code == "H_CSV_OPTIONAL_COLUMN_ABSENT" and f.column in SKIPPED_HINTS)
    ]
    if any(not f.is_hint for f in found) or not table.rows:
        return Checked((), tuple(found))
    groups = _groups(table.rows, found)
    items = {i.item_ref: i for i in DataRequestItem.objects.filter(data_request=request)}
    states = item_states(items.values())
    drafts = {
        d.data_request_item_id: d
        for d in DatasetDraft.objects.filter(data_request_item__data_request=request)
    }
    choices = material_choices()
    materials = {name.casefold(): key for key, name in choices} | {
        key.casefold(): key for key, _ in choices
    }
    has_units = UNITS.lower() in table.rows[0].cells
    context = _Context(request.data_year, site_values(request.data_year), materials, has_units)
    candidates: list[_Candidate] = []
    unchanged = 0
    for ref, rows in groups.items():
        item, first = items.get(ref), rows[0].line
        code = (
            "REF_ITEM_UNKNOWN"
            if item is None
            else "REF_ITEM_CANCELLED"
            if item.cancelled_at is not None
            else None
        )
        if item is None or code is not None:
            found.append(finding(str(code), line=first, column=ITEM_REF, value=ref, texts=TEXTS))
            continue
        locked = LOCKED.get(states[item.pk])
        part = _part_values(rows, found)
        if part is None:
            if locked is not None:
                found.append(finding(locked, line=first, column=ITEM_REF, value=ref, texts=TEXTS))
            continue
        draft = drafts.get(item.pk)
        # A locked part has no draft: "no entry" is judged against its newest version (F.3).
        content = base_content(item, draft)[0] if locked else {} if draft is None else draft.content
        if _skipped(item, content, context.site, context.year, rows, part, has_units):
            empty = not (part[OUTPUT] or part[UNITS] or _line_cells(rows))
            if (draft is None and locked is None) or empty:
                found.append(
                    finding("H_ROW_EMPTY_SKIPPED", line=first, column=ITEM_REF, texts=TEXTS)
                )
            else:
                unchanged += 1
            continue
        if locked is not None:
            found.append(finding(locked, line=first, column=ITEM_REF, value=ref, texts=TEXTS))
            continue
        candidate = _candidate(item, draft, rows, part, context, found)
        if candidate is not None:
            candidates.append(candidate)
    plans = _plans(candidates, context, found)
    if not plans and not unchanged and not any(not f.is_hint for f in found):
        found.append(finding("CSV_NOTHING_TO_APPLY", texts=TEXTS))
    return Checked(plans, tuple(found), unchanged)


def _plans(
    candidates: Sequence[_Candidate], context: _Context, found: list[Finding]
) -> tuple[PartPlan, ...]:
    """check_draft per part; `others` are the stored shares of the parts the file leaves alone
    plus the planned shares of the other parts of the file (05 7.4 I-20)."""
    site = context.site
    stored: tuple[Allocation, ...] = ()
    planned: dict[uuid.UUID, Allocation | None] = {}
    if site is not None:
        ids = {c.item.pk for c in candidates}
        stored = other_allocations(context.year, site.allocation_key, exclude=ids)
        planned = {c.item.pk: _allocation(c, site.allocation_key) for c in candidates}
    plans: list[PartPlan] = []
    for candidate in candidates:
        mine = candidate.item.pk
        others = (*stored, *(a for k, a in planned.items() if k != mine and a is not None))
        placed = _draft_findings(candidate, context, others)
        found.extend(placed)
        if any(not f.is_hint for f in placed):
            continue
        draft = candidate.draft
        plans.append(
            PartPlan(
                mine,
                candidate.item.part_no,
                draft is not None,
                0 if draft is None else draft.lock_version,
                _content(candidate),
            )
        )
    return tuple(plans)


def _audit(actor: Actor, import_id: uuid.UUID, step: str, *, accepted: bool) -> None:
    """AU-30: step and result only, no values (02 10.2)."""
    audit.record(
        action="supplier_import.attempted",
        object_type="suppliers_import_log",
        object_id=import_id,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        supplier_org_id=actor.org_id,
        new={"step": step, "result": "angenommen" if accepted else "abgelehnt"},
    )


def check_supplier_csv(actor: Actor, request_id: uuid.UUID, upload: Upload) -> uuid.UUID:
    """Stage 1 (RZ-50, ORG EDIT): log invalid with the report, or stage and log validated."""
    authorize(actor, "RZ-50")
    table = read(upload.content)
    with acting_as(actor):
        lock_exclusive(LockNamespace.SUPPLIER_IMPORT, request_id)
        request = request_of(request_id)
        _open(request)
        checked = check_rows(request, table)
        staged: dict[str, object] = {"counts": {"request_id": str(request.pk)}}
        if not checked.errors:
            staged = {
                "staged_upload_id": staging.stage(
                    KIND, upload.content, created_by_id=actor.user_id, supplier_org_id=actor.org_id
                ),
                "fingerprint": checked.fingerprint(),
                "counts": checked.counts(request.pk),
            }
        log = ImportLog.objects.create(
            supplier_org_id=actor.org_id,
            import_id=uuid.uuid7(),
            version=1,
            kind=KIND,
            state="invalid" if checked.errors else "validated",
            file_name=upload.name[:FILE_NAME_MAX],
            file_size=len(upload.content),
            row_count=len(table.rows),
            sha256=staging.sha256(upload.content),
            report=report(checked.findings),
            recorded_by_id=actor.user_id,
            **staged,
        )
        _audit(actor, log.import_id, "Prüfung", accepted=not checked.errors)
    return log.import_id


def latest_log(import_id: uuid.UUID) -> ImportLog | None:
    return ImportLog.objects.filter(import_id=import_id, kind=KIND).order_by("-version").first()


def own_import(actor: Actor, import_id: uuid.UUID) -> ImportLog:
    """OWNSTG: only the user who checked the file sees the import (F02-43); else 404."""
    log = latest_log(import_id)
    if log is None or log.recorded_by_id != actor.user_id:
        raise NotFound()
    return log


def from_validated(log: ImportLog) -> None:
    """FROM: apply and discard only from validated (02 FROM; invalid is final)."""
    if log.state != "validated":
        text = TEXTS["E_STATUS_CHANGED"].format(status=STATE_LABELS[log.state])
        raise Conflict("E_STATUS_CHANGED", text=text)


def next_log(log: ImportLog, state: str, user_id: uuid.UUID) -> ImportLog:
    return ImportLog.objects.create(
        supplier_org_id=log.supplier_org_id,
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


def _locked(actor: Actor, import_id: uuid.UUID) -> ImportLog:
    """The import under the lock of its request (06 10.5), still validated."""
    log = own_import(actor, import_id)
    from_validated(log)
    lock_exclusive(LockNamespace.SUPPLIER_IMPORT, uuid.UUID(str(log.counts["request_id"])))
    log = own_import(actor, import_id)
    from_validated(log)
    return log


def _expire(actor: Actor, log: ImportLog) -> Applied:
    next_log(log, "expired", actor.user_id)
    staging.discard(log.staged_upload_id)
    _audit(actor, log.import_id, "Übernahme", accepted=False)
    return Applied("expired", "IMP_STALE")


def _changed_drafts(log: ImportLog, checked: Checked) -> Finding | None:
    """IMP_DRAFT_CHANGED: drafts saved since the check (GR-06); "Trotzdem übernehmen" = force."""
    seen = {
        str(part["item_id"]): part["lock_version"]
        for part in log.counts.get("parts", [])
        if isinstance(part, dict)
    }
    changed = [p.part_no for p in checked.plans if seen.get(str(p.item_id)) != p.lock_version]
    if not changed:
        return None
    code = "IMP_DRAFT_CHANGED_ONE" if len(changed) == 1 else "IMP_DRAFT_CHANGED"
    text = TEXTS[code].format(n=len(changed), parts=", ".join(changed))
    return Finding(0, "", "", "IMP_DRAFT_CHANGED", text)


def apply_supplier_csv(actor: Actor, import_id: uuid.UUID, *, force: bool = False) -> Applied:
    """Stage 2 (RZ-102, OWNSTG FROM NEXP): check again, then write every planned draft or none.
    Lock order: SUPPLIER_IMPORT of the request, calc inputs shared, the organization (06 6.5,
    P07a rule 7: whoever changes shares holds the organization)."""
    authorize(actor, "RZ-102")
    with acting_as(actor):
        log = _locked(actor, import_id)
        upload = staging.load(log.staged_upload_id, KIND)
        if upload is None or upload.expired:
            return _expire(actor, log)
        request = request_of(uuid.UUID(str(log.counts["request_id"])))
        _open(request)
        lock_calc_inputs_shared()
        accounts.lock_supplier_org(actor.org_id)
        checked = check_rows(request, read(upload.content))
        if checked.errors:
            _audit(actor, log.import_id, "Übernahme", accepted=False)
            return Applied("validated", "E_INVALID", tuple(capped(checked.findings)))
        if checked.fingerprint() != bytes(log.fingerprint or b""):
            return _expire(actor, log)
        changed = _changed_drafts(log, checked)
        if changed is not None and not force:
            return Applied("validated", "IMP_DRAFT_CHANGED", (changed,))
        items = DataRequestItem.objects.in_bulk([p.item_id for p in checked.plans])
        for plan in checked.plans:
            seen = None if force else plan.lock_version
            write_draft(actor, items[plan.item_id], plan.content, seen=seen)
        state = "applied" if checked.plans else "applied_no_changes"
        next_log(log, state, actor.user_id)
        staging.discard(log.staged_upload_id)
        _audit(actor, log.import_id, "Übernahme", accepted=True)
    return Applied(state)


def discard_supplier_csv(actor: Actor, import_id: uuid.UUID) -> None:
    """Discard (RZ-102 OWNSTG FROM): log discarded, delete the staged file."""
    authorize(actor, "RZ-102")
    with acting_as(actor):
        log = _locked(actor, import_id)
        next_log(log, "discarded", actor.user_id)
        staging.discard(log.staged_upload_id)


@dataclass(frozen=True, slots=True)
class UploadPage:
    request_id: uuid.UUID
    data_year: int


@dataclass(frozen=True, slots=True)
class PreviewPart:
    part_no: str
    action: str
    lines: int


@dataclass(frozen=True, slots=True)
class ImportPage:
    import_id: uuid.UUID
    request_id: uuid.UUID
    state: str
    state_label: str
    file_name: str
    file_size: int
    row_count: int
    parts: tuple[PreviewPart, ...]
    unchanged: int
    report: list[dict[str, object]]
    hints: int
    may_apply: bool


def upload_page(actor: Actor, request_id: uuid.UUID) -> UploadPage:
    """RZ-50: the upload form of an open request of the own organization (03 F.3)."""
    authorize(actor, "RZ-50")
    with acting_as(actor):
        request = request_of(request_id)
        _open(request)
    return UploadPage(request.pk, request.data_year)


def import_page(actor: Actor, request_id: uuid.UUID, import_id: uuid.UUID) -> ImportPage:
    """The report or the preview of an own import of the request (OWNSTG, 03 GR-11, GR-12)."""
    authorize(actor, "RZ-50")
    with acting_as(actor):
        log = own_import(actor, import_id)
    if str(log.counts.get("request_id")) != str(request_id):
        raise NotFound()
    parts = tuple(
        PreviewPart(
            str(part["part_no"]),
            "ersetzt Ihren Entwurf" if part["replaces"] else "neuer Entwurf",
            int(part["lines"]),
        )
        for part in log.counts.get("parts", [])
        if isinstance(part, dict)
    )
    report = list(log.report)
    return ImportPage(
        import_id=log.import_id,
        request_id=request_id,
        state=log.state,
        state_label=STATE_LABELS[log.state],
        file_name=log.file_name,
        file_size=log.file_size,
        row_count=log.row_count,
        parts=parts,
        unchanged=int(log.counts.get("unchanged", 0)),
        report=report,
        hints=sum(1 for line in report if str(line["code"]).startswith("H_")),
        may_apply=log.state == "validated" and can(actor, "RZ-102"),
    )
