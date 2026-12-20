"""Create the local secret files and .env (06 11.2, 11.3).

Without --write the script only lists the files it would create. With --write it creates every
missing file under secrets/ (secrets.token_urlsafe(48), no trailing newline) and copies
.env.example to .env; existing files stay untouched. It aborts when the database volume exists
but secret files are missing. With --build-secrets it targets build/secrets/ instead and
rewrites the throwaway files of `make deploy-check`. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
SECRET_NAMES = ("django_secret_key", "db_app_password", "db_migrator_password", "postgres_password")
BUILD_SECRET_NAMES = ("django_secret_key", "db_app_password")
DEFAULT_PROJECT_NAME = "co2platform"


class SetupError(Exception):
    """A state the script must not repair on its own."""


def volume_name() -> str:
    project = os.environ.get("COMPOSE_PROJECT_NAME") or DEFAULT_PROJECT_NAME
    return f"{project}_db-data"


def docker_volume_exists(name: str) -> bool:
    """True if the volume exists; only "No such volume" means False, any other failure aborts."""
    docker = shutil.which("docker")
    if docker is None:
        return False
    result = subprocess.run(  # noqa: S603
        [docker, "volume", "inspect", name], capture_output=True, text=True, check=False
    )
    if result.returncode == 0:
        return True
    if "no such volume" in result.stderr.lower():
        return False
    raise SystemExit(f"docker volume inspect failed: {result.stderr.strip()}")


def _default_volume_exists() -> bool:
    return docker_volume_exists(volume_name())


def plan_local(project_dir: Path, volume_exists: Callable[[], bool]) -> list[Path]:
    secret_dir = project_dir / "secrets"
    missing = [secret_dir / name for name in SECRET_NAMES if not (secret_dir / name).exists()]
    if missing and volume_exists():
        raise SetupError(
            "the database volume exists but secret files are missing; "
            "run `make db-reset` (local) or rotate the passwords (06 11.9)"
        )
    env_file = project_dir / ".env"
    return missing if env_file.exists() else [*missing, env_file]


def plan_build(project_dir: Path) -> list[Path]:
    return [project_dir / "build" / "secrets" / name for name in BUILD_SECRET_NAMES]


def write_file(project_dir: Path, path: Path) -> None:
    if path.name == ".env":
        shutil.copyfile(project_dir / ".env.example", path)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    path.chmod(0o644)


def main(
    argv: Sequence[str] | None = None,
    *,
    project_dir: Path = PROJECT_DIR,
    volume_exists: Callable[[], bool] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Create local secrets and .env (06 11.3).")
    parser.add_argument("--write", action="store_true", help="create the files (default: list)")
    parser.add_argument(
        "--build-secrets", action="store_true", help="throwaway secrets for make deploy-check"
    )
    args = parser.parse_args(argv)
    try:
        if args.build_secrets:
            planned = plan_build(project_dir)
        else:
            planned = plan_local(project_dir, volume_exists or _default_volume_exists)
    except SetupError as error:
        sys.stderr.write(f"make_env: {error}\n")
        return 1
    if not planned:
        sys.stdout.write("make_env: nothing to do\n")
        return 0
    for path in planned:
        relative = path.relative_to(project_dir).as_posix()
        if args.write:
            write_file(project_dir, path)
            sys.stdout.write(f"created: {relative}\n")
        else:
            sys.stdout.write(f"would create: {relative}\n")
    if not args.write:
        sys.stdout.write("make_env: run again with --write to create these files\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
