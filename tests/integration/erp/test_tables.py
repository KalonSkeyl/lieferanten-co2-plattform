"""ML-04-6 (04 1.5): the part version references the catalog material by its key with PROTECT;
deleting a used material fails with 23503. RLS K2 and K7 of the ERP tables (02 IS-12, IS-31)."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, IntegrityError, connections

from co2platform.accounts.models import Organization
from co2platform.erp.models import Part, PartVersion, SupplierNumber, SupplierVersion
from co2platform.factors.models import Material
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_roles import OWNER_ALIAS

pytestmark = pytest.mark.django_db(transaction=True)

ADMIN = Actor(
    user_id=uuid.uuid7(), org_id=uuid.uuid7(), org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
)


def supplier(org: Organization) -> Actor:
    return Actor(
        user_id=uuid.uuid7(), org_id=org.pk, org_kind=OrgKind.SUPPLIER, role=Role.SUPPLIER_ADMIN
    )


def part_with_material() -> PartVersion:
    with acting_as(ADMIN):
        material = Material.objects.create(material_key="steel_unalloyed")
        part = Part.objects.create(part_no="T-ROHLING-ST")
        return PartVersion.objects.create(
            part=part,
            version=1,
            part_type="purchased",
            name="Rohling",
            base_unit="H87",
            kg_per_base_unit=10,
            material=material,
        )


def test_part_version_stores_the_material_key() -> None:
    version = part_with_material()
    with connections[OWNER_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT material_key FROM public.erp_part_version WHERE id = %s", [version.pk]
        )
        assert cursor.fetchone() == ("steel_unalloyed",)


def test_deleting_a_used_material_fails_with_23503() -> None:
    part_with_material()
    with pytest.raises(IntegrityError) as raised, connections[OWNER_ALIAS].cursor() as cursor:
        cursor.execute("DELETE FROM public.factors_material WHERE material_key = 'steel_unalloyed'")
    assert getattr(raised.value.__cause__, "sqlstate", None) == "23503"


def test_unknown_material_key_is_refused() -> None:
    with pytest.raises(IntegrityError), acting_as(ADMIN):
        part = Part.objects.create(part_no="T-1")
        PartVersion.objects.create(
            part=part,
            version=1,
            part_type="purchased",
            name="Teil",
            base_unit="H87",
            material_id="unobtainium",
        )


def test_assembly_with_supplier_is_refused() -> None:
    with pytest.raises(IntegrityError), acting_as(ADMIN):
        part = Part.objects.create(part_no="BG-1")
        PartVersion.objects.create(
            part=part,
            version=1,
            part_type="assembly",
            name="Baugruppe",
            base_unit="H87",
            supplier_no="S-1",
        )


def test_supplier_reads_only_its_own_supplier_version_and_no_numbers() -> None:
    own, other = (Organization.objects.create(kind="supplier", name=n) for n in ("A", "B"))
    with acting_as(ADMIN):
        for org in (own, other):
            SupplierVersion.objects.create(supplier_org=org, version=1, name=org.name, country="DE")
            SupplierNumber.objects.create(supplier_no=f"S-{org.name}", version=1, supplier_org=org)
    with acting_as(supplier(own)):
        assert list(SupplierVersion.objects.values_list("name", flat=True)) == ["A"]
        assert SupplierNumber.objects.count() == 0
        assert Part.objects.count() == 0


def test_supplier_cannot_write_erp_rows() -> None:
    org = Organization.objects.create(kind="supplier", name="A")
    with pytest.raises(DatabaseError, match="row-level security"), acting_as(supplier(org)):
        Part.objects.create(part_no="T-1")
