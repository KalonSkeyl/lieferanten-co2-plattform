"""ML-30 (06 13.7, 11.10): app command in process; owner command in a subprocess as migrator,
refused in process; app command refused in the owner subprocess."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connections

from co2platform.platform.db_guard import DatabaseRoleViolation
from co2platform.platform.db_roles import APP_ALIAS
from tests.probe.helpers import Tenants, add_record

pytestmark = pytest.mark.django_db(transaction=True)
REPO_ROOT = Path(__file__).resolve().parents[2]


def as_migrator(command: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "DATABASE_ROLE": "migrator",
        "DATABASE_NAME": str(connections[APP_ALIAS].settings_dict["NAME"]),
    }
    return subprocess.run(  # noqa: S603
        [sys.executable, "manage.py", command],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_app_command_runs_in_the_test_process(tenants: Tenants) -> None:
    out = io.StringIO()
    call_command("probe_app_count", stdout=out)
    assert out.getvalue().strip() == "organizations=2"


def test_owner_command_runs_in_a_subprocess_and_sees_committed_rows(tenants: Tenants) -> None:
    add_record(tenants.actor_a, tenants.org_a, "committed")
    result = as_migrator("probe_owner_count")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "probe_records=1"


def test_owner_command_in_the_test_process_is_refused() -> None:
    with pytest.raises(DatabaseRoleViolation):
        call_command("probe_owner_count")


def test_app_command_in_the_owner_subprocess_is_refused() -> None:
    result = as_migrator("probe_app_count")
    assert result.returncode != 0
    assert "DatabaseRoleViolation" in result.stderr
