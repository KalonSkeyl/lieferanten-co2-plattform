"""Choice of data source (05 2.6, 5.1) and of the emission factor (05 5.3), DQR grades (05 8.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from co2platform.calc.codes import Code
from co2platform.calc.types import (
    Dataset,
    DatasetVersion,
    EvidenceCheck,
    EvidenceResult,
    Factor,
    FactorChoice,
    FactorEntry,
    FactorSet,
    FactorVersion,
    Part,
    Variant,
)

SUBDIVIDED = frozenset({"US", "CA", "BR", "AR", "MX", "RU", "IN", "CN", "AU"})
TEMPORAL_LIMITS = ((366, 1), (731, 2), (1096, 3), (1461, 4))
VARIANT_RANK = {Variant.SUPPLIER_SPECIFIC: 1, Variant.HYBRID: 2}
EST_ORDER = (
    (Code.REJ_EXPIRED, Code.EST_DS_EXPIRED),
    (Code.REJ_YEAR_AFTER_B, Code.EST_DS_YEAR_AFTER_B),
    (Code.REJ_PERIOD_OPEN, Code.EST_DS_PERIOD_OPEN),
    (Code.REJ_NOT_APPROVED, Code.EST_DS_NOT_APPROVED),
    (Code.REJ_REVOKED, Code.EST_DS_REVOKED),
    (Code.REJ_OTHER_SUPPLIER, Code.EST_DS_OTHER_SUPPLIER),
)


def _version(v: DatasetVersion) -> int:
    return v.version


def _factor_version(v: FactorVersion) -> int:
    return v.version


def period_end(explicit: date | None, data_year: int) -> date:
    """reference_period_end, without a value 31.12. of the data year (05 2.6)."""
    return explicit if explicit is not None else date(data_year, 12, 31)


def validity(data_year: int, end: date, run_year: int, cutoff_date: date) -> str | None:
    """Validity rule of 05 2.6 in the fixed order (a), (b), (c); None means usable."""
    if not end < cutoff_date:
        return "PERIOD_OPEN"
    if run_year > data_year + 3:
        return "EXPIRED"
    if data_year > run_year and not (
        data_year == run_year + 1 and end <= date(run_year + 1, 6, 30)
    ):
        return "YEAR_AFTER_B"
    return None


def temporal(end: date, pcf_end: date) -> int:
    """Temporal DQR grade from the distance in days to e_P (05 8.4)."""
    days = abs((pcf_end - end).days)
    return next((grade for limit, grade in TEMPORAL_LIMITS if days <= limit), 5)


def geographical(region: str, country: str, rer_members: tuple[str, ...]) -> int:
    """G(f, h) of 05 8.1."""
    if region == country:
        return 2 if country in SUBDIVIDED else 1
    if region == "RER" and country in rer_members:
        return 3
    return 4 if region == "GLO" else 5


def base_unit_at(part: Part, moment: datetime) -> str:
    """Base unit of the part at a moment; unit_history ascending (05 2.4)."""
    if not part.unit_history:
        return part.base_unit
    known = [unit for since, unit in part.unit_history if since <= moment]
    return known[-1] if known else part.unit_history[0][1]


def evidence_accepted(
    checks: tuple[EvidenceCheck, ...], evidence_id: str | None, cutoff: datetime
) -> bool:
    """05 2.16: the latest check up to cutoff decides; on equal time the later appended one."""
    seen = [
        (c.checked_at, i, c.result)
        for i, c in enumerate(checks)
        if c.evidence_id == evidence_id and c.checked_at <= cutoff
    ]
    return bool(seen) and max(seen)[2] is EvidenceResult.ACCEPTED


@dataclass(frozen=True, slots=True, kw_only=True)
class Effectiveness:
    recorded: tuple[DatasetVersion, ...]
    approved: tuple[DatasetVersion, ...]
    effective: tuple[DatasetVersion, ...]


def effectiveness(ds: Dataset, cutoff: datetime) -> Effectiveness:
    """05 2.6: approved and not retracted up to cutoff, no revocation at or after approval."""
    recorded = tuple(v for v in ds.versions if v.recorded_at <= cutoff)
    revoked = [r for r in ds.revocations if r <= cutoff]
    approved = tuple(
        v
        for v in recorded
        if v.approved_at is not None
        and v.approved_at <= cutoff
        and not (v.retracted_at is not None and v.retracted_at <= cutoff)
    )
    effective = tuple(
        v
        for v in approved
        if v.approved_at is not None and not any(v.approved_at <= r for r in revoked)
    )
    return Effectiveness(recorded=recorded, approved=approved, effective=effective)


@dataclass(frozen=True, slots=True, kw_only=True)
class Candidates:
    rejected: tuple[tuple[str, Code], ...]
    ranked: tuple[tuple[Dataset, DatasetVersion], ...]


def candidates(
    part: Part,
    supplier_id: str | None,
    datasets: tuple[Dataset, ...],
    *,
    run_year: int,
    cutoff: datetime,
    cutoff_date: date,
    period_start: date | None,
) -> Candidates:
    """05 5.1 S1 to S4; period_start is s_P of a product run, None in a Scope 3 run."""
    rejected: list[tuple[str, Code]] = []
    usable: list[tuple[Dataset, DatasetVersion]] = []
    for ds in datasets:
        if ds.part_id != part.part_id:
            continue
        eff = effectiveness(ds, cutoff)
        if not eff.recorded or max(eff.recorded, key=_version).deleted:
            continue
        end = period_end(ds.reference_period_end, ds.data_year)
        if ds.supplier_id != supplier_id:
            rejected.append((ds.dataset_id, Code.REJ_OTHER_SUPPLIER))
        elif not eff.effective:
            code = Code.REJ_REVOKED if eff.approved else Code.REJ_NOT_APPROVED
            rejected.append((ds.dataset_id, code))
        elif (why := validity(ds.data_year, end, run_year, cutoff_date)) is not None:
            rejected.append((ds.dataset_id, Code("REJ_" + why)))
        else:
            usable.append((ds, max(eff.effective, key=_version)))

    def rank(item: tuple[Dataset, DatasetVersion]) -> tuple[int, int, int, int]:
        ds = item[0]
        end = period_end(ds.reference_period_end, ds.data_year)
        early = 0 if period_start is None or end < period_start else 1
        return (VARIANT_RANK[ds.variant], early, abs(run_year - ds.data_year), -ds.data_year)

    return Candidates(rejected=tuple(rejected), ranked=tuple(sorted(usable, key=rank)))


def est_reason(rejected: tuple[tuple[str, Code], ...], unusable: bool) -> Code:
    """Main code of a position with supplier but without a used dataset (05 10.1)."""
    if unusable:
        return Code.EST_DS_UNUSABLE
    codes = {code for _, code in rejected}
    return next((est for rej, est in EST_ORDER if rej in codes), Code.EST_NO_DATASET)


@dataclass(frozen=True, slots=True, kw_only=True)
class FactorQuery:
    key: str
    country: str
    unit: str
    prefer_processing: bool | None = None
    processing_only: bool | None = None


def pick_factor(
    factor_set: FactorSet,
    factors: dict[str, Factor],
    query: FactorQuery,
    *,
    cutoff: datetime,
    run_year: int,
) -> FactorChoice | None:
    """05 5.3 F1 to F4: first entry in sort order whose version passes F3."""
    country, pref = query.country, query.prefer_processing

    def known(entry: FactorEntry) -> bool:
        factor = factors.get(entry.factor_id)
        return factor is not None and any(v.recorded_at <= cutoff for v in factor.versions)

    def proc(entry: FactorEntry) -> bool:
        return factors[entry.factor_id].includes_processing

    def step(entry: FactorEntry) -> int:
        if entry.region == country:
            return 1
        if entry.region == "RER" and country in factor_set.rer_members:
            return 2
        return 3 if entry.region == "GLO" else 4

    def order(entry: FactorEntry) -> tuple[int, int, str, int, str]:
        miss = 0 if pref is None or proc(entry) == pref else 1
        return (step(entry), miss, entry.region, int(proc(entry)), entry.factor_id)

    entries = [e for e in factor_set.entries if e.activity_key == query.key and known(e)]
    if query.processing_only is not None:
        entries = [e for e in entries if proc(e) == query.processing_only]
    year_end = date(run_year, 12, 31)
    for entry in sorted(entries, key=order):
        factor = factors[entry.factor_id]
        v = max((v for v in factor.versions if v.recorded_at <= cutoff), key=_factor_version)
        if v.deleted or v.unit != query.unit or v.valid_from > year_end:
            continue
        if v.valid_to is not None and not year_end < v.valid_to:
            continue
        codes: list[Code] = []
        tech = v.technological
        if step(entry) == 4:
            codes.append(Code.W_FACTOR_REGION_FALLBACK)
        if pref is False and factor.includes_processing:
            codes.append(Code.W_DOUBLE_COUNT_PROCESSING)
            tech = max(tech, 4)
        return FactorChoice(
            factor_id=entry.factor_id,
            includes_processing=factor.includes_processing,
            version=v,
            step=step(entry),
            geographical=geographical(v.region, country, factor_set.rer_members),
            technological=tech,
            codes=tuple(codes),
        )
    return None
