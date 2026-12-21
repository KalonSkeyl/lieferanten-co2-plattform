"""The state of the data delivery per supplier for one data year (03 J.1 "Anfrage-Status live
aus PR-C"; 06 5.3 `request_status_by_supplier`): requested, submitted and approved items, read
live with the one status rule `status.item_states` (P08 review rule 4, rule 7), and the due date
of the open request. The target tracking of reporting reads it (Plan P10a)."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from co2platform.suppliers.models import DataRequest, DataRequestItem
from co2platform.suppliers.status import ItemStatus, item_states


@dataclass(frozen=True, slots=True)
class RequestProgress:
    """Items not cancelled of one supplier and year; `submitted` are in review now."""

    requested: int
    submitted: int
    approved: int
    due_date: dt.date | None


def request_status_by_supplier(data_year: int) -> dict[uuid.UUID, RequestProgress]:
    """Per supplier organization with an item of the year; four queries. Inside acting_as
    (operator)."""
    items = list(DataRequestItem.objects.filter(data_year=data_year, cancelled_at__isnull=True))
    states = item_states(items)
    due = dict(
        DataRequest.objects.filter(data_year=data_year, status="open").values_list(
            "supplier_org_id", "due_date"
        )
    )
    counts: dict[uuid.UUID, list[int]] = {}
    for item in items:
        found = counts.setdefault(item.supplier_org_id, [0, 0, 0])
        found[0] += 1
        found[1] += states[item.pk] is ItemStatus.SUBMITTED
        found[2] += states[item.pk] is ItemStatus.APPROVED
    return {
        org_id: RequestProgress(requested, submitted, approved, due.get(org_id))
        for org_id, (requested, submitted, approved) in counts.items()
    }
