"""Inputs of the reference cases of 05 14; data as in Research/Skripte/rev05h-referenz-2.7."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D

from co2platform.calc.bom import resolve
from co2platform.calc.formulas import Context, context, leaf_position, own_periods
from co2platform.calc.types import (
    AdditionalComponent,
    Bom,
    Dataset,
    EvidenceCheck,
    EvidenceResult,
    Factor,
    InputLine,
    Part,
    Position,
    ProductRunInput,
    RunParameters,
    SiteBlock,
    Supplier,
)
from tests.calc.builders import (
    ALU,
    AR6,
    BOMS7U,
    CONFIRMED,
    CU,
    CUT,
    DS0001,
    EVIDENCE,
    FACTORS,
    LS,
    MICRO,
    MT,
    PARTS4,
    PARTS7U,
    PP,
    REF,
    REL,
    ROOT4,
    STEEL,
    T16,
    T26,
    TR7,
    UNKNOWN,
    bom,
    boms7p,
    comp_line,
    dataset,
    dqr,
    ds0001_revoked,
    hybrid_version,
    manual,
    master,
    mat_line,
    params,
    part,
    pcf_version,
    product,
    site,
    suppliers,
    utc,
    with_rows,
)

# fmt: off
# Data module: one line per case and per row (Plan P04 D9).
Case = tuple[ProductRunInput, RunParameters]


def case(inputs: ProductRunInput, prm: RunParameters | None = None) -> Case:
    return (inputs, prm or params())


def run_context(inputs: ProductRunInput, prm: RunParameters) -> Context:
    """Run state of a product without the engine (`own_periods` gives e_P and s_P)."""
    master, prod = inputs.master, inputs.product
    assert master.factor_set is not None
    pcf_end, pcf_start = own_periods(prod, prm)
    return context(master, master.factor_set, prm, pcf_end=pcf_end, pcf_start=pcf_start)


def positions_of(inputs: ProductRunInput, prm: RunParameters) -> tuple[Position, ...]:
    """Positions of a product without the engine: resolution, run state, `leaf_position`."""
    ctx = run_context(inputs, prm)
    leaves = resolve(inputs.product.root_bom_id, {b.bom_id: b for b in inputs.boms}, ctx.parts)
    assert isinstance(leaves, tuple), leaves
    in_bom = frozenset(leaf.part_id for leaf in leaves)
    country = inputs.product.country
    return tuple(
        leaf_position(ctx, leaf, product_country=country, scope_parts=in_bom) for leaf in leaves
    )


# R1, R2 (05 14): T-ROHLING-ST 10 kg steel, T-DECKEL-AL 2 kg aluminium, REF-EXPOSE v1
PARTS12 = (part("T-ROHLING-ST", w="10", mat=STEEL, s="S-STAHL"),
           part("T-DECKEL-AL", w="2", mat=ALU, s="S-ALU"))
BOMS12 = (bom("PG-4711", "1", (10, "T-ROHLING-ST", "1", "H87"), (20, "T-DECKEL-AL", "1", "H87")),)
SUP12 = suppliers("S-STAHL", "S-ALU")
Z_OWN = manual("Z-OWN", "3.0", 2025, source=("Energiebericht Werk 2025 (Testwert)", "1"))
DS0003 = dataset("DS-0003", "T-DECKEL-AL", "S-ALU", 2025,
                 hybrid_version((comp_line("1", key=ALU, kg="2.5"),)))


def r12(*datasets: Dataset, parts: tuple[Part, ...] = PARTS12,
        sups: tuple[Supplier, ...] = SUP12, factors: tuple[Factor, ...] | None = None,
        adds: tuple[AdditionalComponent, ...] = (),
        boms: tuple[Bom, ...] = BOMS12) -> ProductRunInput:
    return product("PG-4711", boms, master(REF, parts, datasets, sups, factors), adds)


def late_steel() -> tuple[Factor, ...]:
    """R1-F: the only version of F-REF-STEEL is recorded 2027-01-01, after the cutoff."""
    steel = FACTORS["F-REF-STEEL"]
    late = replace(steel, versions=(replace(steel.versions[0], recorded_at=utc(2027, 1, 1)),))
    return tuple(late if f is steel else f for f in FACTORS.values())


# R3 (05 14): T-WELLE x2 via hybrid DS-0101, T-LDECKEL by average, own manufacturing 3.2 kg
PARTS3 = (part("T-WELLE", w="4.0", mat=STEEL, s="S-B"),
          part("T-LDECKEL", w="0.5", mat=ALU, s="S-C"))
BOMS3 = (bom("P-100", "1", (10, "T-WELLE", "2", "H87"), (20, "T-LDECKEL", "1", "H87")),)
Z_FERT = manual("Z-FERT", "3.2", 2025, source=("Testquelle Fertigung R3", "1"))
LINES0101 = (mat_line(STEEL, "4.2"), mat_line(CU, "0.3"))
SITE0101 = site(2025, "0.8", basis=CONFIRMED, evidence="NW-0101", coverage="100", market="0.3")
DS0101 = dataset("DS-0101", "T-WELLE", "S-B", 2025, hybrid_version(LINES0101, SITE0101))
SITE0099 = site(2024, "0.9", basis=CONFIRMED, evidence="NW-0099", rest="1.6")
DS0099 = dataset("DS-0099", "T-WELLE", "S-B", 2024,
                 hybrid_version((mat_line(STEEL, "4.2"),), SITE0099))
SITE0099_Y = replace(SITE0099, data_year=2025, reference_period_end=date(2025, 12, 31))
DS0099_Y = replace(DS0099, versions=(hybrid_version((mat_line(STEEL, "4.2"),), SITE0099_Y),))
SITE0101_L = replace(SITE0101, coverage_percent=D(0), s2_market=D(0), s2_rest=D("1.5"))
DS0101_L = replace(DS0101, versions=(hybrid_version(LINES0101, SITE0101_L),))
REJECTED_LATER = (*EVIDENCE, EvidenceCheck(evidence_id="NW-0101", checked_at=utc(2026, 11, 1),
                                           result=EvidenceResult.REJECTED))


def r3(*datasets: Dataset, producer: bool = False, cutoff: datetime = CUT,
       evidence: tuple[EvidenceCheck, ...] = EVIDENCE) -> Case:
    sups = suppliers("S-B", "S-C", producer=producer)
    data = master(T26, PARTS3, datasets, sups, evidence=evidence)
    return case(product("P-100", BOMS3, data, (Z_FERT,)), params(cutoff))


# R4 (05 14): two assemblies, units MTR, MTK, KGM; DS-0201 per piece without DQR
DS0201 = dataset("DS-0201", "T-SCHRAUBE", "S-3", 2024,
                 pcf_version("0.05", declared="H87", gwp=UNKNOWN))
DATA4 = master(T26, PARTS4, (DS0201,), suppliers("S-1", "S-2", "S-3", "S-4"))


def r4(root: Bom = ROOT4, mt: Bom = MT, ls: Bom = LS) -> ProductRunInput:
    return product("P-200", (root, mt, ls), DATA4)


# R5 (05 14): no weight, no factor, expired and not approved datasets, hybrid per unit
PARTS5 = (part("T-HALTER", mat=STEEL, s="S-5"),
          part("T-OEL", unit="LTR", w="0.87", mat="hydraulic_oil"),
          part("T-FLANSCH", w="3.0", mat=STEEL, s="S-6"),
          part("T-BUCHSE", w="0.2", mat=STEEL, s="S-7"))
BOMS5 = (bom("P-300", "1", (10, "T-HALTER", "2", "H87"), (20, "T-OEL", "1.5", "LTR"),
             (30, "T-FLANSCH", "1", "H87"), (40, "T-BUCHSE", "4", "H87")),)
DS5 = (dataset("DS-0301", "T-HALTER", "S-5", 2025,
               pcf_version("2.0", declared="H87", pds="0", rel=None)),
       dataset("DS-0302", "T-FLANSCH", "S-6", 2021, pcf_version("4.1", declared="H87", pds="0")),
       dataset("DS-0303", "T-BUCHSE", "S-7", 2025,
               hybrid_version((mat_line(STEEL, "0.25"),),
                              site(2025, "0.1", rest="0.2", gwp=UNKNOWN))))


def r5(parts: tuple[Part, ...] = PARTS5) -> Case:
    return case(product("P-300", BOMS5, master(T26, parts, DS5, suppliers("S-5", "S-6", "S-7"))))


# R7 (05 14): rounding of q and E, underflow, scale 9, eight levels
DS0701 = dataset("DS-0701", "T-R3", "S-1", 2025,
                 pcf_version("1.000001", declared="H87", pds="100", grades=dqr(2, 2, 1)))
def r7() -> Case:
    parts = (part("T-R1", w="0.5", mat="test_r7"), part("T-R3", w="0.5", mat="test_r7", s="S-1"))
    root = bom("P-700", "1", (10, "T-R1", "1", "H87"), (20, "T-R1", "1", "H87"),
               (30, "T-R3", "1", "H87"))
    return case(product("P-700", (root,), master(TR7, parts, (DS0701,), suppliers("S-1"))))


def r7p() -> Case:
    boms, parts = boms7p()
    return case(product("P-730", boms, master(TR7, parts)))


# R10 (05 14): trading goods, component lines with upstream PCF and two line fallbacks
L10 = (comp_line("1", upstream="1.35", pds="40", grades=dqr(2, 3, 1), gwp=AR6),
       comp_line("2", key=PP, kg="0.02"), comp_line("1", key=CU, kg="0.15"))


def r10(lines: tuple[InputLine, ...] = L10, block: SiteBlock | None = None) -> Case:
    ds = dataset("DS-1001", "T-SCHUETZ", "S-HANDEL", 2025, hybrid_version(lines, block))
    parts = (part("T-SCHUETZ", w="0.4", mat=CU, s="S-HANDEL"),)
    root = bom("P-1000", "1", (10, "T-SCHUETZ", "1", "H87"))
    return case(product("P-1000", (root,), master(T26, parts, (ds,), suppliers("S-HANDEL"))))


# R12 (05 14): validity rule on T-ACHSE 3 kg, PCF 6.0 per piece
PARTS12V = (part("T-ACHSE", w="3.0", mat=STEEL, s="S-H"),)
MARCH31 = date(2026, 3, 31)


def achse(ds_id: str, year: int, pcf: str = "6.0", end: date | None = None) -> Dataset:
    version = pcf_version(pcf, declared="H87", pds="30", grades=dqr(2, 2, 1))
    return dataset(ds_id, "T-ACHSE", "S-H", year, version, end=end)


def r12v(*datasets: Dataset, cutoff: datetime = CUT) -> Case:
    root = bom("P-1200", "1", (10, "T-ACHSE", "1", "H87"))
    data = master(T26, PARTS12V, datasets, suppliers("S-H"))
    return case(product("P-1200", (root,), data), params(cutoff))


# R14 (05 14): base unit MTR until 2026-01-14, then H87; three candidates
H14 = ((utc(2000, 1, 1), "MTR"), (utc(2026, 1, 15), "H87"))
DS1401 = dataset("DS-1401", "T-STUETZE", "S-K", 2025,
                 pcf_version("1.1", pds="50", grades=dqr(2, 2, 1)))
DS1402 = dataset("DS-1402", "T-STUETZE", "S-K", 2025, hybrid_version(
    (mat_line(STEEL, "2.6"),), site(2025, "0.3", basis=CONFIRMED, rest="0.2")))


def r14(*datasets: Dataset, w: str | None = None) -> Case:
    parts = (part("T-STUETZE", w=w, mat=STEEL, s="S-K", history=H14),)
    root = bom("P-1400", "1", (10, "T-STUETZE", "1", "H87"))
    return case(product("P-1400", (root,), master(T26, parts, datasets, suppliers("S-K"))))


def ds1403(pcf: str, declared: str) -> Dataset:
    version = pcf_version(pcf, declared=declared, unit="MTR", pds="50", grades=dqr(2, 2, 1),
                          rec=utc(2025, 11, 1))
    return dataset("DS-1403", "T-STUETZE", "S-K", 2024, version)


# R15 (05 14): T-GEH contains the customer-supplied sheet T-BLECH15; no confirmations (D3)
PARTS15 = (part("T-GEH", w="5.0", mat=STEEL, s="S-X", cs=("T-BLECH15",)),
           part("T-BLECH15", w="4.0", mat=STEEL, s="S-Y"))
DS1501U = dataset("DS-1501", "T-GEH", "S-X", 2025, hybrid_version(
    (mat_line(STEEL, "4.0", cs=True), mat_line(STEEL, "1.2")), site(2025, "0.5", rest="0.3")))
DS1501AU = dataset("DS-1501", "T-GEH", "S-X", 2025,
                   pcf_version("9.38", declared="H87", pds="0", included=True))
SUP15 = suppliers("S-X", "S-Y")


def r15(ds: Dataset, parts: tuple[Part, ...] = PARTS15,
        sups: tuple[Supplier, ...] = SUP15) -> Case:
    root = bom("P-1500", "1", (10, "T-GEH", "1", "H87"), (20, "T-BLECH15", "1", "H87"))
    return case(product("P-1500", (root,), master(T26, parts, (ds,), sups)))


# R16 (05 14): hybrid comparison with steel factors without and with processing
DS1601 = dataset("DS-1601", "T-R16", "S-R16", 2025,
                 hybrid_version((mat_line(STEEL, "1.0"),), site(2025, "0.2", rest="0.3")))


def r16(*datasets: Dataset) -> Case:
    parts = (part("T-R16", w="1.0", mat=STEEL, s="S-R16"),)
    root = bom("P-1600", "1", (10, "T-R16", "1", "H87"))
    return case(product("P-1600", (root,), master(T16, parts, datasets, suppliers("S-R16"))))


REVOKED_R = ds0001_revoked(utc(2026, 9, 1))
REVOKED_W = ds0001_revoked(utc(2026, 9, 1), utc(2026, 11, 1))
PRODUCT_INPUTS: dict[str, Callable[[], Case]] = {
    "R1": lambda: case(r12()),
    "R1-F": lambda: case(r12(factors=late_steel())),
    "R1-U": lambda: case(r12(boms=(with_rows(BOMS12[0], (30, "T-UNBEKANNT", "1", "H87")),))),
    "R2": lambda: case(r12(DS0001)),
    "R2-R 08-31": lambda: case(r12(REVOKED_R), params(utc(2026, 8, 31))),
    "R2-R 09-15": lambda: case(r12(REVOKED_R), params(utc(2026, 9, 15))),
    "R2-R 12-11": lambda: case(r12(REVOKED_R)),
    "R2-W1": lambda: case(r12(REVOKED_W), params(utc(2026, 9, 15))),
    "R2-W2": lambda: case(r12(REVOKED_W), params(utc(2026, 10, 20))),
    "R2-W3": lambda: case(r12(REVOKED_W)),
    "R2-Q": lambda: case(r12(replace(DS0001, revocations=(REL,)))),
    "R2-Q +1us": lambda: case(r12(replace(DS0001, revocations=(REL + MICRO,)))),
    "R2-Q -1us": lambda: case(r12(replace(DS0001, revocations=(REL - MICRO,)))),
    "R2-S": lambda: case(r12(DS0001, sups=suppliers("S-STAHL", "S-STAHL2", "S-ALU"),
                            parts=(replace(PARTS12[0], supplier_id="S-STAHL2"), PARTS12[1]))),
    "R2-C": lambda: case(r12(replace(DS0001, versions=(*DS0001.versions, pcf_version(
        "1.5", pds="60", grades=dqr(2, 2, 1), v=2, rec=utc(2026, 6, 1), rel=None))))),
    "R2-A": lambda: case(r12(DS0001, dataset("DS-0002", "T-DECKEL-AL", "S-ALU", 2025,
                                            pcf_version("0", declared="H87", rel=None)))),
    "R2-E": lambda: case(r12(DS0001, adds=(Z_OWN,))),
    "R2-H": lambda: case(r12(DS0001, DS0003)),
    "R3": lambda: r3(DS0101),
    "R3-L": lambda: r3(DS0101_L),
    "R3-Y": lambda: r3(DS0101, DS0099_Y),
    "R3-N": lambda: r3(DS0101, evidence=REJECTED_LATER),
    "R3-N 10-31": lambda: r3(DS0101, evidence=REJECTED_LATER, cutoff=utc(2026, 10, 31)),
    "R3-E": lambda: r3(DS0101, DS0099),
    "R3-M": lambda: r3(DS0101, producer=True),
    "R4": lambda: case(r4()),
    "R4-W": lambda: case(r4(root=replace(ROOT4, base_quantity=D(2)))),
    "R4-L": lambda: case(r4(ls=replace(LS, positions=()))),
    "R5": lambda: r5(),
    "R5-M": lambda: r5((replace(PARTS5[0], material=None), *PARTS5[1:])),
    "R7": r7,
    "R7-U": lambda: case(product("P-710", BOMS7U, master(TR7, PARTS7U))),
    "R7-D": lambda: case(product("P-720", BOMS7U, master(TR7, PARTS7U))),
    "R7-P": r7p,
    "R10": lambda: r10(),
    "R10-G": lambda: r10((*L10[:2], comp_line("1"))),
    "R10-F": lambda: r10((*L10[:2], comp_line("1", key="brass", kg="0.15"))),
    "R10-S": lambda: r10(L10, site(2025, "0.05", rest="0.02", country="AT")),
    "R12": lambda: r12v(achse("DS-1201", 2022)),
    "R12 2029": lambda: r12v(achse("DS-1201", 2022), cutoff=utc(2029, 6, 30)),
    "R12-b": lambda: r12v(achse("DS-1202", 2021)),
    "R12-c": lambda: r12v(achse("DS-1203", 2026, end=MARCH31)),
    "R12-c open": lambda: r12v(achse("DS-1203", 2026)),
    "R12-d": lambda: r12v(achse("DS-1203", 2026), cutoff=utc(2027, 2, 1)),
    "R12-e1": lambda: r12v(achse("DS-1205", 2026, end=MARCH31), cutoff=utc(2026, 3, 31, 10)),
    "R12-e2": lambda: r12v(achse("DS-1205", 2026, end=MARCH31), cutoff=utc(2026, 4, 1, 8)),
    "R12-g": lambda: r12v(achse("DS-1204", 2024, pcf="5.0"), achse("DS-1203", 2026, end=MARCH31)),
    "R14": lambda: r14(DS1401, DS1402, ds1403("4.0", "MTR")),
    "R14-K": lambda: r14(ds1403("1.1", "KGM"), w="3"),
    "R14-I": lambda: r14(ds1403("4.0", "H87"), w="3"),
    "R15-U": lambda: r15(DS1501U),
    "R15-AU": lambda: r15(DS1501AU),
    "R15-S": lambda: r15(DS1501U, (replace(PARTS15[0], supplier_id="S-X2"), PARTS15[1]),
                         suppliers("S-X", "S-X2", "S-Y")),
    "R16": lambda: r16(DS1601),
    "R16-D": lambda: r16(),
}
# fmt: on
