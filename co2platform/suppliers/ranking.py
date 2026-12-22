"""Supplier ranking of 03 C.2 (REQ-024, REQ-046; AK-060, AK-061): live from the purchases of the
chosen year, ranked by the rule of 05 9.2 (`calc.scope3.rank_by_value`), ties by the supplier
number; the first `top_supplier_n` carry the Top-n mark. Columns about released data, access and
requests and the collective actions of C.2 come with P08 (Plan P07b D2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Final

from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import list_organizations
from co2platform.accounts.setup import current_config
from co2platform.calc.numbers import CALC_CONTEXT, quantize
from co2platform.calc.scope3 import percent, rank_by_value
from co2platform.erp.request_parts import purchase_years, supplier_numbers, supplier_purchases
from co2platform.platform.access import Actor, acting_as

TOP_N_DEFAULT: Final = 20
NOT_RANKED: Final = "nicht gereiht"
NO_PURCHASE: Final = "kein Einkauf"


@dataclass(frozen=True, slots=True)
class RankRow:
    rank: str
    supplier_no: str
    name: str
    value_eur: str
    share: str
    cumulative: str
    top: bool
    parts: int


@dataclass(frozen=True, slots=True)
class RankingPage:
    year: int | None
    years: tuple[int, ...]
    top_n: int
    top_share: str
    rows: tuple[RankRow, ...]


def _percent(value: Decimal) -> str:
    """One decimal place with a decimal comma (03 C.2 "in % mit einer Nachkommastelle").

    Rounded with calc.numbers.quantize, the one rounding of 05 11.2: the caller runs inside
    CALC_CONTEXT, whose Inexact trap a bare Decimal.quantize would trip for 53,8462 %.
    """
    return format(quantize(value, 1), "f").replace(".", ",")


def _euro(value: Decimal) -> str:
    """Two places, a space between thousands, a decimal comma (03 GR-02)."""
    return format(value, ",.2f").replace(",", " ").replace(".", ",")


def supplier_ranking(actor: Actor, *, year: int | None) -> RankingPage:
    """RZ-02: every supplier organization; ranked ones first, then value 0, then no purchase."""
    authorize(actor, "RZ-02")
    names = {row.id: row.name for row in list_organizations(actor).rows}
    with acting_as(actor):
        years = purchase_years()
        chosen = year if year in years else (years[0] if years else None)
        bought = supplier_purchases(chosen) if chosen is not None else None
        numbers = supplier_numbers()
        config = current_config()
    top_n = config.top_supplier_n if config is not None else TOP_N_DEFAULT
    values = {} if bought is None else bought.values
    parts = {} if bought is None else bought.parts
    orgs = {numbers.get(org_id, str(org_id)): org_id for org_id in values}
    ranked, unranked = rank_by_value({number: values[org] for number, org in orgs.items()})
    rows: list[RankRow] = []
    cumulative = Decimal(0)
    with localcontext(CALC_CONTEXT):
        total = sum(values.values(), Decimal(0))
        for place, (number, value) in enumerate(ranked, start=1):
            cumulative += value
            org_id = orgs[number]
            rows.append(
                RankRow(
                    str(place),
                    number,
                    names.get(org_id, ""),
                    _euro(value),
                    _percent(percent(value, total)),
                    _percent(percent(cumulative, total)),
                    place <= top_n,
                    parts.get(org_id, 0),
                )
            )
        top_value = sum((value for _, value in ranked[:top_n]), Decimal(0))
        top_share = _percent(percent(top_value, total)) if total > 0 else ""
    rows += [
        RankRow(
            NOT_RANKED,
            number,
            names.get(orgs[number], ""),
            _euro(Decimal(0)),
            "",
            "",
            False,
            parts.get(orgs[number], 0),
        )
        for number in unranked
    ]
    without = sorted((name, org_id) for org_id, name in names.items() if org_id not in values)
    rows += [
        RankRow(NO_PURCHASE, numbers.get(org_id, ""), name, "", "", "", False, 0)
        for name, org_id in without
    ]
    return RankingPage(chosen, years, top_n, top_share, tuple(rows))
