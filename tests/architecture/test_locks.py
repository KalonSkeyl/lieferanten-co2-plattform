"""Row locks only through platform.locks.lock_rows (06 7.3); scanned: co2platform/."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ALLOWED = {"co2platform/platform/locks.py"}


def test_select_for_update_only_in_locks() -> None:
    users = {
        str(path.relative_to(REPO_ROOT))
        for path in (REPO_ROOT / "co2platform").rglob("*.py")
        if "select_for_update" in path.read_text(encoding="utf-8")
    }
    assert users == ALLOWED
