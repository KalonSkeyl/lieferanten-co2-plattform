"""Vendored browser files of 06 4.6: make check compares each file with its SHA-256 in SHA256SUMS.

The files were fetched once (Plan P03 T2 step 5); this tool never touches the network.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
SUMS_NAME: Final = "SHA256SUMS"
FILES: Final = ("co2platform/platform/static/vendor/htmx-2.0.11.min.js",)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_sums(directory: Path) -> dict[str, str]:
    path = directory / SUMS_NAME
    if not path.exists():
        return {}
    sums: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        value, _, name = line.partition("  ")
        if name:
            sums[name] = value
    return sums


def check(root: Path, files: Sequence[str]) -> list[str]:
    problems: list[str] = []
    for name in files:
        target = root / name
        expected = read_sums(target.parent).get(target.name)
        if expected is None:
            problems.append(f"no checksum: {name}")
        elif not target.exists():
            problems.append(f"missing: {name}")
        elif digest(target.read_bytes()) != expected:
            problems.append(f"checksum mismatch: {name}")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check vendored browser files.")
    parser.add_argument("command", choices=["check"])
    parser.parse_args(argv)
    problems = check(REPO_ROOT, FILES)
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    if problems:
        return 1
    sys.stdout.write(f"vendor-check: {len(FILES)} files OK\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
