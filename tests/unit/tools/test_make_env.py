"""tools/make_env.py and the env files (06 11.2, 11.3; R8)."""

from __future__ import annotations

import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from tools import make_env

REPO_ROOT = Path(__file__).resolve().parents[3]
REQUIRED_LOCAL_KEYS = {
    "APP_ENV",
    "DJANGO_SECRET_KEY_FILE",
    "PUBLIC_BASE_URL",
    "DATABASE_HOST",
    "DATABASE_PORT",
    "DATABASE_NAME",
    "DATABASE_ROLE",
    "DATABASE_APP_PASSWORD_FILE",
    "DATABASE_MIGRATOR_PASSWORD_FILE",
    "MAIL_HOST",
    "MAIL_PORT",
    "LOG_LEVEL",
}


def env_entries(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            key, _, value = line.partition("=")
            entries[key.strip()] = value.strip()
    return entries


def seed_example(project: Path) -> None:
    (project / ".env.example").write_text("APP_ENV=local\n", encoding="utf-8")


def no_volume() -> bool:
    return False


def volume_present() -> bool:
    return True


def test_without_write_only_lists(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seed_example(tmp_path)
    assert make_env.main([], project_dir=tmp_path, volume_exists=no_volume) == 0
    out = capsys.readouterr().out
    assert "would create: secrets/django_secret_key" in out
    assert "would create: .env" in out
    assert not (tmp_path / "secrets").exists()
    assert not (tmp_path / ".env").exists()


def test_write_creates_secrets_and_env(tmp_path: Path) -> None:
    seed_example(tmp_path)
    assert make_env.main(["--write"], project_dir=tmp_path, volume_exists=no_volume) == 0
    for name in make_env.SECRET_NAMES:
        value = (tmp_path / "secrets" / name).read_text(encoding="utf-8")
        assert len(value) == 64
        assert not value.endswith("\n")
    assert stat.S_IMODE((tmp_path / "secrets").stat().st_mode) == 0o700
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "APP_ENV=local\n"


def test_write_tightens_an_existing_secrets_directory(tmp_path: Path) -> None:
    seed_example(tmp_path)
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets").chmod(0o755)
    assert make_env.main(["--write"], project_dir=tmp_path, volume_exists=no_volume) == 0
    assert stat.S_IMODE((tmp_path / "secrets").stat().st_mode) == 0o700


def test_existing_files_are_kept(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seed_example(tmp_path)
    make_env.main(["--write"], project_dir=tmp_path, volume_exists=no_volume)
    (tmp_path / "secrets" / "db_app_password").write_text("keep", encoding="utf-8")
    capsys.readouterr()
    assert make_env.main(["--write"], project_dir=tmp_path, volume_exists=no_volume) == 0
    assert (tmp_path / "secrets" / "db_app_password").read_text(encoding="utf-8") == "keep"
    assert "nothing to do" in capsys.readouterr().out


def test_volume_without_secrets_aborts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seed_example(tmp_path)
    assert make_env.main(["--write"], project_dir=tmp_path, volume_exists=volume_present) == 1
    assert "make db-reset" in capsys.readouterr().err
    assert not (tmp_path / "secrets").exists()


def test_volume_with_all_secrets_only_adds_env(tmp_path: Path) -> None:
    seed_example(tmp_path)
    make_env.main(["--write"], project_dir=tmp_path, volume_exists=no_volume)
    (tmp_path / ".env").unlink()
    assert make_env.main(["--write"], project_dir=tmp_path, volume_exists=volume_present) == 0
    assert (tmp_path / ".env").exists()


def test_build_secrets_are_rewritten_on_every_run(tmp_path: Path) -> None:
    args = ["--write", "--build-secrets"]
    assert make_env.main(args, project_dir=tmp_path, volume_exists=volume_present) == 0
    key = tmp_path / "build" / "secrets" / "django_secret_key"
    first = key.read_text(encoding="utf-8")
    make_env.main(args, project_dir=tmp_path, volume_exists=volume_present)
    assert key.read_text(encoding="utf-8") != first
    assert (tmp_path / "build" / "secrets" / "db_app_password").exists()


def test_volume_name_follows_the_compose_project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "co2proof")
    assert make_env.volume_name() == "co2proof_db-data"
    monkeypatch.delenv("COMPOSE_PROJECT_NAME")
    assert make_env.volume_name() == "co2platform_db-data"


def fake_docker(monkeypatch: pytest.MonkeyPatch, returncode: int, stderr: str) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: "docker")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess([], returncode, "", stderr),
    )


def test_unreachable_docker_aborts_instead_of_reporting_no_volume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_docker(
        monkeypatch, 1, "Cannot connect to the Docker daemon at unix:///var/run/docker.sock"
    )
    with pytest.raises(SystemExit, match="docker volume inspect failed: Cannot connect"):
        make_env.docker_volume_exists("co2platform_db-data")


def test_missing_volume_is_reported_as_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_docker(monkeypatch, 1, "Error: No such volume: co2platform_db-data")
    assert make_env.docker_volume_exists("co2platform_db-data") is False


def test_env_files_hold_no_secret_values() -> None:
    for name in (".env.example", ".env.test", ".env.migrate"):
        for key in env_entries(REPO_ROOT / name):
            assert key.endswith("_FILE") or not ("PASSWORD" in key or "SECRET" in key), key


def test_env_example_names_every_local_variable() -> None:
    assert set(env_entries(REPO_ROOT / ".env.example")) >= REQUIRED_LOCAL_KEYS


def test_test_and_migrate_files_switch_environment_and_role() -> None:
    assert env_entries(REPO_ROOT / ".env.test") == {"APP_ENV": "test", "DATABASE_ROLE": "app"}
    assert env_entries(REPO_ROOT / ".env.migrate") == {"DATABASE_ROLE": "migrator"}
