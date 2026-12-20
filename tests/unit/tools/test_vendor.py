"""tools/vendor.py check (06 4.6); no network."""

from __future__ import annotations

import hashlib
from pathlib import Path

from tools import vendor

TARGET = "static/vendor/htmx.min.js"


def write(root: Path, data: bytes, checksum: str) -> None:
    target = root / TARGET
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    (target.parent / vendor.SUMS_NAME).write_text(f"{checksum}  {target.name}\n", encoding="utf-8")


def test_check_accepts_a_file_with_its_checksum(tmp_path: Path) -> None:
    write(tmp_path, b"x", hashlib.sha256(b"x").hexdigest())
    assert vendor.check(tmp_path, (TARGET,)) == []


def test_check_reports_a_changed_file(tmp_path: Path) -> None:
    write(tmp_path, b"changed", hashlib.sha256(b"x").hexdigest())
    assert vendor.check(tmp_path, (TARGET,)) == [f"checksum mismatch: {TARGET}"]


def test_check_reports_a_missing_checksum(tmp_path: Path) -> None:
    assert vendor.check(tmp_path, (TARGET,)) == [f"no checksum: {TARGET}"]
