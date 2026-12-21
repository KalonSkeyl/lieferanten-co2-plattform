"""The demo generator (Plan P09b D10): a fixed small dataset built with the services; a product
run on it gives the value computed here by hand."""

from __future__ import annotations

import ast
import pathlib
import uuid
from decimal import Decimal

import pytest

from co2platform.accounts.models import Organization
from co2platform.erp.calc_inputs import product_id
from co2platform.erp.models import PartPurchase, PartVersion
from co2platform.factors.models import FactorSetActivation
from co2platform.platform.access import Actor, acting_as
from co2platform.runs.models import ProductResult
from co2platform.runs.services import start_run
from co2platform.suppliers.demo import Demo, build_demo, reference_year
from co2platform.suppliers.models import DatasetVersion
from tests.builders import active_user, actor_of, operator_org

pytestmark = pytest.mark.django_db(transaction=True)


def member(org_id: uuid.UUID) -> Actor:
    org = Organization.objects.get(pk=org_id)
    return actor_of(active_user(org, role="supplier_member", email=f"{org_id}@example.test"))


def demo() -> tuple[Actor, Demo]:
    admin = actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))
    return admin, build_demo(admin, member)


def test_the_demo_has_four_purchased_parts_of_year_b_and_an_approved_hybrid_dataset() -> None:
    admin, built = demo()
    assert built.data_year == reference_year()
    with acting_as(admin):
        purchases = sorted(
            PartPurchase.objects.values_list("part__part_no", "year", "quantity", "value_eur")
        )
        version = DatasetVersion.objects.get(pk=built.dataset_version_id)
        active = FactorSetActivation.objects.order_by("-activated_at").first()
        names = set(Organization.objects.filter(kind="supplier").values_list("name", flat=True))
        kabel = PartVersion.objects.get(part__part_no="T-KABEL-CU")
    year = built.data_year
    assert purchases == [
        ("T-DECKEL-AL", year, Decimal(2400), Decimal(19200)),
        ("T-KABEL-CU", year, Decimal(500), Decimal(2500)),
        ("T-ROHLING-ST", year, Decimal(2400), Decimal(86400)),
        ("T-WELLE-ST", year, Decimal(1000), Decimal(12000)),
    ]
    assert (version.entry_path, version.approved_at is not None) == ("hybrid_site", True)
    assert active is not None and active.factor_set_version_id == built.factor_set_version_id
    assert names == {"Stahl S GmbH", "Alu A GmbH", "Kupfer K GmbH"}
    assert kabel.part_type == "purchased"


def test_a_product_run_on_the_demo_gives_the_hand_computed_pcf() -> None:
    """Per piece: T-ROHLING-ST 10/1 000 000 x (500 000 + 300 000) + 10.2 x 1.65 = 8 + 16.83;
    T-DECKEL-AL 2 x 11.6 = 23.2; T-WELLE-ST 4 x 1.65 = 6.6; PCF 54.63."""
    admin, built = demo()
    run_id = start_run(admin, built.product_id)
    with acting_as(admin):
        result = ProductResult.objects.get(run_id=run_id)
    assert (result.status, result.pcf) == ("complete", Decimal("54.63"))


def test_the_product_id_of_a_number_is_read_through_the_erp_module() -> None:
    admin, built = demo()
    with acting_as(admin):
        assert product_id("PG-4711") == built.product_id
        assert product_id("PG-0000") is None


def test_the_demo_generator_imports_no_model_of_another_app() -> None:
    """Only the owning app imports its models (reviews P08, P09a): the demo reads ids through the
    services and readers of erp and factors."""
    source = pathlib.Path(build_demo.__code__.co_filename).read_text(encoding="utf-8")
    imported = [
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module is not None
    ]
    foreign = [
        name
        for name in imported
        if name.endswith(".models") and not name.startswith("co2platform.suppliers")
    ]
    assert foreign == []
