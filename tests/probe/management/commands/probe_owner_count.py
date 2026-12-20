"""ML-30: command of the owner role; role check first (06 11.10)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from co2platform.platform.db_guard import require_owner_role
from tests.probe.models import ProbeRecord


class Command(BaseCommand):
    help = "ML-30: count probe records as co2p_migrator."

    def handle(self, *args: Any, **options: Any) -> None:
        require_owner_role()
        self.stdout.write(f"probe_records={ProbeRecord.objects.count()}")
