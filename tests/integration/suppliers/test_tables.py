"""ML-04-20 and ML-04-27 (04 1.5) at the supplier tables; RLS K4 of the draft (02 IS-04): the
operator sees no draft, a supplier only its own."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import pytest
from django.db import DatabaseError, IntegrityError

from co2platform.accounts.models import Organization, User
from co2platform.erp.models import Part
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.suppliers.models import (
    DataRequest,
    DataRequestItem,
    Dataset,
    DatasetDraft,
    DatasetVersion,
)
from tests.builders import active_user, operator_org, supplier_org

pytestmark = pytest.mark.django_db(transaction=True)


@dataclass(frozen=True)
class World:
    operator: Actor
    org_a: Organization
    user_a: User
    actor_a: Actor
    org_b: Organization
    actor_b: Actor
    part: Part


def supplier_actor(user: User) -> Actor:
    return Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind.SUPPLIER, role=Role.SUPPLIER_ADMIN
    )


@pytest.fixture
def world() -> World:
    operator = operator_org()
    admin = active_user(operator, role="operator_admin", email="admin@example.test")
    org_a, org_b = supplier_org("Lieferant A"), supplier_org("Lieferant B")
    user_a = active_user(org_a, role="supplier_admin", email="a@example.test")
    user_b = active_user(org_b, role="supplier_admin", email="b@example.test")
    actor = Actor(
        user_id=admin.pk, org_id=operator.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )
    with acting_as(actor):
        part = Part.objects.create(part_no="T-ROHLING-ST")
    return World(actor, org_a, user_a, supplier_actor(user_a), org_b, supplier_actor(user_b), part)


def item(world: World, org: Organization, year: int, ref: str) -> DataRequestItem:
    with acting_as(world.operator):
        request = DataRequest.objects.create(
            supplier_org=org, data_year=year, due_date=dt.date(year + 1, 3, 31)
        )
        return DataRequestItem.objects.create(
            supplier_org=org,
            data_request=request,
            item_ref=ref,
            data_year=year,
            part=world.part,
            part_no="T-ROHLING-ST",
            name="Rohling Stahl",
            base_unit="H87",
        )


def version(
    world: World, dataset: Dataset, line: DataRequestItem, number: int, carried: int | None
) -> None:
    DatasetVersion.objects.create(
        supplier_org=world.org_a,
        dataset=dataset,
        version=number,
        data_request_item=line,
        submitted_by=world.user_a,
        line_count=0,
        evidence_count=0,
        derivation_count=0,
        carried_over_from_version=carried,
        unit="H87",
        reference_period_end=dt.date(2024, 12, 31),
        entry_path="trade_goods",
        trading_goods_confirmed=True,
    )


def test_ml_04_20_carried_over_version_is_checked_by_the_guard_not_by_the_year(
    world: World,
) -> None:
    first, second = (
        item(world, world.org_a, 2024, "P-AAAAAA"),
        item(world, world.org_a, 2025, "P-BBBBBB"),
    )
    with acting_as(world.actor_a):
        dataset = Dataset.objects.create(
            supplier_org=world.org_a, part=world.part, data_year=2024, variant="hybrid"
        )
        version(world, dataset, first, 1, None)
        version(world, dataset, second, 2, 1)
    with pytest.raises(DatabaseError, match="E_VERSION_CONTEXT"), acting_as(world.actor_a):
        version(world, dataset, second, 3, 5)
    with acting_as(world.actor_a):
        assert DatasetVersion.objects.filter(dataset=dataset).count() == 2


@pytest.mark.parametrize("target", ["foreign", "unknown"])
def test_ml_04_27_foreign_and_unknown_item_give_the_same_error(world: World, target: str) -> None:
    foreign = item(world, world.org_b, 2025, "P-CCCCCC")
    item_id = foreign.pk if target == "foreign" else uuid.uuid7()
    with pytest.raises(IntegrityError) as caught, acting_as(world.actor_a):
        DatasetDraft.objects.create(
            supplier_org=world.org_a, data_request_item_id=item_id, updated_by=world.user_a
        )
    cause = caught.value.__cause__
    assert getattr(cause, "sqlstate", None) == "23503"
    diag = getattr(cause, "diag", None)
    assert getattr(diag, "constraint_name", None) == (
        "suppliers_dataset_draft_data_request_item_same_org_fk"
    )


def test_drafts_are_seen_only_by_their_organization(world: World) -> None:
    own = item(world, world.org_a, 2025, "P-DDDDDD")
    with acting_as(world.actor_a):
        DatasetDraft.objects.create(
            supplier_org=world.org_a, data_request_item=own, updated_by=world.user_a
        )
        assert DatasetDraft.objects.count() == 1
    with acting_as(world.actor_b):
        assert DatasetDraft.objects.count() == 0
    with acting_as(world.operator):
        assert DatasetDraft.objects.count() == 0
        assert DataRequestItem.objects.count() == 1
