"""Test data (06 13.6 Nr. 4): only example.test addresses and invented names; factor rows are
the shipped seed row F-STEEL-DE with changed cells."""

from __future__ import annotations

import datetime as dt
import re
import time
import uuid
from dataclasses import dataclass
from typing import Final

from django.contrib.auth.hashers import make_password
from django.core.mail import EmailMessage
from django.db.models.functions import Now
from django.test import Client
from django.utils import timezone

from co2platform.accounts.middleware import LOGIN_AT_KEY
from co2platform.accounts.models import Organization, User
from co2platform.accounts.setup import save_operator_config
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.erp.models import Product
from co2platform.factors.models import FactorSetVersion
from co2platform.factors.services import load_seed
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.runs.models import Run, RunEvent
from co2platform.suppliers.models import DataRequestItem, Dataset, DatasetVersion
from co2platform.suppliers.requests import create_product_requests

PASSWORD: Final = "pferd-batterie-heftklammer-korrekt"
NEW_PASSWORD: Final = "lange-saetze-sind-gute-passwoerter"
WRONG_PASSWORD: Final = "falsch-aber-lang-genug"
INVITATION_LINK: Final = re.compile(r"/account/invitations/([A-Za-z0-9_-]{43})/")
FACTOR_HEADER: Final = (
    "factor_id;activity_key;value;unit_denominator;original_value;original_unit;region;"
    "factor_year;valid_from;valid_to;source_name;source_version;source_dataset_id;source_url;"
    "licence;technology_representativeness;gwp_basis;includes_processing;includes_upstream;"
    "includes_grid_losses"
)
STEEL_ROW: Final = {
    "factor_id": "F-STEEL-DE",
    "activity_key": "steel_unalloyed",
    "value": "1,65",
    "unit_denominator": "KGM",
    "original_value": "1,65",
    "original_unit": "kg CO2e/kg",
    "region": "DE",
    "factor_year": "2020",
    "valid_from": "01.01.2020",
    "valid_to": "",
    "source_name": "ProBas, Umweltbundesamt",
    "source_version": "Metall\\Stahl-Blech-DE-2020, Revision 2020-09-15",
    "source_dataset_id": "80a183e1-c97d-4aac-b56a-3467e4ddd3ea",
    "source_url": "https://probas.example.test/80a183e1",
    "licence": "Nutzung gemäß ProBas-Nutzungsbedingungen",
    "technology_representativeness": "3",
    "gwp_basis": "unknown",
    "includes_processing": "false",
    "includes_upstream": "true",
    "includes_grid_losses": "",
}


ERP_PARTS_HEADER: Final = (
    "part_no;part_type;name;description;base_unit;kg_per_base_unit;material;supplier_no;"
    "supplier_name;supplier_country;supplier_part_no;purchase_year;annual_quantity;"
    "annual_value_eur"
)
ERP_BOM_HEADER: Final = "parent_no;pos_no;component_no;quantity;unit;base_quantity"
# AK-020 and AK-041 of 03 B.6: one product with two purchased parts, one purchase in 2025.
AK_020_PARTS: Final = (
    "PG-4711;product;Pumpengehäuse;;H87;;;;;;;;;",
    "T-ROHLING-ST;purchased;Rohling Stahl;;H87;10;steel_unalloyed;S-STAHL;Stahl S GmbH;DE;;"
    "2025;2400;86400",
    "T-DECKEL-AL;purchased;Deckel Alu;;H87;2;aluminium_primary;S-ALU;Alu A GmbH;DE;;;;",
)
AK_020_BOM: Final = ("PG-4711;10;T-ROHLING-ST;1;H87;1", "PG-4711;20;T-DECKEL-AL;1;H87;1")
# AK-020 plus a second part of S-STAHL (4 kg, its part number W-77) for the CSV of P07b.
STAHL_PARTS: Final = (
    *AK_020_PARTS,
    "T-WELLE-ST;purchased;Welle Stahl;;H87;4;steel_unalloyed;S-STAHL;Stahl S GmbH;DE;W-77;;;",
)
STAHL_BOM: Final = (*AK_020_BOM, "PG-4711;30;T-WELLE-ST;1;H87;1")
# A site year 2025 with finished values (03 E.2), key mass, total output 1 000 000 kg.
SITE_2025: Final = {
    "site_ref": "Hauptstandort",
    "country": "DE",
    "site_scope1": "500000",
    "site_scope2_location": "300000",
    "allocation_key": "mass",
    "total_output": "1000000",
    "scrap_allowance_percent": "2,5",
}


