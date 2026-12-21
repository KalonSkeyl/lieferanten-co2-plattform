"""Ranking by purchase value of 05 9.2, shared by the run and the live supplier list (03 C.2)."""

from __future__ import annotations

from decimal import Decimal

from co2platform.calc.scope3 import rank_by_value

D = Decimal


def test_ranked_by_value_descending_and_zero_not_ranked() -> None:
    ranked, unranked = rank_by_value({"S-A": D(500000), "S-B": D(300000), "S-C": D(0)})
    assert ranked == (("S-A", D(500000)), ("S-B", D(300000)))
    assert unranked == ("S-C",)


def test_a_tie_is_broken_by_the_key_ascending() -> None:
    ranked, _ = rank_by_value({"S-200": D(100), "S-100": D(100), "S-050": D(99)})
    assert [key for key, _ in ranked] == ["S-100", "S-200", "S-050"]
