"""The protocol table of the report exports (04 3.9 `reporting_report_export`; Plan P10a): operator
only (RLS K2), append only (rights S I), the CHECK of the format, the creation time stamped by the
database (co2p_20), and one audit entry export.created per row (02 AU-48)."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from django.db import IntegrityError, ProgrammingError

from co2platform.audit.models import AuditEvent
from co2platform.platform.access import Actor, acting_as
from co2platform.reporting.exports import export_run, record_export
from co2platform.reporting.models import ReportExport
from tests.builders import active_user, actor_of, operator_org, supplier_org
from tests.integration.runs.test_result_tables import scope3_head

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def admin() -> Actor:
    return actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))


def test_an_export_is_protocolled_with_its_audit_entry(admin: Actor) -> None:
    run = scope3_head(admin)
    with acting_as(admin):
        export_id = record_export(admin, run.pk)
        row = ReportExport.objects.get(pk=export_id)
        event = AuditEvent.objects.get(action="export.created")
        assert export_run(export_id) == run.pk
        assert export_run(uuid.uuid7()) is None
    assert (row.run_id, row.format, row.created_by_id) == (run.pk, "csv", admin.user_id)
    assert abs(row.created_at - dt.datetime.now(dt.UTC)) < dt.timedelta(minutes=1)
    assert (event.object_type, event.object_id) == ("reporting_report_export", export_id)
    assert event.new == {"run_id": str(run.pk), "format": "report"}


def test_only_the_operator_reads_and_writes_the_protocol(admin: Actor) -> None:
    run = scope3_head(admin)
    with acting_as(admin):
        export_id = record_export(admin, run.pk)
    supplier = actor_of(active_user(supplier_org(), role="supplier_admin", email="s@example.test"))
    with acting_as(supplier):
        assert ReportExport.objects.count() == 0
        assert export_run(export_id) is None
    with pytest.raises(ProgrammingError, match="row-level security"), acting_as(supplier):
        ReportExport.objects.create(run_id=run.pk, format="csv", created_by_id=supplier.user_id)


def test_the_protocol_is_append_only_and_checks_the_format(admin: Actor) -> None:
    run = scope3_head(admin)
    with acting_as(admin):
        record_export(admin, run.pk)
    with pytest.raises(ProgrammingError, match="permission denied"), acting_as(admin):
        ReportExport.objects.filter(run=run).update(format="pdf")
    with pytest.raises(ProgrammingError, match="permission denied"), acting_as(admin):
        ReportExport.objects.filter(run=run).delete()
    with pytest.raises(IntegrityError, match="rexp_050554ea_check"), acting_as(admin):
        ReportExport.objects.create(run_id=run.pk, format="json", created_by_id=admin.user_id)
