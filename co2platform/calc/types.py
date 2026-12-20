"""Input and output types of the calc core, field names as in 05 (06 6.3).

Collections are tuples; the loader (P09) hands them over sorted by their key.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from co2platform.calc.codes import Code

KGM = "KGM"


class PartType(StrEnum):
    PURCHASED = "purchased"
    ASSEMBLY = "assembly"


class Variant(StrEnum):
    SUPPLIER_SPECIFIC = "supplier_specific"
    HYBRID = "hybrid"


class GwpBasis(StrEnum):
    AR4 = "AR4"
    AR5 = "AR5"
    AR6 = "AR6"
    UNKNOWN = "unknown"


class Scope1Basis(StrEnum):
    # 05 2.6.2 lists the value; the site calculation aid (NB-22) that sets it is not part of P04,
    # fuel_consumption is reached only through finished site values from the loader (P09).
    FUEL_CONSUMPTION = "fuel_consumption"
    OWN_DATA_CONFIRMED = "own_data_confirmed"
    UNCONFIRMED = "unconfirmed"


class LineKind(StrEnum):
    MATERIAL = "material"
    COMPONENT = "component"


class AdditionalKind(StrEnum):
    OWN_MANUFACTURING = "own_manufacturing"
    INBOUND_TRANSPORT = "inbound_transport"
    PACKAGING = "packaging"
    WASTE = "waste"
    OTHER = "other"


class EvidenceResult(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class Origin(StrEnum):
    SUPPLIER_PCF = "supplier_pcf"
    SUPPLIER_HYBRID = "supplier_hybrid"
    SECONDARY_AVERAGE = "secondary_average"
    NOT_CALCULABLE = "not_calculable"


class Boundary(StrEnum):
    CRADLE_TO_GATE = "cradle_to_gate"
    MATERIAL_PLUS_SUPPLIER_SITE = "material_plus_supplier_site"
    MATERIAL_ONLY = "material_only"


class ComponentType(StrEnum):
    SUPPLIER_PCF = "SUPPLIER_PCF"
    S1 = "S1"
    S1_OTHER = "S1_OTHER"
    S2_MARKET = "S2_MARKET"
    S2_LOCATION = "S2_LOCATION"
    MATERIAL = "MATERIAL"
    COMPONENT = "COMPONENT"
    AVERAGE = "AVERAGE"
    ADD = "ADD"


SITE_TYPES = frozenset(
    {
        ComponentType.S1,
        ComponentType.S1_OTHER,
        ComponentType.S2_MARKET,
        ComponentType.S2_LOCATION,
    }
)


class Status(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    NOT_CALCULABLE = "not_calculable"


@dataclass(frozen=True, slots=True, kw_only=True)
class Dqr:
    technological: int
    geographical: int
    temporal: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Part:
    part_id: str
    part_type: PartType
    base_unit: str
    kg_per_base_unit: Decimal | None = None
    material: str | None = None
    supplier_id: str | None = None
    bom_id: str | None = None
    unit_history: tuple[tuple[datetime, str], ...] = ()
    customer_supplied_parts: tuple[str, ...] = ()

    @property
    def has_bom(self) -> bool:
        """Owner of a BOM (05 2.4); a purchased one gets W_PURCHASED_WITH_BOM (05 10.1)."""
        return self.bom_id is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class BomPosition:
    pos_no: int
    part_id: str
    quantity: Decimal
    unit: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Bom:
    bom_id: str
    base_quantity: Decimal
    positions: tuple[BomPosition, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Supplier:
    supplier_id: str
    country: str
    is_material_producer: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class FactorVersion:
    version: int
    recorded_at: datetime
    value: Decimal
    unit: str
    region: str
    reference_year: int | None  # factor_year of 05 2.9; None = unknown, temporal 5
    technological: int
    gwp: GwpBasis
    valid_from: date
    valid_to: date | None = None
    deleted: bool = False
    source_name: str
    source_version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Factor:
    factor_id: str
    includes_processing: bool
    versions: tuple[FactorVersion, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class FactorEntry:
    factor_id: str
    activity_key: str
    region: str


@dataclass(frozen=True, slots=True, kw_only=True)
class FactorSet:
    factor_set_id: str
    version: int
    published: bool
    entries: tuple[FactorEntry, ...]
    rer_members: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceCheck:
    evidence_id: str
    checked_at: datetime
    result: EvidenceResult


@dataclass(frozen=True, slots=True, kw_only=True)
class SupplierPcf:
    declared_unit: str
    pcf: Decimal
    pds: Decimal | None = None
    dqr: Dqr | None = None
    gwp: GwpBasis = GwpBasis.UNKNOWN
    supplier_exempted_percent: Decimal | None = None
    customer_supplied_included: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteBlock:
    data_year: int
    reference_period_end: date
    country: str
    scope1: Decimal
    scope1_other: Decimal | None = None
    scope1_basis: Scope1Basis = Scope1Basis.UNCONFIRMED
    scope1_evidence_id: str | None = None
    coverage_percent: Decimal = Decimal(0)
    s2_market: Decimal = Decimal(0)
    s2_rest: Decimal = Decimal(0)
    gwp: GwpBasis = GwpBasis.UNKNOWN
    grid_factor_source: tuple[str, str] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InputLine:
    kind: LineKind
    material_key: str | None = None
    mass_kg: Decimal | None = None
    pieces: Decimal | None = None
    mass_kg_per_piece: Decimal | None = None
    upstream_pcf: Decimal | None = None
    upstream_pds: Decimal | None = None
    upstream_dqr: Dqr | None = None
    gwp: GwpBasis = GwpBasis.UNKNOWN
    origin_country: str | None = None
    prefill_unchanged: bool = False
    customer_supplied: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class HybridData:
    trading_goods_confirmed: bool = False
    site: SiteBlock | None = None
    lines: tuple[InputLine, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class DatasetVersion:
    version: int
    recorded_at: datetime
    approved_at: datetime | None = None
    retracted_at: datetime | None = None
    deleted: bool = False
    unit: str
    pcf: SupplierPcf | None = None
    hybrid: HybridData | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Dataset:
    dataset_id: str
    part_id: str
    supplier_id: str
    data_year: int
    variant: Variant
    reference_period_end: date | None = None
    versions: tuple[DatasetVersion, ...]
    revocations: tuple[datetime, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class AdditionalComponent:
    component_id: str
    kind: AdditionalKind
    value: Decimal
    gwp: GwpBasis = GwpBasis.UNKNOWN
    data_year: int
    reference_period_start: date | None = None
    reference_period_end: date | None = None
    primary: bool = False
    dqr: Dqr | None = None
    source: tuple[str, str] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Product:
    product_id: str
    root_bom_id: str
    country: str | None = None
    additional: tuple[AdditionalComponent, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class RunParameters:
    run_year: int
    cutoff: datetime
    cutoff_date: date
    default_country: str
    hotspot_n: int = 5
    top_supplier_n: int = 20


@dataclass(frozen=True, slots=True, kw_only=True)
class MasterData:
    parts: tuple[Part, ...]
    suppliers: tuple[Supplier, ...]
    datasets: tuple[Dataset, ...]
    factor_set: FactorSet | None
    factors: tuple[Factor, ...]
    evidence: tuple[EvidenceCheck, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductRunInput:
    product: Product
    boms: tuple[Bom, ...]
    master: MasterData


@dataclass(frozen=True, slots=True, kw_only=True)
class Purchase:
    part_id: str
    quantity: Decimal
    value_eur: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class Scope3RunInput:
    purchases: tuple[Purchase, ...]
    procurement_total_eur: Decimal | None
    master: MasterData


@dataclass(frozen=True, slots=True, kw_only=True)
class FactorChoice:
    factor_id: str
    includes_processing: bool
    version: FactorVersion
    step: int
    geographical: int
    technological: int
    codes: tuple[Code, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Component:
    kind: ComponentType
    emissions: Decimal
    pds: Decimal
    pds_sites: Decimal
    dqr: Dqr
    gwp: GwpBasis
    key: str
    factor: FactorChoice | None = None
    unrated: bool = False
    fallback: bool = False
    mass: Decimal | None = None
    line_no: int | None = None
    country: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DetailCode:
    code: Code
    dataset_id: str | None
    line_no: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Unusable:
    """A candidate dataset that cannot be used; `reasons` are the unconfirmed 05 2.6.3 points."""

    code: Code
    dataset_id: str
    line_no: int | None
    reasons: tuple[DetailCode, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Position:
    path: tuple[int, ...]
    part_id: str
    quantity: Decimal | None
    mass: Decimal | None
    origin: Origin
    boundary: Boundary | None
    main: Code
    codes: tuple[Code, ...]
    rejected: tuple[tuple[str, Code], ...] = ()
    unusable: tuple[Unusable, ...] = ()
    components: tuple[Component, ...] = ()
    emissions: Decimal
    site_emissions: Decimal
    compare_value: Decimal | None = None
    average: Decimal | None = None
    material_average: Decimal | None = None
    dataset: tuple[str, int] | None = None
    dataset_year: int | None = None
    variant: Variant | None = None
    supplier_id: str | None = None
    site: SiteBlock | None = None
    input_lines: tuple[int, int] = (0, 0)
    supplier_exempted_percent: Decimal | None = None
    double_parts: tuple[str, ...] = ()
    processing_gap: Decimal
    processing_uncovered: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class AdditionalResult:
    component: AdditionalComponent
    emissions: Decimal
    pds: Decimal
    dqr: Dqr


@dataclass(frozen=True, slots=True, kw_only=True)
class HotspotGroup:
    key: str
    emissions: Decimal
    share: Decimal | None
    cum: Decimal | None
    pareto80: bool | None
    boundaries: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Hotspots:
    position: tuple[HotspotGroup, ...]
    part: tuple[HotspotGroup, ...]
    supplier: tuple[HotspotGroup, ...]
    material: tuple[HotspotGroup, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Indicators:
    pcf: Decimal
    label: str
    uses_average_positions: bool
    secondary_sources: tuple[tuple[str, str], ...]
    pcf_supplier_pcf: Decimal
    pcf_supplier_site: Decimal
    pcf_supplier_inputs: Decimal
    pcf_estimated: Decimal
    pcf_line_fallback: Decimal
    pcf_additional: Decimal
    sd_share: Decimal | None
    share_pcf: Decimal | None
    share_site: Decimal | None
    share_inputs: Decimal | None
    est_share: Decimal | None
    add_share: Decimal | None
    pds: Decimal | None
    pds_sites: Decimal | None
    dqr: tuple[Decimal, Decimal, Decimal] | None
    dqr_unrated_share: Decimal | None
    gwp_unknown_emissions: Decimal
    gwp_unknown_share: Decimal | None
    ipcc_bases: tuple[GwpBasis, ...]
    supplier_exempted_emissions: Decimal | None
    supplier_exempted_share: Decimal | None
    processing_gap_emissions: Decimal
    processing_gap_share: Decimal | None
    processing_uncovered_emissions: Decimal
    processing_uncovered_share: Decimal | None
    input_lines_total: int
    input_lines_prefill_unchanged: int
    coverage_positions: Decimal
    coverage_mass: Decimal | None
    product_mass: Decimal | None
    compare_value: Decimal
    site_value: Decimal
    delta: Decimal
    delta_pcf: Decimal
    delta_hybrid: Decimal
    delta_rel: Decimal | None
    undefined: tuple[Code, ...]
    hotspots: Hotspots

    @property
    def uses_secondary_factors(self) -> bool:
        """05 I-25: true exactly when a secondary source is listed (read by P09)."""
        return bool(self.secondary_sources)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductResult:
    status: Status
    abort_code: Code | None = None
    abort_path: str | None = None
    positions: tuple[Position, ...] = ()
    additional: tuple[AdditionalResult, ...] = ()
    failed_additional: tuple[tuple[str, Code], ...] = ()
    indicators: Indicators | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RunFailure:
    code: Code
    checkpoint: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SupplierRank:
    supplier_id: str
    value_eur: Decimal
    share: Decimal
    cum: Decimal
    data_status: str
    parts_total: int
    parts_supplier_data: int
    value_covered: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class Scope3Result:
    rows: tuple[tuple[Purchase, Position], ...]
    emissions_kg: Decimal
    sd_share: Decimal | None
    share_pcf: Decimal | None
    share_site: Decimal | None
    share_inputs: Decimal | None
    est_share: Decimal | None
    subset_coverage_parts: Decimal | None
    subset_coverage_value: Decimal | None
    subset_complete: bool | None
    secondary_sources: tuple[tuple[str, str], ...]
    data_years: tuple[int, int] | None
    data_years_unknown: bool
    older_data_share: Decimal | None
    pds: Decimal | None
    pds_sites: Decimal | None
    dqr: tuple[Decimal, Decimal, Decimal] | None
    ipcc_bases: tuple[GwpBasis, ...]
    gwp_unknown_share: Decimal | None
    warning_counts: tuple[tuple[Code, int], ...]
    input_lines_total: int
    input_lines_prefill_unchanged: int
    customer_supplied_double_kg: Decimal
    uncaptured_eur: Decimal
    uncaptured_by_code: tuple[tuple[Code, int, Decimal], ...]
    uncaptured_parts: tuple[tuple[str, Code, Decimal], ...]
    value_total: Decimal
    suppliers: tuple[SupplierRank, ...]
    unranked: tuple[str, ...]
    value_share_supplier_data: Decimal | None
    top_n_value_share: Decimal | None
    top_n_complete: int
    procurement_coverage: Decimal | None
    value_share_supplier_data_total: Decimal | None
    top_n_value_share_total: Decimal | None
    undefined: tuple[Code, ...]
