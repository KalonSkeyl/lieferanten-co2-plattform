"""Domain errors of 06 9.6; P02 needs only Conflict for CALC_RUNNING, the rest comes with P03."""

from __future__ import annotations


class DomainError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Conflict(DomainError):
    """409 with a code of 03 (06 9.6)."""
