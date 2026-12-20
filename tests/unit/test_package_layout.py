"""Package layout guards (P01 D1): `co2platform.platform` never shadows the stdlib `platform`."""

from __future__ import annotations

import importlib
import platform as stdlib_platform
import sys
import sysconfig
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def ignore_lines(name: str) -> set[str]:
    return {line.strip() for line in (REPO_ROOT / name).read_text(encoding="utf-8").splitlines()}


def test_stdlib_platform_comes_from_the_standard_library() -> None:
    stdlib_dir = Path(sysconfig.get_paths()["stdlib"]).resolve()
    assert Path(stdlib_platform.__file__).resolve().parent == stdlib_dir
    assert callable(stdlib_platform.python_version)


def test_project_platform_resolves_inside_the_repository() -> None:
    module = importlib.import_module("co2platform.platform")
    assert module.__file__ is not None
    expected = REPO_ROOT / "co2platform" / "platform" / "__init__.py"
    assert Path(module.__file__).resolve() == expected


def test_no_package_directory_is_on_sys_path() -> None:
    shadowing = {REPO_ROOT / "co2platform", REPO_ROOT / "tests" / "unit"}
    on_path = {Path(entry).resolve() for entry in sys.path if entry}
    assert on_path.isdisjoint(shadowing)


def test_every_test_directory_is_a_package() -> None:
    tests_dir = REPO_ROOT / "tests"
    directories = [tests_dir, *(p for p in tests_dir.rglob("*") if p.is_dir())]
    missing = [
        str(directory.relative_to(REPO_ROOT))
        for directory in directories
        if directory.name != "__pycache__" and not (directory / "__init__.py").exists()
    ]
    assert missing == []


def test_secrets_build_and_runtime_data_are_ignored() -> None:
    assert {"secrets/", "build/", "var/", "backup/", "!.env.test", "!.env.migrate"} <= ignore_lines(
        ".gitignore"
    )
    assert {".env*", "secrets/", "build/", "var/", "backup/"} <= ignore_lines(".dockerignore")