def csv_file(header: str, *lines: str) -> bytes:
    return "\r\n".join([header, *lines, ""]).encode()


def factor_line(**cells: str) -> str:
    """One data line of the factor CSV: F-STEEL-DE with the given cells replaced."""
    row = {**STEEL_ROW, **cells}
    return ";".join(row[name] for name in FACTOR_HEADER.split(";"))


def factor_file(*lines: str) -> bytes:
    return "\r\n".join([FACTOR_HEADER, *lines, ""]).encode()


def invitation_token(mail: EmailMessage) -> str:
    """The token of the link in an invitation mail; the mail is the only place that has it."""
    found = INVITATION_LINK.search(str(mail.body))
    assert found is not None, "no invitation link in the mail"
    return found.group(1)


def operator_org(*, set_up: bool = True) -> Organization:
    """The operator organization; set_up=False leaves the setup time of 03 PR-A.7 open."""
    org = Organization.objects.create(kind="operator", name="Betreiber Test")
    if set_up:  # the stamp trigger sets the time on update only
        Organization.objects.filter(pk=org.pk).update(setup_completed_at=Now())
    return org


def supplier_org(name: str = "Lieferant Test") -> Organization:
    return Organization.objects.create(kind="supplier", name=name)


def active_user(org: Organization, *, role: str, email: str) -> User:
    user = User.objects.create(
        org=org, email=email, role=role, status="active", password=make_password(PASSWORD)
    )
    User.objects.filter(pk=user.pk).update(activated_at=Now())
    return user


def log_in(client: Client, user: User) -> None:
    """force_login plus the login time that the session maximum reads (accounts.middleware)."""
    client.force_login(user)
    session = client.session
    session[LOGIN_AT_KEY] = int(time.time())
    session.save()


def actor_of(user: User) -> Actor:
    """The actor of an active user, as the middleware builds it."""
    kind = OrgKind(user.org.kind)
    return Actor(user_id=user.pk, org_id=user.org_id, org_kind=kind, role=Role(user.role))


def ak_020_product(admin: Actor) -> uuid.UUID:
    """Seed catalog plus the AK-020 files: product PG-4711 with T-ROHLING-ST of S-STAHL
    (purchase 2025: 2400) and T-DECKEL-AL of S-ALU; the import creates both suppliers."""
    load_seed(admin)
    import_id = check_erp_import(
        admin,
        parts=Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *AK_020_PARTS)),
        bom=Upload("bom.csv", csv_file(ERP_BOM_HEADER, *AK_020_BOM)),
    )
    assert apply_erp_import(admin, import_id).code is None
    with acting_as(admin):
        return Product.objects.get(product_no="PG-4711").pk


def interrupted_run(admin: Actor, product_id: uuid.UUID | None = None) -> uuid.UUID:
    """A run head with the event `started` and no end event, as a crashed run leaves it (05 10.4):
    of the product, or the Scope 3 run without one; newer than every run before it."""
    with acting_as(admin):
        head = Run.objects.create(
            run_type="scope3" if product_id is None else "product",
            product_id=product_id,
            run_year=2025,
            factor_set_version=FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED"),
            hotspot_n=5,
            top_supplier_n=20,
            time_budget_s=40,
            engine_spec_version="calc-spec-2.7",
            created_by_id=admin.user_id,
        )
        RunEvent.objects.create(run=head, kind="started")
    return head.pk


