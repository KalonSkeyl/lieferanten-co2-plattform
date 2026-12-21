"""The pure PACT functions of reporting.pact (Plan P10b T2; 05 13, 03 CT-K): one test per block,
the footprint fields, the comment blocks, the encoding and the hand-written schema check."""

from __future__ import annotations

import copy
import datetime as dt
import json
import uuid
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from co2platform.accounts.setup import CompanyData
from co2platform.erp.calc_inputs import ProductFacts
from co2platform.reporting import pact
from co2platform.runs.selectors import ExportOwn, ExportPosition, ExportResult, ExportRun
from co2platform.suppliers.calc_inputs import SiteFacts

RUN_ID = uuid.UUID("01900000-0000-7000-8000-000000000001")
EXPORT_ID = uuid.UUID("5f0c3a52-8d1e-4c7b-9a3f-2b6d1e0f4a11")
CREATED = dt.datetime(2026, 6, 30, 10, 0, 0, 123456, tzinfo=dt.UTC)
SITE = uuid.UUID("01900000-0000-7000-8000-0000000000aa")
COMPANY = CompanyData(
    configuration_id=uuid.UUID("01900000-0000-7000-8000-0000000000cc"),
    company_name="Maschinenbau Test GmbH",
    company_ids=("urn:pact:example.test:company:1",),
    company_domain="example.test",
    default_country="DE",
    secondary_sources_checked=False,
)


def position(**changes: Any) -> ExportPosition:
    base = ExportPosition(
        part_no="T-1",
        mass=Decimal(10),
        calculable=True,
        origin="secondary_average",
        codes=("EST_NO_DATASET",),
        components=({"kind": "AVERAGE", "emissions": "20", "pds": "0", "pds_sites": "0"},),
        site_year_version_id=None,
        dataset_period=None,
        material="steel_unalloyed",
    )
    return replace(base, **changes)


def result(**changes: Any) -> ExportResult:
    base = ExportResult(
        status="complete",
        pcf=Decimal("24.5"),
        pcf_estimated=Decimal(20),
        est_share=Decimal("81.6327"),
        product_mass=Decimal(10),
        pds=Decimal(0),
        pds_sites=Decimal(0),
        dqr=(Decimal(3), Decimal("1.5"), Decimal(5)),
        uses_secondary_factors=True,
        supplier_exempted_share=None,
        processing_gap_share=Decimal(0),
        processing_gap_kg=Decimal(0),
        processing_uncovered_share=Decimal("81.6327"),
        processing_uncovered_emissions=Decimal(20),
        gwp_unknown_share=Decimal(0),
        gwp_unknown_emissions=Decimal(0),
        ipcc_bases=("AR6",),
        secondary_sources=(("ProBas, Umweltbundesamt", "Stahl 2020"),),
        own=(
            ExportOwn(
                emissions=Decimal("4.5"),
                data_year=2025,
                period_start=dt.date(2025, 1, 1),
                period_end=dt.date(2025, 12, 31),
                source=("Energy bill of the plant", "2025"),
            ),
        ),
        positions=(position(),),
    )
    return replace(base, **changes)


def basis(*, run: dict[str, Any] | None = None, **changes: Any) -> pact.Basis:
    head = ExportRun(
        run_id=RUN_ID,
        run_type="product",
        status="completed",
        failure=None,
        product_id=uuid.UUID("01900000-0000-7000-8000-0000000000bb"),
        run_year=2025,
        cutoff=dt.datetime(2026, 6, 30, 8, 0, tzinfo=dt.UTC),
        result=result(),
    )
    base = pact.Basis(
        run=replace(head, **(run or {})),
        product=ProductFacts(product_no="PG 4711/ä", name_company="Pumpe", description=""),
        company=COMPANY,
        materials={"steel_unalloyed": Decimal(0)},
        sites={},
    )
    return replace(base, **changes)


def with_result(**changes: Any) -> pact.Basis:
    return basis(run={"result": result(**changes)})


def footprint(b: pact.Basis, preceding: tuple[uuid.UUID, ...] = ()) -> dict[str, Any]:
    return pact.footprint(b, export_id=EXPORT_ID, created=CREATED, preceding=preceding)


def test_a_complete_basis_has_no_block_and_its_file_passes_the_schema() -> None:
    b = basis()
    assert pact.blocks(b) == ()
    assert pact.schema_errors({"data": [footprint(b)]}) == []


