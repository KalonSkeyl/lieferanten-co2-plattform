"""Two-stage ERP import of 06 10.4 with the change logic of 03 B.3 (AK-020, AK-041, AK-053,
AK-700 for ERP files), the new suppliers of RZ-04 and the audit of 02 AU-04, AU-21, AU-22, AU-54."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError
from django.db.models.functions import Now

from co2platform.accounts.models import Organization
from co2platform.audit.models import AuditEvent
from co2platform.erp import changes, imports
from co2platform.erp.changes import Plan, Stock
from co2platform.erp.imports import (
    Upload,
    apply_erp_import,
    check_erp_import,
    discard_erp_import,
)
from co2platform.erp.models import (
    Bom,
    BomPosition,
    BomVersion,
    ImportLog,
    PartPurchase,
    PartVersion,
    ProductVersion,
    SupplierNumber,
    SupplierVersion,
)
from co2platform.factors.models import Material, MaterialAlias
from co2platform.platform import limits, staging
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import Conflict, Forbidden, NotFound, ValidationFailed
from co2platform.platform.models import StagedUpload
from tests.builders import (
    AK_020_BOM,
    AK_020_PARTS,
    ERP_BOM_HEADER,
    ERP_PARTS_HEADER,
    active_user,
    csv_file,
    operator_org,
    supplier_org,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def admin() -> Actor:
    org = operator_org()
    user = active_user(org, role="operator_admin", email="admin@example.test")
    with acting_as(
        Actor(user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN)
    ):
        Material.objects.create(material_key="steel_unalloyed")
        aluminium = Material.objects.create(material_key="aluminium_primary")
        MaterialAlias.objects.create(
            material=aluminium, alias_text="Alu", alias_normalized="ALU", origin="curated"
        )
    return Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )


@pytest.fixture
def member(admin: Actor) -> Actor:
    org = Organization.objects.get(pk=admin.org_id)
    user = active_user(org, role="operator_member", email="member@example.test")
    return Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_MEMBER
    )


def check(
    actor: Actor,
    parts: tuple[str, ...] | None = AK_020_PARTS,
    bom: tuple[str, ...] | None = AK_020_BOM,
) -> uuid.UUID:
    return check_erp_import(
        actor,
        parts=None if parts is None else Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *parts)),
        bom=None if bom is None else Upload("bom.csv", csv_file(ERP_BOM_HEADER, *bom)),
    )


def log(actor: Actor, import_id: uuid.UUID) -> ImportLog:
    with acting_as(actor):
        return ImportLog.objects.filter(import_id=import_id).latest("version")


def codes(actor: Actor, import_id: uuid.UUID) -> list[str]:
    return [str(line["code"]) for line in log(actor, import_id).report]


def actions(actor: Actor) -> list[str]:
    with acting_as(actor):
        return list(
            AuditEvent.objects.order_by("occurred_at", "id").values_list("action", flat=True)
        )


def applied(
    actor: Actor,
    parts: tuple[str, ...] | None = AK_020_PARTS,
    bom: tuple[str, ...] | None = AK_020_BOM,
) -> uuid.UUID:
    import_id = check(actor, parts, bom)
    assert apply_erp_import(actor, import_id).code is None, codes(actor, import_id)
    return import_id


def test_ak_020_preview_counts_then_apply_creates_everything(admin: Actor) -> None:
    import_id = check(admin)
    first = log(admin, import_id)
    assert first.state == "validated"
    assert {k: v for k, v in first.counts.items() if v and not k.endswith("_file")} == {
        "parts_new": 2,
        "products_new": 1,
        "suppliers_new": 2,
        "purchases_new": 1,
        "boms_changed": 1,
        "positions_new": 2,
    }
    assert apply_erp_import(admin, import_id).state == "applied"
    with acting_as(admin):
        blank = PartVersion.objects.get(part__part_no="T-ROHLING-ST")
        assert (blank.version, blank.kg_per_base_unit, blank.material_id, blank.supplier_no) == (
            1,
            Decimal(10),
            "steel_unalloyed",
            "S-STAHL",
        )
        product = ProductVersion.objects.get(product__product_no="PG-4711")
        assert (product.name_company, product.description) == ("Pumpengehäuse", "Pumpengehäuse")
        head = BomVersion.objects.get(bom__owner_product=product.product)
        positions = BomPosition.objects.filter(bom_version=head).order_by("pos_no")
        assert [(p.pos_no, p.part.part_no, p.quantity) for p in positions] == [
            (10, "T-ROHLING-ST", Decimal(1)),
            (20, "T-DECKEL-AL", Decimal(1)),
        ]
        number = SupplierNumber.objects.get(supplier_no="S-STAHL")
        supplier = SupplierVersion.objects.get(supplier_org_id=number.supplier_org_id)
        assert (supplier.name, supplier.country, supplier.version) == ("Stahl S GmbH", "DE", 1)
        assert PartVersion.objects.get(pk=blank.pk).import_log_id == import_id
    org = Organization.objects.get(pk=number.supplier_org_id)
    assert (org.kind, org.status, org.name) == ("supplier", "active", "Stahl S GmbH")
    assert actions(admin) == [
        "erp_import.validated",
        "org.created",
        "org.created",
        "erp.import_parts",
        "erp.import_boms",
    ]
    with acting_as(admin):
        created = AuditEvent.objects.filter(action="org.created").order_by("occurred_at").first()
        assert created is not None
        assert created.new == {
            "kind": "supplier",
            "status": "active",
            "country": "DE",
            "erp_supplier_nos": "S-ALU",
            "way": "import",
        }
        parts_event = AuditEvent.objects.get(action="erp.import_parts")
        assert parts_event.new is not None
        assert (parts_event.new["new"], parts_event.new["suppliers_new"]) == (3, 2)


def test_ak_041_purchase_of_the_year_is_stored(admin: Actor) -> None:
    applied(admin)
    with acting_as(admin):
        purchase = PartPurchase.objects.get(part__part_no="T-ROHLING-ST")
    assert (purchase.year, purchase.quantity, purchase.value_eur) == (
        2025,
        Decimal(2400),
        Decimal(86400),
    )


def test_same_files_twice_give_applied_no_changes(admin: Actor) -> None:
    applied(admin)
    import_id = check(admin)
    assert log(admin, import_id).counts["parts_unchanged"] == 2
    assert apply_erp_import(admin, import_id).state == "applied_no_changes"
    assert actions(admin)[-1] == "erp_import.applied_no_changes"


def test_member_imports_too(member: Actor) -> None:
    assert apply_erp_import(member, check(member)).state == "applied"


def test_supplier_may_not_import(admin: Actor) -> None:
    org = supplier_org()
    user = active_user(org, role="supplier_admin", email="s@example.test")
    supplier = Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.SUPPLIER, role=Role.SUPPLIER_ADMIN
    )
    with pytest.raises(Forbidden):
        check(supplier)


def test_without_a_file_the_form_says_so(admin: Actor) -> None:
    with pytest.raises(ValidationFailed) as caught:
        check(admin, parts=None, bom=None)
    assert caught.value.violations == {
        "parts": "Wählen Sie den Teilestamm, die Stückliste oder beide."
    }


def test_errors_give_invalid_with_file_named_report(admin: Actor) -> None:
    import_id = check(admin, parts=("TX1;purchased;;;H87;;;;;;;;;",), bom=("PG-1;10;BG-1;0;H87;1",))
    found = log(admin, import_id)
    assert found.state == "invalid"
    assert found.staged_upload_id is None
    assert [(line["line"], line["column"], line["code"]) for line in found.report] == [
        (2, "Stückliste, quantity", "VAL_RANGE"),
        (2, "Teilestamm, name", "VAL_REQUIRED"),
    ]
    assert actions(admin) == ["erp_import.invalid"]
    with pytest.raises(Conflict):
        discard_erp_import(admin, import_id)


def test_discontinued_part_is_deleted_and_hinted(admin: Actor) -> None:
    applied(admin)
    import_id = check(admin, parts=AK_020_PARTS[:2], bom=None)
    found = codes(admin, import_id)
    assert "H_ERP_DISCONTINUED_IN_USE" in found
    assert "H_ERP_MANY_DISCONTINUED" in found
    assert log(admin, import_id).counts["parts_deleted"] == 1
    apply_erp_import(admin, import_id)
    with acting_as(admin):
        lid = PartVersion.objects.filter(part__part_no="T-DECKEL-AL").order_by("-version").first()
    assert lid is not None
    assert (lid.version, lid.deleted, lid.material_id) == (2, True, "aluminium_primary")
    reactivated = check(admin, parts=AK_020_PARTS, bom=None)
    assert log(admin, reactivated).counts["parts_reactivated"] == 1


def test_type_change_of_a_product_is_an_error(admin: Actor) -> None:
    applied(admin)
    import_id = check(
        admin, parts=("PG-4711;assembly;Pumpengehäuse;;H87;;;;;;;;;", *AK_020_PARTS[1:]), bom=None
    )
    assert codes(admin, import_id)[0] == "ERP_TYPE_CHANGE_PRODUCT"


def test_new_supplier_without_country_is_an_error(admin: Actor) -> None:
    import_id = check(admin, parts=("TX1;purchased;Teil;;H87;1;Alu;S-NEU;Neu GmbH;;;;;",), bom=None)
    assert log(admin, import_id).state == "invalid"
    assert "ERP_SUPPLIER_NEW_INCOMPLETE" in codes(admin, import_id)


def test_supplier_change_and_supplier_data_change_are_hints(admin: Actor) -> None:
    applied(admin)
    parts = (
        AK_020_PARTS[0],
        "T-ROHLING-ST;purchased;Rohling Stahl;;H87;10;steel_unalloyed;S-STAHL2;Stahl Zwei;DE;;;;",
        "T-DECKEL-AL;purchased;Deckel Alu;;H87;2;aluminium_primary;S-ALU;Alu AG;AT;;;;",
    )
    import_id = check(admin, parts=parts, bom=None)
    texts = [str(line["text"]) for line in log(admin, import_id).report]
    assert "Lieferantenwechsel T-ROHLING-ST: S-STAHL \u2192 S-STAHL2." in texts
    assert "Lieferant S-ALU: Name Alu A GmbH \u2192 Alu AG." in texts
    assert "Lieferant S-ALU: Land DE \u2192 AT." in texts
    apply_erp_import(admin, import_id)
    with acting_as(admin):
        number = SupplierNumber.objects.get(supplier_no="S-ALU")
        latest = SupplierVersion.objects.filter(supplier_org_id=number.supplier_org_id)
        assert list(latest.order_by("version").values_list("version", "country")) == [
            (1, "DE"),
            (2, "AT"),
        ]


def test_material_by_alias_and_unknown_material(admin: Actor) -> None:
    import_id = check(
        admin,
        parts=(
            "TX1;purchased;Teil;;H87;1;Alu;;;;;;;",
            "TX2;purchased;Teil;;H87;1;Sonderlegierung;;;;;;;",
        ),
        bom=None,
    )
    assert codes(admin, import_id) == ["H_ERP_MATERIAL_UNKNOWN"]
    apply_erp_import(admin, import_id)
    with acting_as(admin):
        keys = dict(PartVersion.objects.values_list("part__part_no", "material_id"))
    assert keys == {"TX1": "aluminium_primary", "TX2": None}


def test_absent_optional_columns_keep_the_stored_values(admin: Actor) -> None:
    applied(admin)
    header = "part_no;part_type;name;base_unit"
    lines = (
        "PG-4711;product;Pumpengehäuse;H87",
        "T-ROHLING-ST;purchased;Rohling Stahl;H87",
        "T-DECKEL-AL;purchased;Deckel Alu;H87",
    )
    import_id = check_erp_import(admin, parts=Upload("p.csv", csv_file(header, *lines)), bom=None)
    assert log(admin, import_id).counts["parts_unchanged"] == 2
    assert apply_erp_import(admin, import_id).state == "applied_no_changes"


def test_bom_only_import_replaces_the_positions_of_its_parents(admin: Actor) -> None:
    applied(admin)
    import_id = check(admin, parts=None, bom=("PG-4711;10;T-ROHLING-ST;2;H87;1",))
    counts = log(admin, import_id).counts
    assert (counts["positions_changed"], counts["positions_removed"]) == (1, 1)
    apply_erp_import(admin, import_id)
    with acting_as(admin):
        head = BomVersion.objects.order_by("-version").first()
        assert head is not None
        assert head.version == 2
        assert Bom.objects.count() == 1
        assert list(
            BomPosition.objects.filter(bom_version=head).values_list("quantity", flat=True)
        ) == [Decimal(2)]


def test_bom_against_the_stock_finds_unknown_component(admin: Actor) -> None:
    applied(admin)
    import_id = check(admin, parts=None, bom=("PG-4711;10;TX9;1;H87;1",))
    assert codes(admin, import_id) == ["ERP_UNKNOWN_COMPONENT"]


def test_ak_053_expired_preview_once(admin: Actor) -> None:
    import_id = check(admin)
    with acting_as(admin):
        StagedUpload.objects.update(expires_at=Now() - timedelta(seconds=1))
    assert apply_erp_import(admin, import_id).code == "IMP_STALE"
    with pytest.raises(Conflict) as caught:
        apply_erp_import(admin, import_id)
    assert caught.value.code == "E_STATUS_CHANGED"
    assert actions(admin)[-1] == "erp_import.expired"


def test_another_applied_import_makes_the_preview_stale(admin: Actor) -> None:
    first = check(admin)
    applied(admin, parts=AK_020_PARTS[:1], bom=None)
    assert apply_erp_import(admin, first).code == "IMP_STALE"


def test_ownstg_other_user_sees_no_import(admin: Actor, member: Actor) -> None:
    import_id = check(admin)
    with pytest.raises(NotFound):
        apply_erp_import(member, import_id)


def test_discard_deletes_the_staged_file(admin: Actor) -> None:
    import_id = check(admin)
    discard_erp_import(admin, import_id)
    assert log(admin, import_id).state == "discarded"
    with acting_as(admin):
        assert not StagedUpload.objects.exists()
    assert actions(admin)[-1] == "erp_import.discarded"


def test_ak_700_database_error_changes_nothing(
    admin: Actor, monkeypatch: pytest.MonkeyPatch
) -> None:
    import_id = check(admin)
    written = changes.write_changes

    def broken(plan: Plan, stock: Stock, *, actor: Actor, import_id: uuid.UUID) -> None:
        written(plan, stock, actor=actor, import_id=import_id)
        raise IntegrityError("foreign key violation the check does not see")

    monkeypatch.setattr(imports, "write_changes", broken)
    outcome = apply_erp_import(admin, import_id)
    assert (outcome.state, outcome.code) == ("validated", "IMP_DB_CONSTRAINT")
    with acting_as(admin):
        assert not PartVersion.objects.exists()
        assert not SupplierNumber.objects.exists()
    assert not Organization.objects.filter(kind="supplier").exists()


def test_k80_09_stage_deletes_the_callers_expired_uploads_only(admin: Actor, member: Actor) -> None:
    old = check(member)
    with acting_as(member):
        StagedUpload.objects.update(expires_at=Now() - timedelta(seconds=1))
    check(admin)
    with acting_as(member):
        assert StagedUpload.objects.count() == 1
    check(member)
    with acting_as(member):
        assert StagedUpload.objects.count() == 1
        assert staging.load(log(member, old).staged_upload_id, "erp_master") is None


def test_both_files_share_one_byte_limit(admin: Actor, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "ERP_IMPORT_MAX_BYTES", 400)
    import_id = check(admin)
    assert codes(admin, import_id) == ["CSV_TOO_LARGE"]


def test_k81_01_a_bom_over_the_quantity_limit_is_refused_at_the_check(admin: Actor) -> None:
    """Every quantity is at most 10^6, the product needs 10^15 of the part: the run would give
    RUN_INVALID_INPUT, so the import must not take the BOM."""
    parts = (
        "PG-1;product;Produkt;;H87;;;;;;;;;",
        "BG-A;assembly;Baugruppe A;;H87;;;;;;;;;",
        "BG-B;assembly;Baugruppe B;;H87;;;;;;;;;",
        "T-K;purchased;Kaufteil;;H87;1;steel_unalloyed;S-K;K GmbH;DE;;;;",
    )
    bom = ("PG-1;10;BG-A;1000000;H87;1", "BG-A;10;BG-B;1000000;H87;1", "BG-B;10;T-K;1000;H87;1")
    import_id = check(admin, parts, bom)
    assert log(admin, import_id).state == "invalid"
    assert [(r["column"], r["code"]) for r in log(admin, import_id).report] == [
        ("Stückliste", "ERP_BOM_QUANTITY_TOO_LARGE")
    ]
    with acting_as(admin):
        assert not BomVersion.objects.exists()


def test_k81_02_a_purchase_on_a_product_is_refused_at_the_check(admin: Actor) -> None:
    import_id = check(admin, ("PG-1;product;Pumpe;;H87;;;;;;;2025;100;5000",), None)
    assert log(admin, import_id).state == "invalid"
    assert [(r["column"], r["code"]) for r in log(admin, import_id).report] == [
        ("Teilestamm, purchase_year", "ERP_PURCHASE_ON_NON_PURCHASED")
    ]
    with pytest.raises(Conflict) as caught:
        apply_erp_import(admin, import_id)
    assert caught.value.code == "E_STATUS_CHANGED"
    with acting_as(admin):
        assert not PartPurchase.objects.exists()
        assert not ProductVersion.objects.exists()


def test_k81_02_the_apply_checks_again_and_refuses_such_a_row_in_the_staged_file(
    admin: Actor,
) -> None:
    import_id = check(admin, AK_020_PARTS[:1], None)
    bad = csv_file(ERP_PARTS_HEADER, "PG-4711;product;Pumpengehäuse;;H87;;;;;;;2025;100;5000")
    with acting_as(admin):
        staged = imports._pack(bad, b"")
        StagedUpload.objects.update(content=staged, size=len(staged))
    outcome = apply_erp_import(admin, import_id)
    assert (outcome.state, outcome.code) == ("validated", "E_INVALID")
    assert [f.code for f in outcome.findings] == ["ERP_PURCHASE_ON_NON_PURCHASED"]
    assert log(admin, import_id).state == "validated"
    with acting_as(admin):
        assert not ProductVersion.objects.exists()
        assert not PartPurchase.objects.exists()


def test_r6b_02_a_bom_without_base_quantity_column_gets_its_own_hint(admin: Actor) -> None:
    applied(admin)
    bom = csv_file("parent_no;pos_no;component_no;quantity;unit", "PG-4711;10;T-ROHLING-ST;2;H87")
    import_id = check_erp_import(admin, parts=None, bom=Upload("bom.csv", bom))
    assert codes(admin, import_id) == ["H_ERP_BOM_BASE_QUANTITY_ABSENT"]
    (entry,) = log(admin, import_id).report
    assert "Basismenge 1" in str(entry["text"])
    assert "gespeicherte Werte" not in str(entry["text"])


@pytest.mark.parametrize("empty", ["parts", "bom"])
def test_r6b_04_an_empty_file_is_csv_empty_not_no_file(admin: Actor, empty: str) -> None:
    good_parts = Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *AK_020_PARTS))
    good_bom = Upload("bom.csv", csv_file(ERP_BOM_HEADER, *AK_020_BOM))
    parts = Upload("parts.csv", b"") if empty == "parts" else good_parts
    bom = Upload("bom.csv", b"") if empty == "bom" else good_bom
    import_id = check_erp_import(admin, parts=parts, bom=bom)
    assert log(admin, import_id).state == "invalid"
    assert codes(admin, import_id) == ["CSV_EMPTY"]
    with acting_as(admin):
        assert not StagedUpload.objects.exists()


def test_r6b_04_the_apply_counts_a_file_that_was_checked_as_present(admin: Actor) -> None:
    import_id = check(admin)
    good = csv_file(ERP_PARTS_HEADER, *AK_020_PARTS)
    with acting_as(admin):
        staged = imports._pack(good, b"")
        StagedUpload.objects.update(content=staged, size=len(staged))
    outcome = apply_erp_import(admin, import_id)
    assert (outcome.state, outcome.code) == ("validated", "E_INVALID")
    assert [f.code for f in outcome.findings] == ["CSV_EMPTY"]
    with acting_as(admin):
        assert not ProductVersion.objects.exists()
