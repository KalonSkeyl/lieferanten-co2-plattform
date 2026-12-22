"""Make targets (06 13.4), CI workflow (06 13.5) and the build env file (06 11.2)."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TARGETS = {
    "setup",
    "env",
    "up",
    "down",
    "migrate",
    "migrations",
    "migrations-check",
    "fmt",
    "fmt-check",
    "lint",
    "typecheck",
    "lint-imports",
    "vendor-check",
    "test",
    "check",
    "check-all",
    "audit",
    "secrets",
    "deploy-check",
    "db-reset",
    "run",
    "e2e",
    "e2e-setup",
    "bootstrap",
    "mail-up",
    "seed-demo",
}
TARGET = re.compile(r"^([a-z][a-z0-9-]*):", re.MULTILINE)
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.MULTILINE)
PINNED = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}")
DB_UP = "docker compose up -d --wait db"
README_TARGET = re.compile(r"`make ([a-z][a-z0-9-]*)`|^    make ([a-z][a-z0-9-]*)$", re.MULTILINE)
README_HEADINGS = [
    "Prerequisites",
    "Setup",
    "Quick start",
    "Checks",
    "Everyday commands",
    "Structure",
    "Database roles",
    "Known limitations",
]


def dry_run(target: str, *, ci: bool, variables: Sequence[str] = ()) -> str:
    # Detach from an enclosing make (GNU Make 4.x prints "Entering directory" lines otherwise).
    detached = {"CI", "MAKEFLAGS", "MFLAGS", "MAKELEVEL"}
    env = {key: value for key, value in os.environ.items() if key not in detached}
    if ci:
        env["CI"] = "true"
    result = subprocess.run(  # noqa: S603
        ["make", "--no-print-directory", "-n", target, *variables],  # noqa: S607
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def read(name: str) -> str:
    return (REPO_ROOT / name).read_text(encoding="utf-8")


def env_entries(name: str) -> dict[str, str]:
    pairs = (line.partition("=") for line in read(name).splitlines())
    return {key: value for key, _, value in pairs if key and not key.startswith("#")}


def test_makefile_declares_the_p01_targets() -> None:
    assert set(TARGET.findall(read("Makefile"))) == TARGETS


def test_local_test_target_starts_the_database() -> None:
    lines = dry_run("test", ci=False).splitlines()
    assert lines[0] == DB_UP
    assert any("coverage run -m pytest" in line for line in lines)


def test_ci_test_target_uses_the_service_container() -> None:
    output = dry_run("test", ci=True)
    assert "docker compose" not in output
    assert "uv run --env-file .env --env-file .env.test coverage run -m pytest" in output


def test_check_all_runs_audit_secrets_migrations_and_deploy_check() -> None:
    output = dry_run("check-all", ci=True)
    assert "check --deploy --fail-level WARNING" in output
    assert "pip-audit@2.10.1" in output
    assert "--require-hashes" in output
    assert "uv export --locked --no-dev" in output
    assert "zricethezav/gitleaks:v8.30.1" in output
    assert "makemigrations --check --dry-run" in output


def test_migrations_target_takes_app_and_name() -> None:
    output = dry_run("migrations", ci=False, variables=["APP=accounts", "NAME=add_note"])
    assert "makemigrations accounts --name add_note" in output
    assert "ruff format co2platform/accounts/migrations" in output


def test_workflow_actions_are_pinned_to_commits() -> None:
    uses = USES.findall(read(".github/workflows/ci.yml"))
    assert uses
    assert [ref for ref in uses if not PINNED.fullmatch(ref)] == []


def test_workflow_matches_06() -> None:
    workflow = read(".github/workflows/ci.yml")
    for expected in (
        "APP_ENV: ci",
        "image: postgres:18.7",
        "fetch-depth: 0",
        'version: "0.13.14"',
        "persist-credentials: false",
        "needs: static",
        "secrets_dir=$PWD/secrets",
        "make fmt-check lint typecheck lint-imports vendor-check",
        "make e2e",
        "playwright install --with-deps chromium",
    ):
        assert expected in workflow
    assert "docker compose" not in workflow
    assert "ci-throwaway-superuser" in read(".gitleaks.toml")


def test_health_checks_log_in_as_postgres() -> None:
    assert 'test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres"]' in read(
        "compose.yaml"
    )
    assert '--health-cmd "pg_isready -h 127.0.0.1 -U postgres"' in read(".github/workflows/ci.yml")


def test_build_env_names_only_throwaway_secret_files() -> None:
    entries = env_entries("deploy/build.env")
    secret_keys = {key for key in entries if "SECRET" in key or "PASSWORD" in key}
    assert secret_keys == {"DJANGO_SECRET_KEY_FILE", "DATABASE_APP_PASSWORD_FILE"}
    assert all(entries[key].startswith("build/secrets/") for key in secret_keys)
    assert entries["APP_ENV"] == "production"


def test_typecheck_target_runs_in_the_test_environment() -> None:
    # mypy must see the probe app, which is installed only in test and ci (P02 D4, K76-10).
    output = dry_run("typecheck", ci=False)
    assert "uv run --env-file .env --env-file .env.test mypy co2platform tests" in output


def test_migrations_check_runs_in_the_test_environment() -> None:
    # A forgotten migration of the probe app, installed only in test and ci, must fail locally too.
    output = dry_run("migrations-check", ci=False)
    assert (
        "uv run --env-file .env --env-file .env.test python manage.py makemigrations --check"
        " --dry-run" in output
    )


def test_check_runs_the_vendor_check() -> None:
    output = dry_run("check", ci=True)
    assert "uv run python tools/vendor.py check" in output


def test_test_target_holds_the_policy_coverage() -> None:
    output = dry_run("test", ci=True)
    assert "coverage report --fail-under=95 --include=co2platform/accounts/policy.py" in output


def test_test_target_holds_the_calc_coverage() -> None:
    output = dry_run("test", ci=True)
    assert "coverage report --fail-under=95 --include='co2platform/calc/*'" in output


def test_e2e_target_selects_the_marker() -> None:
    output = dry_run("e2e", ci=True)
    assert "uv run --env-file .env --env-file .env.test pytest -m e2e" in output
    assert "docker compose" not in output


def test_bootstrap_target_creates_the_local_operator() -> None:
    output = dry_run("bootstrap", ci=True)
    assert "python manage.py bootstrap_operator" in output
    assert "--email admin@example.test --skip-existing" in output


def test_seed_demo_target_fills_the_development_database() -> None:
    lines = dry_run("seed-demo", ci=False).splitlines()
    assert lines == [
        DB_UP,
        "uv run --env-file .env python manage.py seed_demo --email admin@example.test"
        " --supplier-email stahl@example.test",
    ]


def test_setup_loads_no_browser_and_creates_no_operator() -> None:
    output = dry_run("setup", ci=True)
    assert "playwright" not in output
    assert "bootstrap_operator" not in output
    assert "uv run playwright install chromium" in dry_run("e2e-setup", ci=True)


def test_mailpit_runs_only_under_its_compose_profile() -> None:
    assert "mailpit" not in dry_run("up", ci=False)
    assert "docker compose --profile mail up -d --wait mailpit" in dry_run("mail-up", ci=False)
    assert "docker compose --profile mail stop" in dry_run("down", ci=False)


def test_the_readme_names_only_existing_targets_and_has_the_p11_sections() -> None:
    """Plan P11 T4: quick start, checks, structure, known limitations and the license note; every
    make target the README names exists."""
    readme = read("README.md")
    named = {first or second for first, second in README_TARGET.findall(readme)}
    assert named <= TARGETS
    assert {"setup", "mail-up", "seed-demo", "run", "check-all", "e2e-setup", "e2e"} <= named
    assert re.findall(r"^## (.+)$", readme, re.MULTILINE) == README_HEADINGS
    assert readme.endswith(
        "License: not yet decided; all rights reserved until a license file is added.\n"
    )


def test_the_readme_states_what_a_stopped_seed_demo_and_the_export_limits_mean() -> None:
    """K89-01 to K89-03: the quick start names the mail server and its inbox and says what a
    stop of seed-demo means; the limits name the export block, the only mail and the schema
    copy."""
    readme = read("README.md")
    quick_start = readme.split("## Quick start")[1].split("\n## ")[0]
    for phrase in (
        "make mail-up",
        "http://127.0.0.1:8025",
        "stops if the mail server is not reachable",
        "half demo",
    ):
        assert phrase in quick_start, phrase
    limits = readme.split("## Known limitations")[1]
    for phrase in (
        "blocks every product without own manufacturing",
        "no mail except the invitation",
        "copy of the PACT OpenAPI file that is not in the repository",
    ):
        assert phrase in limits, phrase
