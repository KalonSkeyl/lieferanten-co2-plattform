"""ERP inputs of a run (05 2.1-2.5, 2.12) from the files under testdata/erp: versions at the cutoff,
keys of Plan P06b D17, a BOM that calc.bom.resolve walks, Q-52 total; the invitation file too."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from django.utils import timezone

from co2platform.calc.bom import resolve
from co2platform.calc.types import PartType, Purchase
from co2platform.erp.calc_inputs import (
    product_inputs,
    product_numbers,
    purchase_inputs,
    supplier_inputs,
)
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.erp.invitations import check_invitation_import
from co2platform.erp.models import ImportLog, SupplierNumber
from co2platform.factors.models import Material, MaterialAlias
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from tests.builders import active_user, operator_org

pytestmark = pytest.mark.django_db(transaction=True)

TESTDATA = Path(__file__).resolve().parents[3] / "testdata" / "erp"


@pytest.fixture
def admin() -> Actor:
    org = operator_org()
    user = active_user(org, role="operator_admin", email="admin@example.test")
    actor = Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )
    with acting_as(actor):
        steel = Material.objects.create(material_key="steel_unalloyed")
        Material.objects.create(material_key="aluminium_primary")
        MaterialAlias.objects.create(
            material=steel, alias_text="S235JR", alias_normalized="S235JR", origin="curated"
        )
    return actor


def imported(actor: Actor, parts: bytes, bom: bytes | None = None) -> None:
    import_id = check_erp_import(
        actor,
        parts=Upload("parts.csv", parts),
        bom=None if bom is None else Upload("bom.csv", bom),
    )
    assert apply_erp_import(actor, import_id).code is None


def sample(name: str) -> bytes:
    return (TESTDATA / name).read_bytes()


def org_of(actor: Actor, number: str) -> str:
    with acting_as(actor):
        return str(SupplierNumber.objects.get(supplier_no=number).supplier_org_id)


def test_product_inputs_of_the_testdata_resolve_in_calc(admin: Actor) -> None:
    imported(admin, sample("parts.csv"), sample("bom.csv"))
    with acting_as(admin):
        inputs = product_inputs("PG-4711", timezone.now())
    assert inputs is not None
    assert inputs.product.root_bom_id == "PG-4711"
    assert [b.bom_id for b in inputs.boms] == ["BG-DECKEL", "PG-4711"]
    parts = {p.part_id: p for p in inputs.parts}
    assert sorted(parts) == ["BG-DECKEL", "T-DECKEL-AL", "T-ROHLING-ST", "T-SCHRAUBE"]
    assert parts["BG-DECKEL"].part_type is PartType.ASSEMBLY
    assert parts["BG-DECKEL"].bom_id == "BG-DECKEL"
    screw = parts["T-SCHRAUBE"]
    assert (screw.material, screw.kg_per_base_unit) == ("steel_unalloyed", Decimal("0.02"))
    assert screw.supplier_id == org_of(admin, "S-NORM")
    assert len(screw.unit_history) == 1
    leaves = resolve("PG-4711", {b.bom_id: b for b in inputs.boms}, parts)
    assert isinstance(leaves, tuple)
    assert [(leaf.part_id, leaf.quantity) for leaf in leaves] == [
        ("T-ROHLING-ST", Decimal(1)),
        ("T-DECKEL-AL", Decimal(1)),
        ("T-SCHRAUBE", Decimal(8)),
    ]


def test_purchase_inputs_sum_the_year_q_52(admin: Actor) -> None:
    imported(admin, sample("parts.csv"))
    with acting_as(admin):
        inputs = purchase_inputs(2025, timezone.now())
        empty = purchase_inputs(2024, timezone.now())
    assert inputs.purchases == (
        Purchase(part_id="T-DECKEL-AL", quantity=Decimal(2400), value_eur=Decimal(31200)),
        Purchase(part_id="T-ROHLING-ST", quantity=Decimal(2400), value_eur=Decimal(86400)),
        Purchase(part_id="T-SCHRAUBE", quantity=Decimal(19200), value_eur=Decimal(1920)),
    )
    assert inputs.procurement_total_eur == Decimal(119520)
    assert [p.part_id for p in inputs.parts] == ["T-DECKEL-AL", "T-ROHLING-ST", "T-SCHRAUBE"]
    assert (empty.purchases, empty.procurement_total_eur, empty.parts) == ((), None, ())


def test_the_cutoff_picks_the_version_and_deleted_means_absent(admin: Actor) -> None:
    before = timezone.now()
    imported(admin, sample("parts.csv"), sample("bom.csv"))
    first = timezone.now()
    lines = sample("parts.csv").decode().splitlines()
    changed = [line.replace(";AT;", ";DE;") for line in lines if not line.startswith("T-SCHRAUBE;")]
    bom = [line for line in sample("bom.csv").decode().splitlines() if "T-SCHRAUBE" not in line]
    imported(admin, "\n".join([*changed, ""]).encode(), "\n".join([*bom, ""]).encode())
    with acting_as(admin):
        assert product_inputs("PG-4711", before) is None
        old = product_inputs("PG-4711", first)
        new = product_inputs("PG-4711", timezone.now())
        countries_then = {s.supplier_id: s.country for s in supplier_inputs(first)}
        countries_now = {s.supplier_id: s.country for s in supplier_inputs(timezone.now())}
    assert old is not None
    assert new is not None
    assert "T-SCHRAUBE" in {p.part_id for p in old.parts}
    assert "T-SCHRAUBE" not in {p.part_id for p in new.parts}
    alu = org_of(admin, "S-ALU")
    assert (countries_then[alu], countries_now[alu]) == ("AT", "DE")
    assert list(countries_now) == sorted(countries_now)


def test_the_invitation_testdata_checks_clean(admin: Actor) -> None:
    imported(admin, sample("parts.csv"))
    import_id = check_invitation_import(
        admin, file_name="invitations.csv", content=sample("invitations.csv")
    )
    with acting_as(admin):
        log = ImportLog.objects.filter(import_id=import_id).latest("version")
    assert (log.state, log.counts) == ("validated", {"invitations": 3, "suppliers": 3})


def test_k81_09_the_unit_history_has_one_entry_per_change_of_the_base_unit(admin: Actor) -> None:
    """05 2.4, Review P04 rule 1: the cutoff between two versions picks the right history."""
    imported(admin, sample("parts.csv"), sample("bom.csv"))
    between = timezone.now()
    metres = sample("parts.csv").decode().replace("Deckel Alu;;H87", "Deckel Alu;;MTR")
    imported(admin, metres.encode())
    with acting_as(admin):
        then = product_inputs("PG-4711", between)
        now = product_inputs("PG-4711", timezone.now())
    assert then is not None
    assert now is not None
    lid_then = {p.part_id: p for p in then.parts}["T-DECKEL-AL"]
    lid_now = {p.part_id: p for p in now.parts}["T-DECKEL-AL"]
    assert (lid_then.base_unit, [unit for _at, unit in lid_then.unit_history]) == ("H87", ["H87"])
    assert (lid_now.base_unit, [unit for _at, unit in lid_now.unit_history]) == (
        "MTR",
        ["H87", "MTR"],
    )
    (first_at, _), (second_at, _) = lid_now.unit_history
    assert first_at == lid_then.unit_history[0][0]
    assert first_at < between < second_at


def test_k81_07_product_numbers_lists_the_live_products_at_the_cutoff(admin: Actor) -> None:
    before = timezone.now()
    imported(admin, sample("parts.csv"), sample("bom.csv"))
    first = timezone.now()
    without_product = [
        line for line in sample("parts.csv").decode().splitlines() if not line.startswith("PG-")
    ]
    imported(admin, "\n".join([*without_product, ""]).encode())
    with acting_as(admin):
        assert product_numbers(before) == ()
        assert product_numbers(first) == ("PG-4711",)
        assert product_numbers(timezone.now()) == ()
