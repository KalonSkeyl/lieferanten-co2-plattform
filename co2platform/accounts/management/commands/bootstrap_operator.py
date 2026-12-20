"""bootstrap_operator (06 11.10): first operator_admin as co2p_app; prints no link, no token."""

from __future__ import annotations

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from co2platform.accounts.services import bootstrap_operator
from co2platform.platform.db_guard import require_app_role
from co2platform.platform.errors import DomainError


class Command(BaseCommand):
    help = "Betreiber-Organisation und ersten operator_admin anlegen und einladen."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--company-name", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument("--skip-existing", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        require_app_role()
        try:
            created = bootstrap_operator(
                company_name=options["company_name"],
                email=options["email"],
                skip_existing=options["skip_existing"],
            )
        except DomainError as error:
            raise CommandError(error.text) from error
        if created:
            self.stdout.write(
                "Betreiber angelegt; die Einladung ist an die angegebene Adresse unterwegs."
            )
        else:
            self.stdout.write("Betreiber besteht bereits; nichts geändert.")
