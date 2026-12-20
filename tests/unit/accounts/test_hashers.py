"""Argon2id parameters of 06 4.3; no database."""

from __future__ import annotations

from django.contrib.auth.hashers import check_password, make_password

from co2platform.accounts.hashers import Argon2idHasher


def test_argon2id_uses_the_owasp_parameters() -> None:
    encoded = make_password("ein-langes-testpasswort", hasher=Argon2idHasher())
    assert encoded.startswith("argon2$argon2id$v=19$m=19456,t=2,p=1$")
    assert check_password("ein-langes-testpasswort", encoded)
