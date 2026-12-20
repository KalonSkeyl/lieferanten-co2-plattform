"""ML-04-21 (04 1.5): the invitation CHECK sees the stamped created_at, not the given 2020 value
(with 2020-01-01 the 14-day CHECK would fail with 23514). Stamp kind b on insert: P01
test_stamp_refuses_a_value_on_insert."""

from __future__ import annotations

import datetime as dt

import pytest

from co2platform.accounts.models import Invitation
from tests.probe.helpers import Tenants

pytestmark = pytest.mark.django_db


def test_invitation_check_sees_the_stamped_created_at(tenants: Tenants) -> None:
    given = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
    invitation = Invitation.objects.create(
        org=tenants.org_a,
        is_placeholder=True,
        email="new@example.test",
        role="supplier_admin",
        created_at=given,
        expires_at=dt.datetime(2020, 1, 21, tzinfo=dt.UTC),
    )
    invitation.refresh_from_db(fields=["created_at"])
    assert invitation.created_at > given
