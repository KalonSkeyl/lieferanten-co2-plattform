"""Environment variables and secret files (06 11.2); the only module that reads os.environ."""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Final

PROJECT_DIR: Final = Path(__file__).resolve().parents[2]


class AppEnv(StrEnum):
    LOCAL = "local"
    TEST = "test"
    CI = "ci"
    PRODUCTION = "production"


class ConfigurationError(RuntimeError):
    """A required variable or secret file is missing or invalid; the message names the variable."""


class Environment:
    """Read-only view on environment variables; relative file paths resolve against the project."""

    def __init__(self, values: Mapping[str, str], project_dir: Path = PROJECT_DIR) -> None:
        self._values = values
        self.project_dir = project_dir

    def optional(self, name: str) -> str | None:
        value = self._values.get(name, "").strip()
        return value or None

    def text(self, name: str) -> str:
        value = self.optional(name)
        if value is None:
            raise ConfigurationError(f"{name} is not set")
        return value

    def text_or(self, name: str, default: str) -> str:
        return self.optional(name) or default

    def integer(self, name: str) -> int:
        try:
            return int(self.text(name))
        except ValueError:
            raise ConfigurationError(f"{name} is not an integer") from None

    def csv(self, name: str) -> list[str]:
        return [item.strip() for item in self.text(name).split(",") if item.strip()]

    def app_env(self) -> AppEnv:
        try:
            return AppEnv(self.text("APP_ENV"))
        except ValueError:
            raise ConfigurationError("APP_ENV is not one of local, test, ci, production") from None

    def file_path(self, name: str) -> Path:
        path = Path(self.text(name))
        return path if path.is_absolute() else self.project_dir / path

    def secret(self, name: str) -> str:
        path = self.file_path(name)
        if not path.is_file():
            raise ConfigurationError(f"{name} does not point to a file")
        value = path.read_text(encoding="utf-8").removesuffix("\n")
        if not value:
            raise ConfigurationError(f"{name} points to an empty file")
        return value


def from_os() -> Environment:
    return Environment(os.environ)
