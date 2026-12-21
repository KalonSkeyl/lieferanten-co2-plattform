"""The protocol of the report exports (04 3.9 `reporting_report_export`; 02 AU-48; Plan P10a):
one row and one audit entry `export.created` per generated report. The file itself is not
stored; the download generates it again from the run of the row (04 3.9, deterministic)."""

from __future__ import annotations

import uuid
from typing import Final

from co2platform.audit.api import record
from co2platform.platform.access import Actor
from co2platform.reporting.models import ReportExport

REPORT_FORMAT: Final = "csv"
AUDIT_FORMAT: Final = "report"  # 03 K.3 audit: Format `pact` oder `report`


def record_export(actor: Actor, run_id: uuid.UUID) -> uuid.UUID:
    """Inside acting_as (operator): the protocol row and its audit entry; the id of the row."""
    row = ReportExport.objects.create(
        run_id=run_id, format=REPORT_FORMAT, created_by_id=actor.user_id
    )
    record(
        action="export.created",
        object_type="reporting_report_export",
        object_id=row.pk,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        new={"run_id": str(run_id), "format": AUDIT_FORMAT},
    )
    return row.pk


def export_run(export_id: uuid.UUID) -> uuid.UUID | None:
    """Inside acting_as: the run of a report export, None if there is none (also under RLS)."""
    return (
        ReportExport.objects.filter(pk=export_id, format=REPORT_FORMAT)
        .values_list("run_id", flat=True)
        .first()
    )
