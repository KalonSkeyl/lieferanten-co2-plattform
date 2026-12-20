"""Builders and shared data of 05 14 without the engine (read by test_bom, test_selection, cases).

Common data (05 14): B = 2025, cutoff 2026-12-11T00:00:00Z, default_country DE, suppliers in DE,
dataset versions recorded and approved 2026-03-01, factors recorded 2026-01-01, valid from 2020.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from co2platform.calc.types import (
    AdditionalComponent,
    AdditionalKind,
    Bom,
    BomPosition,
    Dataset,
    DatasetVersion,
    Dqr,
    EvidenceCheck,
    EvidenceResult,
    Factor,
    FactorEntry,
    FactorSet,
    FactorVersion,
    GwpBasis,
    HybridData,
    InputLine,
    LineKind,
    MasterData,
    Part,
    PartType,
    Product,
    ProductRunInput,
    RunParameters,
    Scope1Basis,
    SiteBlock,
    Supplier,
    SupplierPcf,
    Variant,
)

# fmt: off
# Data module: one line per call; ruff format would split each call into one line per argument
# (Plan P04 D9).
AR5, AR6, UNKNOWN = GwpBasis.AR5, GwpBasis.AR6, GwpBasis.UNKNOWN
CONFIRMED = Scope1Basis.OWN_DATA_CONFIRMED
RER = ("AT", "BE", "CZ", "DE", "ES", "FR", "IT", "NL", "PL")
STEEL, ALU, CU, PP = "steel_unalloyed", "aluminium_primary", "copper_primary", "plastic_pp"
PROBAS = "ProBas"


def utc(y: int, m: int, d: int, h: int = 0) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


CUT = utc(2026, 12, 11)
REL = utc(2026, 3, 1)
MICRO = timedelta(microseconds=1)
FACTOR_RECORDED = utc(2026, 1, 1)


def fv(fid: str, value: str, region: str, year: int, gwp: GwpBasis, source: tuple[str, str],
       proc: bool = False) -> Factor:
    """One factor with one version (fv() of the reference cases): KGM, technological 3."""
    version = FactorVersion(
        version=1, recorded_at=FACTOR_RECORDED, value=D(value), unit="KGM", region=region,
        reference_year=year, technological=3, gwp=gwp, valid_from=date(2020, 1, 1),
        source_name=source[0], source_version=source[1])
    return Factor(factor_id=fid, includes_processing=proc, versions=(version,))


FACTORS = {f.factor_id: f for f in (
    fv("F-REF-STEEL", "2.0", "GLO", 2025, AR6, ("Referenz-Faktorsatz Exposé", "1")),
    fv("F-REF-ALU", "10", "GLO", 2025, AR6, ("Referenz-Faktorsatz Exposé", "1")),
    fv("F-STEEL-DE", "1.65", "DE", 2020, UNKNOWN, (PROBAS, "Metall/Stahl-Blech-DE-2020")),
    fv("F-ALU-DE", "11.6", "DE", 2020, UNKNOWN, (PROBAS, "Metall/Aluminium-DE-2020")),
    fv("F-CU-DE", "4.9", "DE", 2020, UNKNOWN, (PROBAS, "Metall/Kupfer-DE-primär-2020")),
    fv("F-PP-GB", "2.575", "GB", 2026, AR5, ("DESNZ GHG conversion factors", "2026"), proc=True),
    fv("F-R7", "2.000001", "GLO", 2025, AR6, ("Testfaktorsatz R7", "1")),
    fv("F-R7B", "1000", "GLO", 2025, AR6, ("Testfaktorsatz R7", "1")),
    fv("F-STEEL-PROC-T", "2.40", "DE", 2020, UNKNOWN, ("Testfaktorsatz Verarbeitung", "1"), True),
)}


def factor_set(set_id: str, version: int, *entries: tuple[str, str]) -> FactorSet:
    rows = tuple(FactorEntry(factor_id=f, activity_key=k, region=FACTORS[f].versions[0].region)
                 for f, k in entries)
    return FactorSet(factor_set_id=set_id, version=version, published=True, entries=rows,
                     rer_members=RER)


REF = factor_set("REF-EXPOSE", 1, ("F-REF-STEEL", STEEL), ("F-REF-ALU", ALU))
T26 = factor_set("TEST-2026", 2, ("F-STEEL-DE", STEEL), ("F-ALU-DE", ALU), ("F-CU-DE", CU),
                 ("F-PP-GB", PP))
TR7 = factor_set("TEST-R7", 1, ("F-R7", "test_r7"), ("F-R7B", "test_r7b"))
T16 = factor_set("TEST-R16", 1, ("F-STEEL-DE", STEEL), ("F-STEEL-PROC-T", STEEL))
EVIDENCE = tuple(EvidenceCheck(evidence_id=e, checked_at=REL, result=EvidenceResult.ACCEPTED)
                 for e in ("NW-0101", "NW-0099"))


def part(pid: str, *, unit: str = "H87", w: str | None = None, mat: str | None = None,
         s: str | None = None, bom: str | None = None,
         history: tuple[tuple[datetime, str], ...] = (), cs: tuple[str, ...] = ()) -> Part:
    kind = PartType.ASSEMBLY if bom else PartType.PURCHASED
    weight = D(w) if w is not None else None
    return Part(part_id=pid, part_type=kind, base_unit=unit, kg_per_base_unit=weight,
                material=mat, supplier_id=s, bom_id=bom, unit_history=history,
                customer_supplied_parts=cs)


def bom(bom_id: str, base: str, *rows: tuple[int, str, str, str]) -> Bom:
    positions = tuple(BomPosition(pos_no=n, part_id=p, quantity=D(q), unit=u)
                      for n, p, q, u in rows)
    return Bom(bom_id=bom_id, base_quantity=D(base), positions=positions)


def with_rows(b: Bom, *rows: tuple[int, str, str, str]) -> Bom:
    return replace(b, positions=(*b.positions, *bom(b.bom_id, "1", *rows).positions))


def dqr(t: int, g: int, r: int) -> Dqr:
    return Dqr(technological=t, geographical=g, temporal=r)


def pcf_version(pcf: str, *, declared: str = "KGM", unit: str = "H87", pds: str | None = None,
                grades: Dqr | None = None, gwp: GwpBasis = AR6, v: int = 1,
                rec: datetime = REL, rel: datetime | None = REL,
                included: bool = False) -> DatasetVersion:
    data = SupplierPcf(declared_unit=declared, pcf=D(pcf), pds=D(pds) if pds else None,
                       dqr=grades, gwp=gwp, customer_supplied_included=included)
    return DatasetVersion(version=v, recorded_at=rec, approved_at=rel, unit=unit, pcf=data)


def site(year: int, s1: str, *, basis: Scope1Basis = Scope1Basis.UNCONFIRMED,
         evidence: str | None = None, coverage: str = "0", market: str = "0", rest: str = "0",
         gwp: GwpBasis = AR6, country: str = "DE") -> SiteBlock:
    return SiteBlock(data_year=year, reference_period_end=date(year, 12, 31), country=country,
                     scope1=D(s1), scope1_basis=basis, scope1_evidence_id=evidence,
                     coverage_percent=D(coverage), s2_market=D(market), s2_rest=D(rest), gwp=gwp)


def mat_line(key: str, mass: str, cs: bool = False) -> InputLine:
    return InputLine(kind=LineKind.MATERIAL, material_key=key, mass_kg=D(mass),
                     customer_supplied=cs)


def comp_line(pieces: str, *, key: str | None = None, kg: str | None = None,
              upstream: str | None = None, pds: str | None = None, grades: Dqr | None = None,
              gwp: GwpBasis = UNKNOWN) -> InputLine:
    return InputLine(kind=LineKind.COMPONENT, pieces=D(pieces), material_key=key,
                     mass_kg_per_piece=D(kg) if kg else None,
                     upstream_pcf=D(upstream) if upstream else None,
                     upstream_pds=D(pds) if pds else None, upstream_dqr=grades, gwp=gwp)


def hybrid_version(lines: tuple[InputLine, ...], block: SiteBlock | None = None,
                   unit: str = "H87") -> DatasetVersion:
    data = HybridData(trading_goods_confirmed=block is None, site=block, lines=lines)
    return DatasetVersion(version=1, recorded_at=REL, approved_at=REL, unit=unit, hybrid=data)


def dataset(ds_id: str, part_id: str, supplier: str, year: int, *versions: DatasetVersion,
            end: date | None = None, revocations: tuple[datetime, ...] = ()) -> Dataset:
    variant = Variant.HYBRID if versions[0].hybrid else Variant.SUPPLIER_SPECIFIC
    return Dataset(dataset_id=ds_id, part_id=part_id, supplier_id=supplier, data_year=year,
                   variant=variant, reference_period_end=end, versions=versions,
                   revocations=revocations)


def suppliers(*ids: str, producer: bool = False) -> tuple[Supplier, ...]:
    return tuple(Supplier(supplier_id=i, country="DE", is_material_producer=producer)
                 for i in ids)


def manual(cid: str, value: str, year: int, *, end: date | None = None,
           kind: AdditionalKind = AdditionalKind.OWN_MANUFACTURING,
           source: tuple[str, str] | None = None) -> AdditionalComponent:
    return AdditionalComponent(component_id=cid, kind=kind, value=D(value), gwp=AR6,
                               data_year=year, reference_period_end=end, source=source)


def master(fs: FactorSet | None, parts: tuple[Part, ...], datasets: tuple[Dataset, ...] = (),
           sups: tuple[Supplier, ...] = (), factors: tuple[Factor, ...] | None = None,
           evidence: tuple[EvidenceCheck, ...] = EVIDENCE) -> MasterData:
    known = tuple(FACTORS.values()) if factors is None else factors
    return MasterData(parts=parts, suppliers=sups, datasets=datasets, factor_set=fs,
                      factors=known, evidence=evidence)


def params(cutoff: datetime = CUT, hotspot_n: int = 5) -> RunParameters:
    """For the cutoffs of 05 14 the business date in Europe/Berlin equals the UTC date."""
    return RunParameters(run_year=2025, cutoff=cutoff, cutoff_date=cutoff.date(),
                         default_country="DE", hotspot_n=hotspot_n)


def product(root: str, boms: tuple[Bom, ...], data: MasterData,
            adds: tuple[AdditionalComponent, ...] = ()) -> ProductRunInput:
    head = Product(product_id=root, root_bom_id=root, additional=adds)
    return ProductRunInput(product=head, boms=boms, master=data)


# R2 (05 14): DS-0001, 1.2 kg CO2e/kg, PDS 60, DQR (2, 2, 1)
DS0001 = dataset("DS-0001", "T-ROHLING-ST", "S-STAHL", 2025,
                 pcf_version("1.2", pds="60", grades=dqr(2, 2, 1)))


def ds0001_revoked(*revoked: datetime) -> Dataset:
    """R2-R, R2-W: v2 1.25 approved 2026-06-01; v3 recorded 2026-10-01, approved 2026-10-15."""
    v2 = pcf_version("1.25", pds="60", grades=dqr(2, 2, 1), v=2, rec=utc(2026, 6, 1),
                     rel=utc(2026, 6, 1))
    v3 = pcf_version("1.2", pds="60", grades=dqr(2, 2, 1), v=3, rec=utc(2026, 10, 1),
                     rel=utc(2026, 10, 15))
    return replace(DS0001, versions=(*DS0001.versions, v2, v3), revocations=revoked)


# R4 (05 14): structure only; datasets and runs in cases.py
PARTS4 = (part("BG-MT", bom="BG-MT"), part("BG-LS", bom="BG-LS"),
          part("T-PROFIL", unit="MTR", w="3.5", mat=STEEL, s="S-1"),
          part("T-SCHRAUBE", w="0.025", mat=STEEL, s="S-3"),
          part("T-KABEL", unit="MTR", w="0.12", mat=CU, s="S-2"),
          part("T-SCHLAUCH", unit="MTR", w="0.05", mat=PP, s="S-2"),
          part("T-BLECH", unit="MTK", w="7.85", mat=STEEL, s="S-1"),
          part("T-GRANULAT", unit="KGM", mat=PP, s="S-4"))
ROOT4 = bom("P-200", "1", (10, "BG-MT", "1", "H87"), (20, "BG-LS", "2", "H87"),
            (30, "T-BLECH", "0.5", "MTK"), (40, "T-GRANULAT", "0.4", "KGM"),
            (50, "T-SCHRAUBE", "6", "H87"))
MT = bom("BG-MT", "1", (10, "T-PROFIL", "1.2", "MTR"), (20, "T-SCHRAUBE", "4", "H87"))
LS = bom("BG-LS", "10", (10, "T-KABEL", "15", "MTR"), (20, "T-SCHLAUCH", "8", "MTR"))


# R7 (05 14): structures of R7-U, R7-D and R7-P
PARTS7U = (part("A1", bom="A1"), part("A2", bom="A2"), part("A3", bom="A3"), part("A1D", bom="A1D"),
           part("T-R7D", w="1", mat="test_r7b"))
BOMS7U = (bom("P-710", "1000", (10, "A1", "1", "H87")), bom("A1", "1000", (10, "A2", "1", "H87")),
          bom("A2", "1000", (10, "A3", "1", "H87")), bom("A3", "1000", (10, "T-R7D", "1", "H87")),
          bom("P-720", "3", (10, "A1D", "1", "H87")), bom("A1D", "1", (10, "T-R7D", "3", "H87")))
R7P_QTY = ("1.504064", "1.995518", "1.974712", "1.664818", "1.207397", "1.569624",
           "1.904466", "1.697198")
R7P_BASE = ("1504.064", "1904.466", "1664.818", "3.139248", "1.207397", "1.995518",
            "1.697198", "1.974712")
R7P_NAMES = ("P-730", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "T-R7P")


def boms7p() -> tuple[tuple[Bom, ...], tuple[Part, ...]]:
    """R7-P: eight levels, path product 1E-9 exactly (05 14 R7-P)."""
    boms = tuple(bom(R7P_NAMES[i], R7P_BASE[i], (10, R7P_NAMES[i + 1], R7P_QTY[i], "H87"))
                 for i in range(8))
    parts = (*(part(n, bom=n) for n in R7P_NAMES[1:8]), part("T-R7P", w="1", mat="test_r7b"))
    return boms, parts
# fmt: on
