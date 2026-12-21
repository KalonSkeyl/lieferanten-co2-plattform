"""seed_demo (02 F02-01 (8), 11 2.2 Nr. 11; Plan P11 D1 to D3): the demo of suppliers.demo on an
empty platform, ready for dashboard, report and PACT export.

It lives in runs, the highest module it calls (06 11.10), and goes only through services:
bootstrap_operator creates the operator and invites its first operator_admin; the company data
complete task E1 and build_demo activates the seed factor set (E2), so the setup is complete
before the first request; S-STAHL gets an invited supplier_admin whose context writes its data
(02 F02-01 (8)); own manufacturing of B comes before the product run (review P10b rule 1). No
password exists and no link is printed: both people set their password through the invitation
mail, as after bootstrap_operator. Mail delivery only logs a failure (platform.mail), so the
mail server is opened before the first write (K89-01). The steps are not one transaction (the
runs open their own, 06 6.5); a stop after the operator leaves a half demo and ends with the
way back (K89-02).
"""

from __future__ import annotations

import datetime as dt
import smtplib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from django.conf import settings
from django.core.mail import mailers

from co2platform.accounts.selectors import known_supplier_admins, system_operator_actor
from co2platform.accounts.services import bootstrap_operator, clean_email, invite_supplier_user
from co2platform.accounts.setup import COMMITMENTS_TEMPLATE, save_operator_config
from co2platform.calc.types import GwpBasis
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.env import AppEnv
from co2platform.platform.errors import Conflict
from co2platform.runs.selectors import product_result
from co2platform.runs.services import latest_completed, start_run, start_scope3_run
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.demo import SUPPLIERS, build_demo

COMPANY_NAME: Final = "Beispiel Maschinenbau GmbH"
# The fields of 03 PR-A E1 with confirmed commitments, so E1 is done (02 SETUP).
COMPANY: Final = {
    "company_name": COMPANY_NAME,
    "company_ids": "urn:pact:example.test:company:1",
    "company_domain": "example.test",
    "default_country": "DE",
    "contact_email": "co2@example.test",
    "contact_label": "CO2-Team",
    "privacy_url": "https://example.test/datenschutz",
    "commitments": COMMITMENTS_TEMPLATE,
    "confirm_commitments": "on",
    "top_supplier_n": "20",
    "deviation_threshold_percent": "30",
    "request_due_days_default": "42",
    "hotspot_n": "5",
}
OWN_VALUE: Final = Decimal("4.5")
OWN_SOURCE: Final = "Energieabrechnung des Werks (Demo)"
NOT_EMPTY: Final = (
    "Die Plattform ist nicht leer: es gibt schon einen Betreiber. seed_demo hat nichts geändert."
    " Für die Demo zurücksetzen mit make db-reset, make setup, make mail-up und make seed-demo."
)
SAME_ADDRESS: Final = "Die Adressen von Betreiber und Lieferant müssen verschieden sein."
PRODUCTION: Final = "seed_demo läuft nicht mit APP_ENV=production; nichts geändert."
MAIL_DOWN: Final = (
    "Mailserver nicht erreichbar; seed_demo hat nichts geändert. Zuerst den Mail-Container"
    " starten (make mail-up), die Einladungen sind der einzige Zugang."
)
HALF: Final = (
    "Die Demo ist unvollständig angelegt (Betreiber und Einladungen bestehen). Zurücksetzen mit"
    " make db-reset, make setup, make mail-up und make seed-demo."
)


RUN_MISSING: Final = (
    "Der gestartete Lauf ist nicht der letzte abgeschlossene Lauf oder das Jahr des Ergebnisses"
    " weicht vom Datenjahr ab."
)


@dataclass(frozen=True, slots=True)
class Seeded:
    """What seed_demo created: reference year B, the two runs, the invited addresses and the
    supplier whose administrator is invited."""

    data_year: int
    product_run_id: uuid.UUID
    scope3_run_id: uuid.UUID
    email: str
    supplier_email: str
    supplier_name: str


def _supplier_admin(admin: Actor, email: str) -> Callable[[uuid.UUID], Actor]:
    """The supplier actor of build_demo: an invited supplier_admin of the organization (RZ-16,
    first person, so administrator); his invitation mail is the only way in."""

    def invite(org_id: uuid.UUID) -> Actor:
        invite_supplier_user(admin, org_id=org_id, email=email, role=Role.SUPPLIER_ADMIN.value)
        with acting_as(admin):
            user_id: uuid.UUID = known_supplier_admins(org_id).values_list("pk", flat=True).get()
        return Actor(
            user_id=user_id, org_id=org_id, org_kind=OrgKind.SUPPLIER, role=Role.SUPPLIER_ADMIN
        )

    return invite


def _require_mail_server() -> None:
    """Open and close the default mailer: the invitations are the only way into the demo, and
    the delivery path swallows a failed send."""
    try:
        with mailers.default:
            pass
    except (OSError, smtplib.SMTPException) as error:
        raise Conflict("SEED_MAIL_DOWN", text=MAIL_DOWN) from error


def _verify_runs(
    admin: Actor, product_id: uuid.UUID, product_run: uuid.UUID, scope3_run: uuid.UUID, year: int
) -> None:
    """Both started runs are the last completed ones and the product result is of the data year
    of the own manufacturing (R11-04); otherwise the demo is not whole."""
    with acting_as(admin):
        result = product_result(product_run)
        if (
            latest_completed("product", product_id) != product_run
            or latest_completed("scope3") != scope3_run
            or result is None
            or result.run_year != year
        ):
            raise Conflict("SEED_RUN_MISSING", text=RUN_MISSING)


def seed_demo(*, email: str, supplier_email: str) -> Seeded:
    """The demo on an empty platform. Before the first write: production, the addresses, the mail
    server and an existing operator (bootstrap_operator with skip_existing writes nothing then)
    end it with a Conflict. Whatever stops it after the operator becomes SEED_HALF."""
    if settings.APP_ENV == AppEnv.PRODUCTION:
        raise Conflict("SEED_PRODUCTION", text=PRODUCTION)
    address, supplier_address = clean_email(email), clean_email(supplier_email)
    if address == supplier_address:
        raise Conflict("SEED_SAME_ADDRESS", text=SAME_ADDRESS)
    _require_mail_server()
    if not bootstrap_operator(company_name=COMPANY_NAME, email=address, skip_existing=True):
        raise Conflict("SEED_NOT_EMPTY", text=NOT_EMPTY)
    try:
        admin = system_operator_actor()
        if admin is None:  # for the type checker: bootstrap_operator has just created him
            raise RuntimeError("bootstrap_operator left no operator_admin")
        save_operator_config(admin, COMPANY, seen_version=0)
        built = build_demo(admin, _supplier_admin(admin, supplier_address))
        year = built.data_year
        own = OwnManufacturing(
            value=OWN_VALUE,
            gwp=GwpBasis.AR6,
            data_year=year,
            period_start=dt.date(year, 1, 1),
            period_end=dt.date(year, 12, 31),
            source_name=OWN_SOURCE,
            source_version=str(year),
        )
        set_own_manufacturing(admin, built.product_id, own)
        product_run = start_run(admin, built.product_id)
        scope3_run = start_scope3_run(admin)
        _verify_runs(admin, built.product_id, product_run, scope3_run, year)
        return Seeded(
            year, product_run, scope3_run, address, supplier_address, SUPPLIERS["S-STAHL"]
        )
    except Exception as error:
        cause = getattr(error, "code", type(error).__name__)
        raise Conflict("SEED_HALF", text=f"{HALF} Ursache: {cause}.") from error