def test_the_footprint_carries_the_fields_of_05_13() -> None:
    pf = footprint(basis())
    carbon = pf["pcf"]
    assert (pf["id"], pf["specVersion"], pf["status"]) == (str(EXPORT_ID), "3.0.3", "Active")
    assert pf["created"] == "2026-06-30T10:00:00Z"
    assert pf["productIds"] == ["urn:pact:example.test:supplier-id:PG%204711%2F%C3%A4"]
    assert (pf["companyName"], pf["productNameCompany"], pf["productDescription"]) == (
        "Maschinenbau Test GmbH",
        "Pumpe",
        "",
    )
    assert "precedingPfIds" not in pf
    assert pf["comment"].startswith(pact.C0)
    assert carbon["referencePeriodStart"] == "2025-01-01T00:00:00+01:00"
    assert carbon["referencePeriodEnd"] == "2026-01-01T00:00:00+01:00"
    assert carbon["pcfExcludingBiogenicUptake"] == carbon["fossilGhgEmissions"] == "24.5"
    assert (carbon["productMassPerDeclaredUnit"], carbon["fossilCarbonContent"]) == ("10", "0")
    assert (carbon["exemptedEmissionsPercent"], carbon["primaryDataShare"]) == ("5", "0")
    assert carbon["exemptedEmissionsDescription"] == (
        pact.EXEMPTED_DESCRIPTION + " " + pact.PROCESSING_DESCRIPTION
    )
    assert carbon["crossSectoralStandards"] == [pact.CROSS]
    assert carbon["ipccCharacterizationFactors"] == ["AR6"]
    assert carbon["dqi"] == {"technologicalDQR": "3", "geographicalDQR": "1.5", "temporalDQR": "5"}
    assert carbon["secondaryEmissionFactorSources"] == [
        {"name": "ProBas, Umweltbundesamt", "version": "Stahl 2020"}
    ]
    assert "allocationRulesDescription" not in carbon


def test_predecessors_are_named_oldest_first_and_a_predecessor_can_be_deprecated() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    pf = footprint(basis(), (first, second))
    old = pact.footprint(
        basis(), export_id=EXPORT_ID, created=CREATED, preceding=(), status="Deprecated"
    )
    assert pf["precedingPfIds"] == [str(first), str(second)]
    assert old["status"] == "Deprecated"
    assert pact.schema_errors({"data": [pf, old]}) == []


@pytest.mark.parametrize(
    ("changes", "code", "text"),
    [
        (
            {"run": {"run_type": "scope3", "result": None}},
            "EXP_RUN_NOT_COMPLETED",
            "Ein Scope-3-Lauf enthält keinen Produktwert. Wählen Sie einen Produktlauf.",
        ),
        (
            {"run": {"status": "running", "result": None}},
            "EXP_RUN_NOT_COMPLETED",
            "Der Lauf rechnet noch. Exportieren Sie, wenn er abgeschlossen ist.",
        ),
        (
            {"run": {"status": "failed", "failure": "RUN_TIMEOUT", "result": None}},
            "EXP_RUN_NOT_COMPLETED",
            "Der Lauf ist fehlgeschlagen (RUN_TIMEOUT).",
        ),
    ],
)
def test_a_run_that_is_not_a_completed_product_run_has_exactly_one_block(
    changes: dict[str, Any], code: str, text: str
) -> None:
    assert pact.blocks(basis(**changes)) == (pact.Block(code, text),)


def test_a_partial_product_names_the_number_of_positions() -> None:
    b = with_result(
        status="partial",
        positions=(position(), position(part_no="T-2", calculable=False, origin="not_calculable")),
    )
    assert pact.blocks(b) == (
        pact.Block(
            "EXP_PRODUCT_NOT_COMPLETE",
            "Nicht alle Positionen sind berechenbar (1 Positionen). Ein PACT-Datensatz muss das "
            "ganze Produkt abdecken.",
        ),
    )


def test_a_pcf_of_zero_is_blocked() -> None:
    assert [b.code for b in pact.blocks(with_result(pcf=Decimal(0)))] == ["EXP_PCF_ZERO"]


def test_an_unknown_mass_names_the_parts_without_weight() -> None:
    b = with_result(product_mass=None, positions=(position(), position(part_no="T-2", mass=None)))
    assert pact.blocks(b) == (
        pact.Block(
            "EXP_MASS_UNKNOWN",
            "Die Produktmasse ist unbekannt, weil für 1 Teile das Gewicht fehlt: T-2.",
        ),
    )


def test_a_product_without_own_manufacturing_is_blocked() -> None:
    assert pact.blocks(with_result(own=())) == (
        pact.Block(
            "EXP_NO_OWN_MANUFACTURING",
            "Die eigene Fertigung fehlt. Ein PACT-Datensatz muss die Emissionen bis zu Ihrem "
            "Werkstor enthalten, also auch Ihre eigene Fertigung.",
        ),
    )