def run_event_kinds(admin: Actor) -> list[str]:
    """The kinds of all run events, sorted: what the runs of a test left behind."""
    with acting_as(admin):
        return sorted(RunEvent.objects.values_list("kind", flat=True))


@dataclass(frozen=True)
class StahlRequest:
    """The open request 2025 of S-STAHL with the items T-ROHLING-ST (10 kg) and T-WELLE-ST
    (4 kg), the operator admin who made it and an active supplier_member of S-STAHL."""

    admin: Actor
    supplier: Actor
    request_id: uuid.UUID
    items: dict[str, DataRequestItem]


def stahl_request() -> StahlRequest:
    org = operator_org()
    admin = actor_of(active_user(org, role="operator_admin", email="admin@example.test"))
    load_seed(admin)
    import_id = check_erp_import(
        admin,
        parts=Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *STAHL_PARTS)),
        bom=Upload("bom.csv", csv_file(ERP_BOM_HEADER, *STAHL_BOM)),
    )
    assert apply_erp_import(admin, import_id).code is None
    with acting_as(admin):
        product_id = Product.objects.get(product_no="PG-4711").pk
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    values = {"data_year": "2025", "due_date": due, "message": ""}
    created = create_product_requests(admin, product_id, values)
    request_id = next(c.request_id for c in created if c.supplier_name == "Stahl S GmbH")
    stahl = Organization.objects.get(name="Stahl S GmbH")
    supplier = actor_of(active_user(stahl, role="supplier_member", email="s@example.test"))
    with acting_as(supplier):
        items = {i.part_no: i for i in DataRequestItem.objects.filter(data_request_id=request_id)}
    return StahlRequest(admin, supplier, request_id, items)


def stored_version(world: StahlRequest, part_no: str, *, stamp: str = "") -> DatasetVersion:
    """A trade goods version of the part written straight into the table as the supplier would
    submit it, with the first submission of its dataset; `stamp` then sets one review stamp (retracted_at as the supplier, approved_at or
    changes_requested_at as the operator) the way the database stamps it."""
    item = world.items[part_no]
    with acting_as(world.supplier):
        dataset, _ = Dataset.objects.get_or_create(
            supplier_org_id=item.supplier_org_id,
            part_id=item.part_id,
            data_year=item.data_year,
            variant="hybrid",
        )
        version = DatasetVersion.objects.create(
            supplier_org_id=item.supplier_org_id,
            dataset=dataset,
            version=DatasetVersion.objects.filter(dataset=dataset).count() + 1,
            data_request_item=item,
            submitted_by_id=world.supplier.user_id,
            line_count=0,
            evidence_count=0,
            derivation_count=0,
            unit=item.base_unit,
            reference_period_end=dt.date(item.data_year, 12, 31),
            entry_path="trade_goods",
            trading_goods_confirmed=True,
        )
        Dataset.objects.filter(pk=dataset.pk, first_submitted_at=None).update(
            first_submitted_at=Now()
        )
    if stamp:
        with acting_as(world.supplier if stamp == "retracted_at" else world.admin):
            DatasetVersion.objects.filter(pk=version.pk).update(**{stamp: Now()})
    return version


COMPANY_VALUES: Final = {
    "company_name": "Maschinenbau Test GmbH",
    "company_ids": "urn:pact:example.test:company:1",
    "company_domain": "example.test",
    "default_country": "DE",
    "contact_email": "co2@example.test",
    "contact_label": "CO2-Team",
    "top_supplier_n": "20",
    "deviation_threshold_percent": "30",
    "request_due_days_default": "42",
    "hotspot_n": "5",
}


def company_config(admin: Actor) -> int:
    """The company data of 03 PR-A E1 through RZ-93 (Plan P10b): the fields a PACT file needs."""
    return save_operator_config(admin, COMPANY_VALUES, seen_version=0)
