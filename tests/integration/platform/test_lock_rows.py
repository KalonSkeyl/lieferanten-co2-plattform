"""lock_rows (06 7.3): only tables of ROW_LOCK_TABLES, only inside a transaction."""

from __future__ import annotations

import pytest
from django.db import transaction
from django.db.transaction import TransactionManagementError

from co2platform.accounts.models import Organization
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.locks import lock_rows
from tests.probe.models import ProbeRecord

pytestmark = pytest.mark.django_db(transaction=True)


def test_lock_rows_refuses_a_table_outside_the_inventory() -> None:
    with pytest.raises(ValueError, match="probe_record"), transaction.atomic(using=APP_ALIAS):
        lock_rows(ProbeRecord.objects.all(), no_key=True)


def test_lock_rows_needs_a_transaction() -> None:
    with pytest.raises(TransactionManagementError):
        lock_rows(Organization.objects.all(), no_key=True)