def test_own_manufacturing_of_another_year_is_blocked() -> None:
    own = replace(result().own[0], data_year=2024)
    assert pact.blocks(with_result(own=(own,))) == (
        pact.Block(
            "EXP_PERIOD_NOT_B",
            "Die eigene Fertigung stammt aus dem Datenjahr 2024, nicht aus dem Bezugsjahr 2025. "
            "Ein PACT-Datensatz muss den Zeitraum 2025 abbilden.",
        ),
    )


def test_the_fixed_exempted_share_below_the_bound_is_blocked() -> None:
    b = with_result(supplier_exempted_share=Decimal("3.5"))
    assert pact.blocks(b) == (
        pact.Block(
            "EXP_EXEMPTED_BELOW_ESTIMATE",
            "Der Ausschlussanteil (feste Vorgabe der Plattform: 5 %) liegt unter der Untergrenze von "
            "5,5 %: 3,5 % von "
            "Lieferanten ausgeschlossen, 0 % fehlende Verarbeitung, vom System berechnet, und "
            "2 % geschätzte fehlende Verarbeitung. Die Plattform kennt noch keine Eingabe des "
            "Ausschlussanteils; dieses Produkt ist nicht exportierbar.",
        ),
    )


def test_without_any_known_gwp_basis_the_export_is_blocked() -> None:
    assert pact.blocks(with_result(ipcc_bases=())) == (
        pact.Block(
            "EXP_GWP_NONE_KNOWN",
            "Für keinen Beitrag ist die GWP-Basis bekannt; PACT verlangt mindestens eine.",
        ),
    )


def test_unknown_fossil_carbon_names_materials_and_parts_without_material() -> None:
    b = replace(
        with_result(positions=(position(), position(part_no="T-3", material=None))),
        materials={"steel_unalloyed": None},
    )
    assert pact.blocks(b) == (
        pact.Block(
            "EXP_FOSSIL_CARBON_UNKNOWN",
            "Für steel_unalloyed fehlt der fossile Kohlenstoffgehalt im Materialkatalog; für T-3 "
            "ist kein Werkstoff hinterlegt.",
        ),
    )


@pytest.mark.parametrize(
    ("company", "fields"),
    [
        (replace(COMPANY, company_ids=()), "company_ids"),
        (replace(COMPANY, company_ids=("4711",)), "company_ids"),
        (
            replace(COMPANY, company_name=" ", company_domain="Example"),
            "company_name, company_domain",
        ),
        (None, "company_name, company_ids, company_domain, default_country"),
    ],
)
def test_incomplete_company_data_name_the_fields(company: CompanyData | None, fields: str) -> None:
    assert pact.blocks(basis(company=company)) == (
        pact.Block(
            "EXP_CONFIG_INVALID",
            f"Unternehmensdaten unvollständig: {fields}. Ein Betreiber-Administrator ergänzt sie "
            "unter Einstellungen. Berechnen Sie das Produkt danach neu.",
        ),
    )


def test_every_applying_block_is_listed_at_once() -> None:
    b = replace(with_result(own=(), ipcc_bases=()), company=None)
    assert [block.code for block in pact.blocks(b)] == [
        "EXP_NO_OWN_MANUFACTURING",
        "EXP_GWP_NONE_KNOWN",
        "EXP_CONFIG_INVALID",
    ]


def test_the_schema_block_names_the_first_rule_and_the_run() -> None:
    block = pact.schema_invalid(["$.data[0].pcf.primaryDataShare: Decimal"], RUN_ID)
    assert block == pact.Block(
        "EXP_SCHEMA_INVALID",
        "Die erzeugte Datei entspricht nicht dem PACT-Schema ($.data[0].pcf.primaryDataShare: "
        f"Decimal). Nennen Sie dem Plattformbetrieb die Laufkennung {RUN_ID}.",
    )
    assert pact.schema_invalid([], RUN_ID) is None


def _set(path: tuple[str, ...], value: Any) -> Any:
    def change(pf: dict[str, Any]) -> None:
        target = pf
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return change


def _drop(path: tuple[str, ...]) -> Any:
    def change(pf: dict[str, Any]) -> None:
        target = pf
        for key in path[:-1]:
            target = target[key]
        del target[path[-1]]

    return change


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        (_set(("pcf", "productOrSectorSpecificRules"), []), "not used"),
        (_set(("pcf", "primaryDataShare"), 18.8595), "type string"),
        (_set(("pcf", "geographyRegionOrSubregion"), "Europe"), "at most one geography"),
        (_set(("pcf", "ipccCharacterizationFactors"), []), "minItems 1"),
        (_set(("companyIds",), ["4711"]), "Urn"),
        (_set(("pcf", "pcfExcludingBiogenicUptake"), "4.6274083E1"), "Decimal"),
        (_drop(("pcf", "dqi", "temporalDQR")), "required temporalDQR"),
        (_drop(("productNameCompany",)), "required productNameCompany"),
        (_set(("pcf", "packagingGhgEmissions"), "1"), "packaging rule"),
        (_set(("pcf", "dqi", "temporalDQR"), "6"), "range 1 to 5"),
        (_set(("pcf", "primaryDataShare"), "101"), "range 0 to 100"),
        (_set(("id",), "01900000-0000-7000-8000-000000000001"), "uuid v4"),
        (_set(("status",), "Draft"), "enum"),
        (_set(("color",), "blue"), "unknown property color"),
    ],
)
def test_the_schema_check_finds_each_injected_fault(change: Any, rule: str | None) -> None:
    pf = copy.deepcopy(footprint(basis()))
    change(pf)
    errors = pact.schema_errors({"data": [pf]})
    assert errors
    if rule is not None:
        assert any(error.endswith(rule) for error in errors), errors


