"""PACT files of product runs (03 K.2 Nr. 4 and 5; 05 13; 06 10.6; RZ-88, audit AU-48, AU-60).

create_export checks the blocks again, keeps one export row per (run, product) with the PACT id,
the time of the first export, the predecessors and the checksum, and builds the file from the
stored run at its cutoff. A refusal is an answer, not an exception (06 7.3): the audit entry
export.blocked stays. The file holds the new footprint and, with predecessors, the last one as
Deprecated (05 13.7). The status is derived from the chain (04 reporting_pact_export, 06 10.6):
an export that a later one names is delivered again as Deprecated; its stored checksum stays the
one of the file as first made (K88-01).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, replace
from typing import Any, Final

from django.db import transaction
from django.utils import timezone

from co2platform.accounts.policy import authorize
from co2platform.accounts.setup import company_data_at
from co2platform.audit import api as audit
from co2platform.erp.calc_inputs import product_facts
from co2platform.factors.calc_inputs import fossil_carbon
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.db_context import database_clock
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import NotFound
from co2platform.platform.locks import LockNamespace, lock_exclusive
from co2platform.platform.logging import log_event
from co2platform.reporting import pact
from co2platform.reporting.models import PactExport
from co2platform.runs.selectors import ExportResult, display_number, export_run
from co2platform.runs.services import latest_completed
from co2platform.suppliers.calc_inputs import site_facts

logger = logging.getLogger(__name__)
CREATE_ROW: Final = "RZ-88"
VIEW_ROW: Final = "RZ-87"
WARNING_EXEMPTED: Final = (
    "Ausschlussanteil ab 3 %: Abweichung von PACT 3.3.1.2 wird im Kommentar offengelegt."
)
WARNING_ESTIMATE: Final = "Schätzanteil (nur Materialherstellung) {est} %: Hinweis im Kommentar."
WARNING_NEWER_RUN: Final = (
    "Für dieses Produkt gibt es einen neueren Lauf ({date}). Die Datei zeigt den älteren Stand "
    "als aktiv."
)
EXEMPTED_SHOWN: Final = "5 % (feste Vorgabe der Plattform, noch ohne Eingabe am Produkt)"
FORMAT: Final = "pact"
ATTEMPTS: Final = 3
SAFE_NAME: Final = re.compile(r"[^A-Za-z0-9._-]")


class ChecksumMismatch(RuntimeError):
    """The file of a stored export came out different (06 10.6): it is not delivered."""


class _SecondPassed(Exception):
    """The database clock passed a full second between reading it and the insert."""


@dataclass(frozen=True, slots=True)
class ExportFile:
    name: str
    content: bytes


@dataclass(frozen=True, slots=True)
class Refused:
    """The blocks of 05 13.6 that apply when the file is to be made (409, 03 K.2 Nr. 4)."""

    run_id: uuid.UUID
    blocks: tuple[pact.Block, ...]


def basis_of(run_id: uuid.UUID) -> pact.Basis:
    """Inside acting_as: everything of the run at its cutoff; NotFound for an unknown run."""
    run = export_run(run_id)
    if run is None:
        raise NotFound()
    positions = () if run.result is None else run.result.positions
    materials = sorted({p.material for p in positions if p.material})
    sites = [p.site_year_version_id for p in positions if p.site_year_version_id is not None]
    return pact.Basis(
        run=run,
        product=None if run.product_id is None else product_facts(run.product_id, run.cutoff),
        company=company_data_at(run.cutoff),
        materials=fossil_carbon(materials, run.cutoff),
        sites=site_facts(sites),
    )


def file_name(basis: pact.Basis) -> str:
    """03 K.2 Nr. 4: pact_{product_no}_{B}_{run_id 8 characters}.json; characters outside
    A-Z a-z 0-9 . _ - of the ERP number become '_'."""
    number = SAFE_NAME.sub("_", basis.product.product_no if basis.product else "")
    return f"pact_{number}_{basis.run.run_year}_{str(basis.run.run_id)[:8]}.json"


def _last_deprecated(preceding: list[uuid.UUID]) -> dict[str, Any] | None:
    """The footprint of the last predecessor as Deprecated (05 13.7); it does not depend on the
    new export, so it is built once and the heavy read of its run copy stays out of any retry."""
    if not preceding:
        return None
    last = PactExport.objects.get(pk=preceding[-1])
    return pact.footprint(
        basis_of(last.run_id),
        export_id=last.export_id,
        created=last.created_at,
        preceding=last.preceding_export_ids,
        status="Deprecated",
    )


def _footprints(
    basis: pact.Basis,
    export_id: uuid.UUID,
    created: dt.datetime,
    preceding: list[uuid.UUID],
    last: dict[str, Any] | None,
    status: str = "Active",
) -> list[dict[str, Any]]:
    """The new footprint and, with predecessors, the last one again as Deprecated (05 13.7)."""
    found = [
        pact.footprint(
            basis, export_id=export_id, created=created, preceding=preceding, status=status
        )
    ]
    if last is not None:
        found.append(last)
    return found


def _insert(
    actor: Actor, basis: pact.Basis, product_id: uuid.UUID, configuration_id: uuid.UUID
) -> tuple[PactExport, bytes] | pact.Block:
    """A new export row: id v4, the predecessors oldest first and the checksum of the file.

    The stamp trigger sets created_at, the file names it to the second (05 13.2); the file is
    built for the second of the database clock before the insert, and the insert is undone and
    tried again when the stamp lies in a later second.
    """
    run = basis.run
    preceding = list(
        PactExport.objects.filter(product_id=product_id)
        .order_by("created_at", "export_id")
        .values_list("export_id", flat=True)
    )
    last = _last_deprecated(preceding)
    for _attempt in range(ATTEMPTS):
        export_id, second = uuid.uuid4(), database_clock().replace(microsecond=0)
        document = {"data": _footprints(basis, export_id, second, preceding, last)}
        if (block := pact.schema_invalid(pact.schema_errors(document), run.run_id)) is not None:
            return block
        content = pact.encode(document)
        try:
            with transaction.atomic(using=APP_ALIAS):
                row = PactExport.objects.create(
                    export_id=export_id,
                    run_id=run.run_id,
                    product_id=product_id,
                    configuration_id=configuration_id,
                    file_sha256=hashlib.sha256(content).hexdigest(),
                    preceding_export_ids=preceding,
                    created_by_id=actor.user_id,
                )
                row.refresh_from_db(fields=["created_at"])
                if row.created_at.replace(microsecond=0) != second:
                    raise _SecondPassed
        except _SecondPassed:
            continue
        return row, content
    raise RuntimeError("the database clock passed a second on every attempt")


def _stored_file(row: PactExport, basis: pact.Basis) -> bytes:
    """The file of a stored export, built again; a different checksum is not delivered.

    The checksum is that of the file as first made (status Active). An export that a later one
    names among its predecessors goes out with its own footprint as Deprecated (K88-01).
    """
    last = _last_deprecated(row.preceding_export_ids)
    document = {
        "data": _footprints(basis, row.export_id, row.created_at, row.preceding_export_ids, last)
    }
    content = pact.encode(document)
    if hashlib.sha256(content).hexdigest() != row.file_sha256:
        log_event(
            logger,
            "export_checksum_mismatch",
            level=logging.ERROR,
            export_id=str(row.export_id),
            run_id=str(row.run_id),
        )
        raise ChecksumMismatch(str(row.export_id))
    if PactExport.objects.filter(preceding_export_ids__contains=[row.export_id]).exists():
        replaced = _footprints(
            basis, row.export_id, row.created_at, row.preceding_export_ids, last, "Deprecated"
        )
        return pact.encode({"data": replaced})
    return content


def _refuse(actor: Actor, run_id: uuid.UUID, blocks: tuple[pact.Block, ...]) -> Refused:
    audit.record(
        action="export.blocked",
        object_type="run",
        object_id=run_id,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        new={
            "run_id": str(run_id),
            "format": FORMAT,
            "codes": ", ".join(b.code for b in blocks),
        },
    )
    return Refused(run_id, blocks)


def create_export(actor: Actor, run_id: uuid.UUID) -> ExportFile | Refused:
    """RZ-88 (RUNP: a completed product run without block): the PACT file of the run.

    One export per run and product; a second call gives the same id, created and file (03 K.2
    Nr. 5). The product lock keeps two exports of the same product apart, so that each names
    all earlier ones (05 13.2).
    """
    authorize(actor, CREATE_ROW)
    with acting_as(actor):
        basis = basis_of(run_id)
        if blocks := pact.blocks(basis):
            return _refuse(actor, run_id, blocks)
        product_id, company, product = basis.run.product_id, basis.company, basis.product
        if product_id is None or company is None or product is None:
            raise ValueError("a basis without blocks names its product and company")
        lock_exclusive(LockNamespace.PACT_EXPORT, product_id)
        row = PactExport.objects.filter(run_id=run_id, product_id=product_id).first()
        if row is None:
            made = _insert(actor, basis, product_id, company.configuration_id)
            if isinstance(made, pact.Block):
                return _refuse(actor, run_id, (made,))
            row, content = made
        else:
            content = _stored_file(row, basis)
        product_ids = [pact.product_urn(company, product)]
        audit.record(
            action="export.created",
            object_type="pact_export",
            object_id=row.export_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            new={
                "run_id": str(run_id),
                "export_id": str(row.export_id),
                "format": FORMAT,
                "product_ids": ", ".join(product_ids),
            },
        )
    return ExportFile(file_name(basis), content)


@dataclass(frozen=True, slots=True, kw_only=True)
class PactPreview:
    """The export preview of 03 K.2 Nr. 2 and 3: every block, or the figures, the comment and
    the warnings of the file to be made."""

    run_id: uuid.UUID
    product_no: str
    run_year: int
    label: str
    blocks: tuple[pact.Block, ...]
    figures: tuple[tuple[str, str], ...] = ()
    comments: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _preview_blocks(basis: pact.Basis) -> tuple[pact.Block, ...]:
    """The blocks of 05 13.6; without one, the schema check of the file as it would be made."""
    if blocks := pact.blocks(basis):
        return blocks
    candidate = pact.footprint(basis, export_id=uuid.uuid4(), created=timezone.now(), preceding=())
    block = pact.schema_invalid(pact.schema_errors({"data": [candidate]}), basis.run.run_id)
    return () if block is None else (block,)


def _figures(result: ExportResult) -> tuple[tuple[str, str], ...]:
    dqr = result.dqr or (None, None, None)
    return (
        ("PCF", f"{display_number(result.pcf, 2)} kg CO2e je Stück"),
        ("Produktmasse", f"{display_number(result.product_mass, 3)} kg"),
        ("Primärdatenanteil (PACT)", f"{display_number(result.pds, 1)} %"),
        (
            "Datenqualität (PACT)",
            f"technologisch {display_number(dqr[0], 1)}, geografisch "
            f"{display_number(dqr[1], 1)}, zeitlich {display_number(dqr[2], 1)}",
        ),
        ("Ausschlussanteil", EXEMPTED_SHOWN),
    )


def _warnings(result: ExportResult, newer: dt.datetime | None) -> tuple[str, ...]:
    """03 K.2 Nr. 3: block 2 always (fixed 5 %, D3), block 3 with an estimated share; with a
    newer completed run of the product the note of 03 PR-K.A2 (no block, K88-04)."""
    found = [WARNING_EXEMPTED]
    if result.pcf_estimated > 0:
        found.append(WARNING_ESTIMATE.format(est=display_number(result.est_share, 1)))
    if newer is not None:
        date = timezone.localtime(newer).strftime("%d.%m.%Y")
        found.append(WARNING_NEWER_RUN.format(date=date))
    return tuple(found)


def _newer_run_cutoff(basis: pact.Basis) -> dt.datetime | None:
    """The cutoff of the last completed run of the product when it is not this run."""
    product_id = basis.run.product_id
    latest = None if product_id is None else latest_completed("product", product_id)
    if latest is None or latest == basis.run.run_id:
        return None
    newest = export_run(latest)
    return None if newest is None else newest.cutoff


def preview(actor: Actor, run_id: uuid.UUID, refused: Refused | None = None) -> PactPreview:
    """RZ-87: the preview of a run; with `refused` the blocks found at creation (03 K.2 Nr. 4,
    the same block list)."""
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        basis = basis_of(run_id)
        blocks = refused.blocks if refused is not None else _preview_blocks(basis)
        newer = None if blocks else _newer_run_cutoff(basis)
    head = PactPreview(
        run_id=run_id,
        product_no=basis.product.product_no if basis.product else "",
        run_year=basis.run.run_year,
        label=pact.LABEL,
        blocks=blocks,
    )
    result = basis.run.result
    if blocks or result is None:
        return head
    return replace(
        head,
        figures=_figures(result),
        comments=pact.comments(basis),
        warnings=_warnings(result, newer),
    )
