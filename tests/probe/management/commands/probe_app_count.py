"""ML-30: command of the application role; role check first (06 11.10)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from co2platform.accounts.models import Organization
from co2platform.platform.db_guard import require_app_role


class Command(BaseCommand):
    help = "ML-30: count organizations as co2p_app."

    def handle(self, *args: Any, **options: Any) -> None:
        require_app_role()
        self.stdout.write(f"organizations={Organization.objects.count()}")
