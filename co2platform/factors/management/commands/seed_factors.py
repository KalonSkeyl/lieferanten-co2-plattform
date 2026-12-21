"""seed_factors (06 11.10): the shipped factors, catalog and draft SEED v1 as co2p_app."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from co2platform.accounts.selectors import system_operator_actor
from co2platform.factors.services import load_seed
from co2platform.platform.db_guard import require_app_role
from co2platform.platform.errors import DomainError


class Command(BaseCommand):
    help = "Mitgelieferte Faktoren, Materialkatalog und Faktorsatz-Entwurf SEED laden."

    def handle(self, *args: Any, **options: Any) -> None:
        require_app_role()
        actor = system_operator_actor()
        if actor is None:
            raise CommandError(
                "Es gibt noch keinen Betreiber. Führen Sie zuerst bootstrap_operator aus."
            )
        try:
            loaded = load_seed(actor, system=True)
        except DomainError as error:
            raise CommandError(error.text) from error
        draft = " und den Faktorsatz-Entwurf SEED" if loaded.draft_created else ""
        self.stdout.write(
            f"Seed geladen: {loaded.factors} Faktoren, {loaded.materials} Materialien{draft}."
        )
