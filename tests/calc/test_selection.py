"""Validity rule (05 2.6), effectiveness, factor choice (05 5.3), DQR grades (05 8.1, 8.4)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from co2platform.calc.codes import Code
from co2platform.calc.selection import (
    FactorQuery,
    effectiveness,
    est_reason,
    geographical,
    pick_factor,
    temporal,
    validity,
)
from co2platform.calc.types import Factor, FactorChoice, FactorEntry, FactorSet, FactorVersion
from tests.calc.builders import CUT, DS0001, FACTORS, REL, RER, ds0001_revoked, utc


@pytest.mark.parametrize(
    ("year", "end", "cutoff_date", "expected"),
    [
        (2022, date(2022, 12, 31), date(2026, 12, 11), None),  # 05 14 R12: B = Y + 3
        (2022, date(2022, 12, 31), date(2029, 6, 30), None),  # 05 14 R12: cutoff late
        (2021, date(2021, 12, 31), date(2026, 12, 11), "EXPIRED"),  # 05 14 R12-b
        (2026, date(2026, 3, 31), date(2026, 12, 11), None),  # 05 14 R12-c: fiscal year
        (2026, date(2026, 12, 31), date(2026, 12, 11), "PERIOD_OPEN"),  # 05 14 R12-c open
        (2026, date(2026, 12, 31), date(2027, 2, 1), "YEAR_AFTER_B"),  # 05 14 R12-d
        (2026, date(2026, 3, 31), date(2026, 3, 31), "PERIOD_OPEN"),  # 05 14 R12-e1
        (2026, date(2026, 3, 31), date(2026, 4, 1), None),  # 05 14 R12-e2
        (2026, date(2026, 7, 31), date(2026, 12, 11), "YEAR_AFTER_B"),  # 05 2.6 (c): after 30.06.
    ],
)
def test_validity_rule(year: int, end: date, cutoff_date: date, expected: str | None) -> None:
    assert validity(year, end, 2025, cutoff_date) == expected


@pytest.mark.parametrize(
    ("days", "grade"),
    [(0, 1), (366, 1), (367, 2), (731, 2), (1096, 3), (1461, 4), (1462, 5)],  # 05 8.4
)
def test_temporal_grade_limits(days: int, grade: int) -> None:
    end = date(2025, 12, 31)
    assert temporal(date.fromordinal(end.toordinal() - days), end) == grade


@pytest.mark.parametrize(
    ("region", "country", "grade"),
    [
        ("DE", "DE", 1),
        ("US", "US", 2),
        ("RER", "AT", 3),
        ("RER", "US", 5),
        ("GLO", "DE", 4),
        ("FR", "DE", 5),
    ],  # 05 8.1 G(f, h)
)
def test_geographical_grade(region: str, country: str, grade: int) -> None:
    assert geographical(region, country, RER) == grade


def test_revocation_ties_and_later_approval() -> None:
    versions = [
        v.version for v in effectiveness(replace(DS0001, revocations=(REL,)), CUT).effective
    ]
    assert versions == []  # 05 14 R2-Q: revoked_at = approved_at counts as revoked
    revoked = ds0001_revoked(utc(2026, 9, 1))
    assert [v.version for v in effectiveness(revoked, utc(2026, 8, 31)).effective] == [1, 2]
    assert [v.version for v in effectiveness(revoked, utc(2026, 9, 15)).effective] == []
    assert [v.version for v in effectiveness(revoked, CUT).effective] == [3]  # 05 14 R2-R


def test_est_reason_order_of_05_10_1() -> None:
    rejected = (("DS-1", Code.REJ_OTHER_SUPPLIER), ("DS-2", Code.REJ_EXPIRED))
    assert est_reason(rejected, False) is Code.EST_DS_EXPIRED
    assert est_reason(rejected, True) is Code.EST_DS_UNUSABLE
    assert est_reason((), False) is Code.EST_NO_DATASET


def entries(*rows: tuple[str, str]) -> FactorSet:
    found = tuple(FactorEntry(factor_id=f, activity_key="k", region=r) for f, r in rows)
    return FactorSet(factor_set_id="T", version=1, published=True, entries=found, rer_members=RER)


V0 = FACTORS["F-STEEL-DE"].versions[0]


def factor(fid: str, region: str, *, proc: bool = False, version: FactorVersion = V0) -> Factor:
    return Factor(
        factor_id=fid, includes_processing=proc, versions=(replace(version, region=region),)
    )


def choose(
    fs: FactorSet, factors: list[Factor], country: str, prefer: bool | None = None
) -> FactorChoice | None:
    query = FactorQuery(key="k", country=country, unit="KGM", prefer_processing=prefer)
    return pick_factor(fs, {f.factor_id: f for f in factors}, query, cutoff=CUT, run_year=2025)


def test_region_steps_and_codes_of_05_5_3() -> None:
    known = [
        factor("A-DE", "DE"),
        factor("B-RER", "RER"),
        factor("C-GLO", "GLO"),
        factor("D-FR", "FR"),
    ]
    fs = entries(("A-DE", "DE"), ("B-RER", "RER"), ("C-GLO", "GLO"), ("D-FR", "FR"))
    picks = {c: choose(fs, known, c) for c in ("DE", "AT", "US")}
    assert [(c, p.factor_id, p.step) for c, p in picks.items() if p] == [
        ("DE", "A-DE", 1),
        ("AT", "B-RER", 2),
        ("US", "C-GLO", 3),
    ]  # 05 5.3 F2 steps i to iii
    other = choose(entries(("D-FR", "FR")), known, "DE")
    assert other is not None and other.codes == (Code.W_FACTOR_REGION_FALLBACK,)
    assert other.geographical == 5  # 05 I-13: step iv <=> code <=> G = 5


def test_processing_preference_and_double_count() -> None:
    plain, proc = factor("A", "DE"), factor("B", "DE", proc=True)
    fs = entries(("A", "DE"), ("B", "DE"))
    assert (choose(fs, [plain, proc], "DE", prefer=True) or plain).factor_id == "B"
    only_proc = choose(entries(("B", "DE")), [proc], "DE", prefer=False)
    assert only_proc is not None  # 05 5.3 F4: pref false with proc true
    assert (only_proc.codes, only_proc.technological) == ((Code.W_DOUBLE_COUNT_PROCESSING,), 4)


@pytest.mark.parametrize(
    "version",
    [
        replace(V0, valid_to=date(2025, 12, 31)),
        replace(V0, valid_from=date(2026, 1, 1)),
        replace(V0, deleted=True),
        replace(V0, unit="KWH"),
        replace(V0, recorded_at=utc(2027, 1, 1)),
    ],  # 05 5.3 F1, F3
)
def test_unusable_versions_are_skipped(version: FactorVersion) -> None:
    fs = entries(("A", "DE"), ("B", "GLO"))
    chosen = choose(fs, [factor("A", "DE", version=version), factor("B", "GLO")], "DE")
    assert chosen is not None and chosen.factor_id == "B"
