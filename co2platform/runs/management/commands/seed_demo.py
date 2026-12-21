"""seed_demo (02 F02-01 (8), 06 11.10, 11 2.2 Nr. 11): the demo data on an empty platform as
co2p_app; prints no password and no link (Plan P11 D2)."""

from __future__ import annotations

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from co2platform.platform.db_guard import require_app_role
from co2platform.platform.errors import DomainError
from co2platform.runs.demo import seed_demo
from co2platform.suppliers.demo import DEMO_PRODUCT


class Command(BaseCommand):
    help = "Demodaten auf einer leeren Plattform anlegen (nicht mit APP_ENV=production)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--supplier-email", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        require_app_role()
        try:
            seeded = seed_demo(email=options["email"], supplier_email=options["supplier_email"])
        except DomainError as error:
            raise CommandError(error.text) from error
        self.stdout.write(
            f"Demo angelegt: Produkt {DEMO_PRODUCT}, Bezugsjahr {seeded.data_year},"
            f" Produktlauf {seeded.product_run_id}, Scope-3-Lauf {seeded.scope3_run_id}."
        )
        self.stdout.write(
            f"Einladungen an {seeded.email} (operator_admin) und {seeded.supplier_email}"
            f" (supplier_admin von {seeded.supplier_name}) sind unterwegs; den Link enthält nur"
            " die E-Mail."
        )
