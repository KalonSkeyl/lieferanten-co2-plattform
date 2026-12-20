"""Argon2id with the parameters of 06 4.3 (OWASP: m=19456 KiB, t=2, p=1)."""

from __future__ import annotations

from django.contrib.auth.hashers import Argon2PasswordHasher


class Argon2idHasher(Argon2PasswordHasher):
    time_cost = 2
    memory_cost = 19456
    parallelism = 1