def test_the_encoding_is_sorted_compact_utf8_without_bom() -> None:
    raw = pact.encode({"b": "ä", "a": [1, 2]})
    assert raw == '{"a":[1,2],"b":"ä"}'.encode()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert json.loads(raw) == {"a": [1, 2], "b": "ä"}


def test_comment_block_0_names_unchecked_secondary_sources() -> None:
    checked = basis(company=replace(COMPANY, secondary_sources_checked=True))
    assert pact.comments(basis())[0] == pact.C0 + " " + pact.C0S
    assert pact.comments(checked)[0] == pact.C0


def test_comment_block_3_names_the_fixed_processing_estimate() -> None:
    texts = pact.comments(basis())
    assert (
        "Average-data values cover material production only (81.6327 % of the footprint); "
        "exemptedEmissionsPercent includes the missing processing: 2 % of the footprint is the "
        "platform's default estimate for average-data values without calculated processing "
        "(81.6327 % of the footprint)."
    ) in texts
    plain = pact.comments(with_result(processing_uncovered_share=Decimal(0)))
    assert pact.C3.format("81.6327") in plain


def test_no_comment_calls_a_fixed_share_an_estimate_of_the_operator() -> None:
    """K88-02: the 5 % and the 2 % are platform defaults (Plan P10b D3), nobody estimated them."""
    plain = with_result(processing_uncovered_share=Decimal(0))
    gap = with_result(
        processing_uncovered_share=Decimal(0),
        processing_gap_share=Decimal(1),
        processing_gap_kg=Decimal("0.5"),
    )
    variants = (basis(), plain, gap)
    for b in variants:
        joined = " ".join(pact.comments(b))
        assert "operator" not in joined
        assert "exclusions are assumed to represent 5 % of the footprint" in joined
        assert "(platform default, not measured), not less than 3 %." in joined
        assert "exclusions represent" not in joined
    for b in (basis(), gap, plain):
        assert "platform's default estimate" in " ".join(pact.comments(b))
    assert pact.EXEMPTED_DESCRIPTION.startswith("Platform default, not a product-specific")


def test_comment_blocks_of_supplier_site_data() -> None:
    hybrid = position(
        part_no="T-H",
        origin="supplier_hybrid",
        codes=("OK_SUPPLIER_HYBRID", "W_NO_ENERGY_UPSTREAM"),
        components=(
            {"kind": "S1", "emissions": "5", "pds": "0", "pds_sites": "100"},
            {"kind": "S2_LOCATION", "emissions": "3", "pds": "0", "pds_sites": "0"},
        ),
        site_year_version_id=SITE,
        dataset_period=(2025, dt.date(2025, 12, 31)),
    )
    older = position(
        part_no="T-O", origin="supplier_pcf", dataset_period=(2023, dt.date(2023, 12, 31))
    )
    b = replace(
        with_result(positions=(hybrid, older), ipcc_bases=("AR5", "AR6")),
        sites={SITE: SiteFacts(allocation_key="mass", input_mode="site_values")},
    )
    texts = pact.comments(b)
    assert pact.C4DS in texts and pact.C4D not in texts
    assert pact.C5 in texts
    assert pact.C7.format("AR5, AR6") in texts
    assert pact.C8.format("0") in texts
    assert pact.C10.format("2025") in texts
    assert pact.C11.format("2023") in texts
    assert pact.C13.format("mass") in texts
    pf = footprint(b)
    assert pf["pcf"]["allocationRulesDescription"] == (
        "Supplier and own-site emissions allocated per unit by key: mass."
    )
    consumption = replace(
        b, sites={SITE: SiteFacts(allocation_key="mass", input_mode="consumption")}
    )
    assert pact.C4D in pact.comments(consumption)


def test_comment_block_6_shows_a_share_rounded_to_zero_as_less_than() -> None:
    b = with_result(gwp_unknown_share=Decimal(0), gwp_unknown_emissions=Decimal("0.01"))
    assert pact.C6.format("< 0.1") in pact.comments(b)
