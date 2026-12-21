"""The stored figures of a Scope 3 run without a database (05 9, 14 R8, R8-N; 04 runs_scope3_result):
the primary data share counts only supplier PCF (05 8.1), `t` and `uncaptured_by_code` belong
to the `report` part for third parties (05 9.3)."""

from __future__ import annotations

from decimal import Decimal

from co2platform.runs.results import scope3_values
from co2platform.runs.selectors import comparison_of
from tests.calc.scope3_cases import SCOPE3_CASES


def test_a_supplier_pcf_gives_a_primary_data_share_above_zero_and_a_delta_pcf() -> None:
    """05 14 R8: T-ROHLING-ST is a supplier PCF of 12 per piece with PDS 60 %, 1200 pieces:
    E = 14 400, PDS = DIV_4(100 x 0.6 x 14 400, 89 300) = 9.6753 %; its average is 1200 x 10 kg
    x 1.65 = 19 800, so delta_pcf = 14 400 - 19 800 = -5 400. The demo has no supplier PCF (no
    entry path, Q-65 c), so this is the proof that the column carries the value."""
    result = SCOPE3_CASES["R8"]()
    values = scope3_values(result)
    assert values["pds_percent"] == Decimal("9.6753") > 0
    assert values["pds_sites_percent"] == Decimal("13.3707")
    rows = [
        (p.origin.value, p.emissions, p.site_emissions, p.compare_value) for _, p in result.rows
    ]
    found = comparison_of(rows)
    assert found is not None
    assert (found.p, found.v, found.delta_pcf) == (Decimal(89300), Decimal(86000), Decimal(-5400))


def test_t_and_the_uncaptured_values_by_code_are_part_of_the_report() -> None:
    """05 9.3: scope3_cat1_t = kg / 1000 exact with 9 places (89.300000000 in R8); R8-N has two
    parts without a calculable position, their number and purchase value are listed by code."""
    values = scope3_values(SCOPE3_CASES["R8"]())
    assert values["report"]["t"] == "89.300000000"
    uncaptured = scope3_values(SCOPE3_CASES["R8-N"]())
    assert uncaptured["report"]["uncaptured_by_code"]
    assert "uncaptured_by_code" not in uncaptured["internal"]
    assert set(uncaptured["internal"]) == {"uncaptured_parts", "unranked"}
