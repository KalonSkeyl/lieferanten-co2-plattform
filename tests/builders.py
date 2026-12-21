"""Test data (06 13.6 Nr. 4): only example.test addresses and invented names; factor rows are
the shipped seed row F-STEEL-DE with changed cells."""

from __future__ import annotations

import re
import time
import uuid
from typing import Final

from django.contrib.auth.hashers import make_password
from django.core.mail import EmailMessage
from django.db.models.functions import Now
from django.test import Client

from co2platform.accounts.middleware import LOGIN_AT_KEY
from co2platform.accounts.models import Organization, User
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.erp.models import Product
from co2platform.factors.services import load_seed
from co2platform.platform.access import Actor, OrgKind, Role, acting_as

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
