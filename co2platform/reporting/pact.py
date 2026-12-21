"""The PACT export of a product run as pure functions (05 13; 03 K.2; Plan P10b): the block list
of 05 13.6 with one helper per code and the texts of 03 CT-K, the ProductFootprint of 05 13.2 to
13.4 with numbers in the export normal form of 05 11.5, the encoding of 05 13.1 and a schema check.

Nothing here reads the database or the clock: the service gathers a Basis from the selectors of
runs, erp, accounts, factors and suppliers at the cutoff of the run, so that the same run gives
the same file again (06 10.6, file_sha256).

Plan P10b D4: the PACT schema is not vendored (no jsonschema, OP-2 licence open). SCHEMA below
holds the part of the openapi.json of PACT 3.0.3 (Research/Skripte/rev05h-referenz-2.7) that a
file of this platform can touch, written out by hand: required fields, allowed fields, types,
patterns of the decimal kinds, enums; plus the extra rules of 05 13.5.

Plan P10b D3: the operator details of 03 K.1 have no form yet; EXEMPTED_PERCENT and
PROCESSING_ESTIMATE are a fixed platform default. The file calls them that everywhere (the
descriptions and the comment blocks 2 and 3), never an estimate of the operator (K88-02).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final
from zoneinfo import ZoneInfo

from co2platform.accounts.setup import CompanyData
from co2platform.calc.numbers import export_string, quantize
from co2platform.erp.calc_inputs import ProductFacts
from co2platform.runs.selectors import ExportPosition, ExportResult, ExportRun
from co2platform.suppliers.calc_inputs import SiteFacts

BERLIN: Final = ZoneInfo("Europe/Berlin")
SPEC_VERSION: Final = "3.0.3"
LABEL: Final = "Export im PACT-Datenmodell 3.0.3, schema-geprüft"  # 03 K.2
CROSS: Final = "PACT Methodology 3.0 with disclosed deviations (see comment)"  # 05 13

# Plan P10b D3: fixed operator details of 03 K.1 until their form exists.
EXEMPTED_PERCENT: Final = Decimal(5)
PROCESSING_ESTIMATE: Final = Decimal(2)
EXEMPTED_DESCRIPTION: Final = (
    "Platform default, not a product-specific estimate: 5 % for the processes not captured "
    "(transport of raw materials, waste treatment and packaging at suppliers, external processing "
    "and auxiliary materials at suppliers unless reported, inbound transport and waste treatment "
    "at the manufacturer)."
)
PROCESSING_DESCRIPTION: Final = (
    "Platform default, not a product-specific estimate: 2 % for the processing after material "
    "production of parts with average-data values."
)

# 05 13.4, word for word (reference implementation calc-spec-2.7, export.py), except C2 and C3 to
# C3S: the fixed shares are a platform default (Plan P10b D3), not an estimate of the operator.
C0: Final = (
    "Calculated following PACT Methodology V3 with the deviations disclosed in this comment; "
    "primaryDataShare and exemptedEmissionsPercent are given in percent (0-100). Deviation from "
    "PACT Methodology 3.1.2 and 5.3.3: sector-specific rules (e.g. Catena-X PCF Rulebook) are not "
    "applied and the calculation model is not verified."
)
C0S: Final = (
    "Secondary emission factors have not yet been checked against PACT Methodology 4.1.3.2."
)
C1: Final = (
    "Deviation from PACT Methodology 3.3.1.1, 3.3.2.1 and 3.3.2.2 (not accounted for): "
    "systematic exclusions: {}."
)
C1P: Final = (
    " Packaging at suppliers is not included; PACT Methodology 3.3.1.1 recommends including "
    "packaging emissions unless they fall below the exemption rules."
)
C2: Final = (
    "Deviation from PACT Methodology 3.3.1.2: exclusions are assumed to represent {} % of the "
    "footprint (platform default, not measured), not less than 3 %."
)
C2L: Final = " The excluded emissions are more than half of the reported footprint."
C3: Final = (
    "Average-data values cover material production only ({} % of the footprint); the missing "
    "processing is included in exemptedEmissionsPercent as the platform's default estimate."
)
C3G: Final = (
    "Average-data values cover material production only ({} % of the footprint); "
    "exemptedEmissionsPercent includes the missing processing: {} % of the footprint calculated by "
    "the platform from emission factors including processing, the remaining {} % is the "
    "platform's default estimate."
)
C3S: Final = (
    "Average-data values cover material production only ({} % of the footprint); "
    "exemptedEmissionsPercent includes the missing processing: {}{} % of the footprint is the "
    "platform's default estimate for average-data values without calculated processing ({} % of "
    "the footprint)."
)
C3SG: Final = (
    "{} % of the footprint calculated by the platform from emission factors including processing, "
)
C4D: Final = (
    "Deviation from PACT Methodology 3.3.2.3: electricity not covered by contractual instruments "
    "is calculated with location-based grid factors because no residual mix is maintained in the "
    "platform."
)
C4DS: Final = (
    "Deviation from PACT Methodology 3.3.2.3: electricity not covered by contractual instruments "
    "is calculated with location-based grid factors because site totals were entered without "
    "electricity consumption."
)
C5: Final = (
    "Deviation from PACT Methodology 3.3.2.3: energy upstream emissions are missing for part of "
    "the site data."
)
C6: Final = (
    "Deviation from PACT Methodology 3.2.2: GWP basis unknown for {} % of the footprint; factors "
    "are not converted between IPCC reports."
)
C7: Final = (
    "Deviation from PACT Methodology 3.2.2: characterisation factors are not exclusively from IPCC "
    "AR6 ({})."
)
C8: Final = (
    "Primary data share including supplier site data: {} %. Supplier site emissions from fuel "
    "consumption or from supplier consumption data with evidence count as 0 in primaryDataShare, "
    "following PACT Methodology 4.2.2."
)
C9: Final = (
    "Own manufacturing entered as a single value (source: {}, {}) and counted as secondary data."
)
C10: Final = (
    "Deviation from PACT Methodology 3.2.3: supplier data whose reference period ends within or "
    "after this reference period are used (data years: {}); their validity period does not lie "
    "within it."
)
C11: Final = "Supplier data from earlier reference periods are used (data years: {})."
C12: Final = (
    "Carbon content covers the fossil carbon of plastics in the material catalogue only, not "
    "carbon in metals. The values 0 for biogenic carbon content and biogenic CO2 uptake mean not "
    "applicable under the 5 % rule (PACT Methodology 3.3.2.4); biogenic non-CO2 emissions and "
    "land-use change emissions are left empty because they are unknown."
)
C13: Final = (
    "Deviation from PACT Methodology 3.3.1.4: site emissions are allocated by {} without checking "
    "whether process subdivision avoids the allocation, without classifying outputs as co-product "
    "or waste by the decision tree of the methodology, and without determining the economic value "
    "ratio of the co-products."
)
NOT_CAPTURED: Final = (
    "transport of raw materials to suppliers",
    "waste treatment at suppliers",
    "packaging at suppliers",
    "external processing and auxiliary materials at suppliers unless reported",
    "inbound transport to the manufacturer",
    "waste treatment at the manufacturer",
)
SECTIONS: Final = {
    "transport of raw materials to suppliers": "3.3.2.1",
    "waste treatment at suppliers": "3.3.2.2",
    "external processing and auxiliary materials at suppliers unless reported": "3.3.1.1",
    "inbound transport to the manufacturer": "3.3.2.1",
    "waste treatment at the manufacturer": "3.3.2.2",
}
UNRESERVED: Final = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:@"
)
URN: Final = re.compile(r"^[uU][rR][nN]:")
FQDN: Final = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
COUNTRY: Final = re.compile(r"^[A-Z]{2}$")

# 03 CT-K, word for word; the codes that P10b cannot reach are named in the plan (Plan P10b D5).
TEXTS: Final = {
    "EXP_RUN_FAILED": "Der Lauf ist fehlgeschlagen ({reason}).",
    "EXP_RUN_RUNNING": "Der Lauf rechnet noch. Exportieren Sie, wenn er abgeschlossen ist.",
    "EXP_RUN_SCOPE3": "Ein Scope-3-Lauf enthält keinen Produktwert. Wählen Sie einen Produktlauf.",
    "EXP_PRODUCT_NOT_COMPLETE": (
        "Nicht alle Positionen sind berechenbar ({n} Positionen). Ein PACT-Datensatz muss das "
        "ganze Produkt abdecken."
    ),
    "EXP_PCF_ZERO": (
        "Der PCF ist 0; einen PACT-Datensatz mit 0 gibt es nicht. Prüfen Sie Stückliste und "
        "Zusatzkomponenten."
    ),
    "EXP_MASS_UNKNOWN": (
        "Die Produktmasse ist unbekannt, weil für {n} Teile das Gewicht fehlt: {parts}."
    ),
    "EXP_NO_OWN_MANUFACTURING": (
        "Die eigene Fertigung fehlt. Ein PACT-Datensatz muss die Emissionen bis zu Ihrem Werkstor "
        "enthalten, also auch Ihre eigene Fertigung."
    ),
    "EXP_PERIOD_NOT_B": (
        "Die eigene Fertigung stammt aus dem Datenjahr {year}, nicht aus dem Bezugsjahr {b}. Ein "
        "PACT-Datensatz muss den Zeitraum {b} abbilden."
    ),
    "EXP_EXEMPTED_BELOW_ESTIMATE": (
        "Der Ausschlussanteil (feste Vorgabe der Plattform: {p} %) liegt unter der Untergrenze "
        "von {bound} %: {u} % von Lieferanten ausgeschlossen, {g} % fehlende Verarbeitung, vom "
        "System berechnet, und {s} % geschätzte fehlende Verarbeitung. Die Plattform kennt noch "
        "keine Eingabe des Ausschlussanteils; dieses Produkt ist nicht exportierbar."
    ),
    "EXP_GWP_NONE_KNOWN": (
        "Für keinen Beitrag ist die GWP-Basis bekannt; PACT verlangt mindestens eine."
    ),
    "EXP_FOSSIL_CARBON_UNKNOWN": (
        "Für {materials} fehlt der fossile Kohlenstoffgehalt im Materialkatalog; für {parts} ist "
        "kein Werkstoff hinterlegt."
    ),
    "EXP_CONFIG_INVALID": (
        "Unternehmensdaten unvollständig: {fields}. Ein Betreiber-Administrator ergänzt sie unter "
        "Einstellungen. Berechnen Sie das Produkt danach neu."
    ),
    "EXP_SCHEMA_INVALID": (
        "Die erzeugte Datei entspricht nicht dem PACT-Schema ({path}: {rule}). Nennen Sie dem "
        "Plattformbetrieb die Laufkennung {run_id}."
    ),
}
NONE_NAMED: Final = "keine"


@dataclass(frozen=True, slots=True, kw_only=True)
class Basis:
    """Everything a footprint of one run is made of, read at the cutoff of the run."""

    run: ExportRun
    product: ProductFacts | None
    company: CompanyData | None
    materials: Mapping[str, Decimal | None]
    sites: Mapping[uuid.UUID, SiteFacts]


@dataclass(frozen=True, slots=True)
class Block:
    """One reason of 05 13.6 that refuses the file, with the text of 03 CT-K."""

    code: str
    text: str


def norm(value: Decimal) -> str:
    """Export normal form of 05 11.5."""
    return export_string(value)


def shown(value: Decimal) -> str:
    """A percent in a block text: up to four places, no trailing zeros, decimal comma (03 K.1)."""
    return export_string(quantize(value, 4)).replace(".", ",")


def percent_encoded(text: str) -> str:
    """05 13.2 productIds: UTF-8 percent encoding, kept are RFC 3986 unreserved, ':' and '@'."""
    return "".join(
        ch if ch in UNRESERVED else "".join(f"%{byte:02X}" for byte in ch.encode("utf-8"))
        for ch in text
    )


def product_urn(company: CompanyData, product: ProductFacts) -> str:
    """05 13.2 productIds: urn:pact:<company_domain>:supplier-id:<product_no encoded>."""
    return f"urn:pact:{company.company_domain}:supplier-id:{percent_encoded(product.product_no)}"


# ---------------------------------------------------------------- blocks (05 13.6)


def run_not_completed(run: ExportRun) -> Block | None:
    """EXP_RUN_NOT_COMPLETED: a Scope 3 run, a running or a failed run (03 CT-K, three causes)."""
    if run.run_type != "product":
        return Block("EXP_RUN_NOT_COMPLETED", TEXTS["EXP_RUN_SCOPE3"])
    if run.status == "running":
        return Block("EXP_RUN_NOT_COMPLETED", TEXTS["EXP_RUN_RUNNING"])
    if run.status != "completed" or run.result is None:
        reason = run.failure or "RUN_INTERRUPTED"
        return Block("EXP_RUN_NOT_COMPLETED", TEXTS["EXP_RUN_FAILED"].format(reason=reason))
    return None


def product_not_complete(result: ExportResult) -> Block | None:
    if result.status == "complete":
        return None
    count = sum(1 for position in result.positions if not position.calculable)
    return Block("EXP_PRODUCT_NOT_COMPLETE", TEXTS["EXP_PRODUCT_NOT_COMPLETE"].format(n=count))


def pcf_zero(result: ExportResult) -> Block | None:
    if result.pcf is None or result.pcf != 0:
        return None
    return Block("EXP_PCF_ZERO", TEXTS["EXP_PCF_ZERO"])


def mass_unknown(result: ExportResult) -> Block | None:
    parts = sorted({p.part_no for p in result.positions if p.mass is None})
    if result.product_mass is not None or not parts:
        return None
    text = TEXTS["EXP_MASS_UNKNOWN"].format(n=len(parts), parts=", ".join(parts))
    return Block("EXP_MASS_UNKNOWN", text)


def no_own_manufacturing(result: ExportResult) -> Block | None:
    if result.own:
        return None
    return Block("EXP_NO_OWN_MANUFACTURING", TEXTS["EXP_NO_OWN_MANUFACTURING"])


def period_not_b(result: ExportResult, run_year: int) -> Block | None:
    years = sorted({own.data_year for own in result.own if own.data_year != run_year})
    if not years:
        return None
    text = TEXTS["EXP_PERIOD_NOT_B"].format(year=", ".join(map(str, years)), b=run_year)
    return Block("EXP_PERIOD_NOT_B", text)


def estimate_share(result: ExportResult) -> Decimal:
    """s of 03 K.1: the estimate of the missing processing, only with m' > 0 (Plan P10b D3)."""
    uncovered = result.processing_uncovered_share
    return PROCESSING_ESTIMATE if uncovered is not None and uncovered > 0 else Decimal(0)


def exempted_below_estimate(result: ExportResult) -> Block | None:
    """p < u + g + s (03 K.1, 05 2.2); u missing counts 0, g undefined counts 0."""
    u = result.supplier_exempted_share or Decimal(0)
    g = result.processing_gap_share or Decimal(0)
    s = estimate_share(result)
    bound = u + g + s
    if bound <= EXEMPTED_PERCENT:
        return None
    text = TEXTS["EXP_EXEMPTED_BELOW_ESTIMATE"].format(
        p=shown(EXEMPTED_PERCENT), bound=shown(bound), u=shown(u), g=shown(g), s=shown(s)
    )
    return Block("EXP_EXEMPTED_BELOW_ESTIMATE", text)


def gwp_none_known(result: ExportResult) -> Block | None:
    if result.ipcc_bases:
        return None
    return Block("EXP_GWP_NONE_KNOWN", TEXTS["EXP_GWP_NONE_KNOWN"])


def fossil_carbon_unknown(
    result: ExportResult, materials: Mapping[str, Decimal | None]
) -> Block | None:
    unknown = sorted(
        {p.material for p in result.positions if p.material and materials.get(p.material) is None}
    )
    missing = sorted({p.part_no for p in result.positions if not p.material})
    if not unknown and not missing:
        return None
    text = TEXTS["EXP_FOSSIL_CARBON_UNKNOWN"].format(
        materials=", ".join(unknown) or NONE_NAMED, parts=", ".join(missing) or NONE_NAMED
    )
    return Block("EXP_FOSSIL_CARBON_UNKNOWN", text)


def config_invalid(company: CompanyData | None) -> Block | None:
    """05 13.6: name empty, ids empty or not URN, domain not FQDN, no country."""
    if company is None:
        fields = ["company_name", "company_ids", "company_domain", "default_country"]
    else:
        checks = (
            ("company_name", bool(company.company_name.strip())),
            (
                "company_ids",
                bool(company.company_ids) and all(URN.match(i) for i in company.company_ids),
            ),
            ("company_domain", bool(FQDN.match(company.company_domain))),
            ("default_country", bool(COUNTRY.match(company.default_country))),
        )
        fields = [name for name, ok in checks if not ok]
    if not fields:
        return None
    return Block("EXP_CONFIG_INVALID", TEXTS["EXP_CONFIG_INVALID"].format(fields=", ".join(fields)))


def schema_invalid(errors: Sequence[str], run_id: uuid.UUID) -> Block | None:
    if not errors:
        return None
    path, _, rule = errors[0].partition(": ")
    text = TEXTS["EXP_SCHEMA_INVALID"].format(path=path, rule=rule, run_id=run_id)
    return Block("EXP_SCHEMA_INVALID", text)


def blocks(basis: Basis) -> tuple[Block, ...]:
    """Every block of 05 13.6 that applies, in the order of 03 CT-K, without the schema check."""
    run = basis.run
    if (refused := run_not_completed(run)) is not None or run.result is None:
        return () if refused is None else (refused,)
    result = run.result
    found = (
        product_not_complete(result),
        pcf_zero(result),
        mass_unknown(result),
        no_own_manufacturing(result),
        period_not_b(result, run.run_year),
        exempted_below_estimate(result),
        gwp_none_known(result),
        fossil_carbon_unknown(result, basis.materials),
        config_invalid(basis.company),
    )
    return tuple(block for block in found if block is not None)


# ---------------------------------------------------------------- footprint (05 13.2-13.4)


def berlin_day_start(day: date) -> str:
    """05 13.3: the start of a calendar day in Europe/Berlin with its offset."""
    start = datetime(day.year, day.month, day.day, tzinfo=BERLIN)
    return start.isoformat()


def utc_second(moment: datetime) -> str:
    """05 13.2 created: UTC, YYYY-MM-DDTHH:MM:SSZ."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _calculable(result: ExportResult) -> list[ExportPosition]:
    return [p for p in result.positions if p.calculable]


def _components(result: ExportResult) -> list[Mapping[str, Any]]:
    return [c for p in _calculable(result) for c in p.components]


def reference_period(result: ExportResult) -> tuple[date, date]:
    """05 13.3: earliest start and the day after the latest end of own manufacturing."""
    start = min(own.period_start for own in result.own)
    end = max(own.period_end for own in result.own) + timedelta(days=1)
    return start, end


def percent_text(share: Decimal, digits: int, emissions: Decimal) -> str:
    """05 13.4: a share rounded to 0 of a positive amount reads '< 0.0001' or '< 0.1'."""
    if emissions > 0 and share == 0:
        return "< 0." + "0" * (digits - 1) + "1"
    return norm(share)


def boundary(result: ExportResult) -> str:
    """05 13.3 boundaryProcessesDescription from the captured processes."""
    calc = _calculable(result)
    parts = []
    if any(p.origin == "supplier_pcf" for p in calc):
        parts.append("supplier cradle-to-gate PCF")
    hybrid = [p for p in calc if p.origin == "supplier_hybrid"]
    if any(p.site_year_version_id is not None for p in hybrid):
        parts.append(
            "supplier site scope 1, scope 2 and energy upstream plus material and purchased-part "
            "inputs"
        )
    if any(p.site_year_version_id is None for p in hybrid):
        parts.append("supplier inputs only (trading goods)")
    if result.pcf_estimated > 0:
        parts.append("material production only (secondary factors)")
    text = "Captured processes: purchased parts per bill of materials (" + "; ".join(parts) + ")"
    if result.own:
        text += "; own manufacturing (single value)"
    return text + ". Not captured: " + ", ".join(NOT_CAPTURED) + "."


def _site_mode(position: ExportPosition, sites: Mapping[uuid.UUID, SiteFacts]) -> str:
    site = sites.get(position.site_year_version_id) if position.site_year_version_id else None
    return "site_values" if site is None else site.input_mode


def comments(basis: Basis) -> tuple[str, ...]:
    """The text blocks of 05 13.4 that apply, in their fixed order; blocks 4a/4b H, 13 U and 14
    cannot occur with the data P10b builds (Plan P10b D6)."""
    result, company = basis.run.result, basis.company
    if result is None or company is None:
        return ()
    checked = company.secondary_sources_checked
    out = [C0 + (" " + C0S if result.uses_secondary_factors and not checked else "")]
    named = ", ".join(f"{x} ({SECTIONS[x]})" for x in NOT_CAPTURED if x in SECTIONS)
    out.append(C1.format(named) + C1P)
    if EXEMPTED_PERCENT >= 3:
        out.append(C2.format(norm(EXEMPTED_PERCENT)) + (C2L if EXEMPTED_PERCENT > 50 else ""))
    out += _processing(result)
    out += _electricity(result, basis.sites)
    calc = _calculable(result)
    if any("W_NO_ENERGY_UPSTREAM" in p.codes for p in calc):
        out.append(C5)
    if result.gwp_unknown_emissions > 0:
        share = percent_text(result.gwp_unknown_share, 1, result.gwp_unknown_emissions)
        out.append(C6.format(share))
    if any(base != "AR6" for base in result.ipcc_bases):
        out.append(C7.format(", ".join(result.ipcc_bases)))
    if any(_site_pds_only(c) for c in _components(result)):
        out.append(C8.format(norm(result.pds_sites)))
    out += [C9.format(*own.source) for own in result.own]
    out += _data_years(result)
    out.append(C12)
    if keys := allocation_keys(result, basis.sites):
        out.append(C13.format(", ".join(keys)))
    return tuple(out)


def _processing(result: ExportResult) -> list[str]:
    """Block 3 of 05 13.4; the variant with processing_none_confirmed cannot occur (D3)."""
    if result.pcf_estimated <= 0:
        return []
    est = percent_text(result.est_share, 4, result.pcf_estimated)
    gap = result.processing_gap_share or Decimal(0)
    uncovered = result.processing_uncovered_share
    if uncovered is not None and uncovered > 0:
        calculated = C3SG.format(norm(gap)) if gap > 0 else ""
        own_share = percent_text(uncovered, 4, result.processing_uncovered_emissions)
        return [C3S.format(est, calculated, norm(estimate_share(result)), own_share)]
    if result.processing_gap_kg > 0:
        return [C3G.format(est, norm(gap), norm(EXEMPTED_PERCENT - gap))]
    return [C3.format(est)]


def _electricity(result: ExportResult, sites: Mapping[uuid.UUID, SiteFacts]) -> list[str]:
    """Block 4 of 05 13.4: no residual mix is maintained, so only the deviation variants (D6)."""
    modes = {
        _site_mode(p, sites)
        for p in _calculable(result)
        for c in p.components
        if c.get("kind") == "S2_LOCATION" and Decimal(c.get("emissions") or 0) > 0
    }
    return [text for mode, text in (("consumption", C4D), ("site_values", C4DS)) if mode in modes]


def _site_pds_only(component: Mapping[str, Any]) -> bool:
    return (
        component.get("kind") in {"S1", "S2_MARKET"}
        and Decimal(component.get("pds_sites", component.get("pds", "0"))) == 100
        and Decimal(component.get("pds") or 0) == 0
        and Decimal(component.get("emissions") or 0) > 0
    )


def _data_years(result: ExportResult) -> list[str]:
    start, _end = reference_period(result)
    periods = [p.dataset_period for p in _calculable(result) if p.dataset_period is not None]
    within = sorted({year for year, end in periods if end >= start})
    older = sorted({year for year, end in periods if end < start})
    out = []
    if within:
        out.append(C10.format(", ".join(map(str, within))))
    if older:
        out.append(C11.format(", ".join(map(str, older))))
    return out


def allocation_keys(result: ExportResult, sites: Mapping[uuid.UUID, SiteFacts]) -> list[str]:
    keys = {
        sites[p.site_year_version_id].allocation_key
        for p in _calculable(result)
        if p.origin == "supplier_hybrid"
        and p.site_year_version_id is not None
        and p.site_year_version_id in sites
    }
    return sorted(keys)


def fossil_carbon(result: ExportResult, materials: Mapping[str, Decimal | None]) -> Decimal:
    """05 13.3: Q6 of the sum of m_k times the fossil carbon content of the material."""
    total = sum(
        (
            (p.mass or Decimal(0)) * (materials.get(p.material) or Decimal(0))
            for p in result.positions
            if p.material
        ),
        Decimal(0),
    )
    return quantize(total, 6)


def footprint(
    basis: Basis,
    *,
    export_id: uuid.UUID,
    created: datetime,
    preceding: Sequence[uuid.UUID],
    status: str = "Active",
) -> dict[str, Any]:
    """The ProductFootprint of 05 13.2 for a basis without blocks."""
    result, company, product = basis.run.result, basis.company, basis.product
    if result is None or company is None or product is None or result.pcf is None:
        raise ValueError("footprint of a blocked basis")
    start, end = reference_period(result)
    pcf_value = norm(result.pcf)
    sources = sorted({(name, version) for name, version in result.secondary_sources})
    dqr = result.dqr or (Decimal(0), Decimal(0), Decimal(0))
    description = EXEMPTED_DESCRIPTION + (
        " " + PROCESSING_DESCRIPTION if estimate_share(result) > 0 else ""
    )
    carbon: dict[str, Any] = {
        "declaredUnitOfMeasurement": "piece",
        "declaredUnitAmount": "1",
        "productMassPerDeclaredUnit": norm(result.product_mass or Decimal(0)),
        "referencePeriodStart": berlin_day_start(start),
        "referencePeriodEnd": berlin_day_start(end),
        "geographyCountry": company.default_country,
        "boundaryProcessesDescription": boundary(result),
        "pcfExcludingBiogenicUptake": pcf_value,
        "pcfIncludingBiogenicUptake": pcf_value,
        "fossilGhgEmissions": pcf_value,
        "fossilCarbonContent": norm(fossil_carbon(result, basis.materials)),
        "biogenicCarbonContent": "0",
        "biogenicCO2Uptake": "0",
        "packagingEmissionsIncluded": False,
        "ccsTechnologicalCO2CaptureIncluded": False,
        "ipccCharacterizationFactors": list(result.ipcc_bases),
        "crossSectoralStandards": [CROSS],
        "exemptedEmissionsPercent": norm(EXEMPTED_PERCENT),
        "exemptedEmissionsDescription": description,
        "primaryDataShare": norm(result.pds),
        "dqi": {
            "technologicalDQR": norm(dqr[0]),
            "geographicalDQR": norm(dqr[1]),
            "temporalDQR": norm(dqr[2]),
        },
    }
    if keys := allocation_keys(result, basis.sites):
        carbon["allocationRulesDescription"] = (
            "Supplier and own-site emissions allocated per unit by key: " + ", ".join(keys) + "."
        )
    if sources:
        carbon["secondaryEmissionFactorSources"] = [
            {"name": name, "version": version} for name, version in sources
        ]
    pf: dict[str, Any] = {
        "id": str(export_id),
        "specVersion": SPEC_VERSION,
        "created": utc_second(created),
        "status": status,
        "companyName": company.company_name,
        "companyIds": list(company.company_ids),
        "productDescription": product.description,
        "productIds": [product_urn(company, product)],
        "productNameCompany": product.name_company,
        "comment": " ".join(comments(basis)),
        "pcf": carbon,
    }
    if preceding:
        pf["precedingPfIds"] = [str(pid) for pid in preceding]
    return pf


def encode(document: Mapping[str, Any]) -> bytes:
    """05 13.1: UTF-8 without BOM; sorted keys and fixed separators make it deterministic."""
    text = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return text.encode("utf-8")


# ---------------------------------------------------------------- schema (Plan P10b D4)

type Rule = Callable[[Any, str, list[str]], None]
DECIMAL: Final = re.compile(r"^[+-]?\d+(\.\d+)?$")
POSITIVE_NON_ZERO: Final = re.compile(r"^[+]?(\d*[1-9]\d*)(\.\d+)?|(0+\.\d*[1-9]\d*)$")
POSITIVE_OR_ZERO: Final = re.compile(r"^[+]?\d+(\.\d+)?$")
NEGATIVE_OR_ZERO: Final = re.compile(r"^(-\d+(\.\d+)?)|0+(\.0+)?$")
DATE_TIME: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
UUID4: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
SPEC: Final = re.compile(r"^\d+\.\d+\.\d+(-\d{8})?$")
IPCC: Final = re.compile(r"^AR\d+$")
UNITS: Final = (
    "liter",
    "kilogram",
    "cubic meter",
    "kilowatt hour",
    "megajoule",
    "ton kilometer",
    "square meter",
    "piece",
    "hour",
    "megabit second",
)


def _string(pattern: re.Pattern[str] | None = None, name: str = "string", minimum: int = 0) -> Rule:
    def check(value: Any, path: str, errors: list[str]) -> None:
        if not isinstance(value, str):
            errors.append(f"{path}: type string")
        elif len(value) < minimum:
            errors.append(f"{path}: minLength {minimum}")
        elif pattern is not None and not pattern.search(value):
            errors.append(f"{path}: {name}")

    return check


def _enum(*allowed: str) -> Rule:
    def check(value: Any, path: str, errors: list[str]) -> None:
        if value not in allowed:
            errors.append(f"{path}: enum")

    return check


def _boolean(value: Any, path: str, errors: list[str]) -> None:
    if not isinstance(value, bool):
        errors.append(f"{path}: type boolean")


def _array(item: Rule, minimum: int = 1, unique: bool = True) -> Rule:
    def check(value: Any, path: str, errors: list[str]) -> None:
        if not isinstance(value, list):
            errors.append(f"{path}: type array")
            return
        if len(value) < minimum:
            errors.append(f"{path}: minItems {minimum}")
        if unique and len({json.dumps(x, sort_keys=True) for x in value}) != len(value):
            errors.append(f"{path}: uniqueItems")
        for index, entry in enumerate(value):
            item(entry, f"{path}[{index}]", errors)

    return check


def _object(required: Sequence[str], properties: Mapping[str, Rule | None]) -> Rule:
    """An object with required fields; a property without rule is allowed but not used here."""

    def check(value: Any, path: str, errors: list[str]) -> None:
        if not isinstance(value, dict):
            errors.append(f"{path}: type object")
            return
        errors.extend(f"{path}: required {name}" for name in required if name not in value)
        for name, entry in value.items():
            if name not in properties:
                errors.append(f"{path}: unknown property {name}")
            elif (rule := properties[name]) is not None:
                rule(entry, f"{path}.{name}", errors)

    return check


NON_EMPTY: Final = _string(minimum=1)
TEXT: Final = _string()
DECIMAL_RULE: Final = _string(DECIMAL, "Decimal")
ZERO_OR_MORE: Final = _string(POSITIVE_OR_ZERO, "PositiveOrZeroDecimal")
ZERO_OR_LESS: Final = _string(NEGATIVE_OR_ZERO, "NegativeOrZeroDecimal")
URN_RULE: Final = _string(URN, "Urn")
STAMP: Final = _string(DATE_TIME, "date-time")
CARBON_FOOTPRINT: Final = _object(
    (
        "declaredUnitOfMeasurement",
        "declaredUnitAmount",
        "productMassPerDeclaredUnit",
        "referencePeriodStart",
        "referencePeriodEnd",
        "pcfExcludingBiogenicUptake",
        "pcfIncludingBiogenicUptake",
        "fossilGhgEmissions",
        "fossilCarbonContent",
        "ipccCharacterizationFactors",
        "crossSectoralStandards",
        "exemptedEmissionsPercent",
    ),
    {
        "declaredUnitOfMeasurement": _enum(*UNITS),
        "declaredUnitAmount": _string(POSITIVE_NON_ZERO, "PositiveNonZeroDecimal"),
        "productMassPerDeclaredUnit": DECIMAL_RULE,
        "referencePeriodStart": STAMP,
        "referencePeriodEnd": STAMP,
        "geographyRegionOrSubregion": None,
        "geographyCountry": _string(re.compile(r"^[A-Z]{2}$"), "ISO 3166-1 alpha-2"),
        "geographyCountrySubdivision": None,
        "boundaryProcessesDescription": TEXT,
        "pcfExcludingBiogenicUptake": DECIMAL_RULE,
        "pcfIncludingBiogenicUptake": DECIMAL_RULE,
        "fossilGhgEmissions": ZERO_OR_MORE,
        "fossilCarbonContent": ZERO_OR_MORE,
        "biogenicCarbonContent": ZERO_OR_MORE,
        "recycledCarbonContent": None,
        "landUseChangeGhgEmissions": None,
        "landCarbonLeakage": None,
        "landManagementFossilGhgEmissions": None,
        "landManagementBiogenicCO2Emissions": None,
        "landManagementBiogenicCO2Removals": None,
        "biogenicCO2Uptake": ZERO_OR_LESS,
        "biogenicNonCO2Emissions": None,
        "landAreaOccupation": None,
        "aircraftGhgEmissions": None,
        "packagingEmissionsIncluded": _boolean,
        "packagingGhgEmissions": ZERO_OR_MORE,
        "packagingBiogenicCarbonContent": None,
        "outboundLogisticsGhgEmissions": None,
        "ccsTechnologicalCO2CaptureIncluded": _boolean,
        "ccsTechnologicalCO2Capture": ZERO_OR_LESS,
        "technologicalCO2CaptureOrigin": None,
        "technologicalCO2Removals": ZERO_OR_LESS,
        "ccuCarbonContent": None,
        "ccuCalculationApproach": None,
        "ccuCreditCertification": None,
        "ipccCharacterizationFactors": _array(_string(IPCC, "IPCC report")),
        "crossSectoralStandards": _array(TEXT),
        "productOrSectorSpecificRules": None,
        "exemptedEmissionsPercent": DECIMAL_RULE,
        "exemptedEmissionsDescription": TEXT,
        "allocationRulesDescription": TEXT,
        "secondaryEmissionFactorSources": _array(
            _object(("name", "version"), {"name": NON_EMPTY, "version": NON_EMPTY}), unique=False
        ),
        "primaryDataShare": DECIMAL_RULE,
        "dqi": _object(
            ("technologicalDQR", "geographicalDQR", "temporalDQR"),
            {
                "technologicalDQR": DECIMAL_RULE,
                "geographicalDQR": DECIMAL_RULE,
                "temporalDQR": DECIMAL_RULE,
            },
        ),
        "verification": None,
    },
)
PRODUCT_FOOTPRINT: Final = _object(
    (
        "id",
        "specVersion",
        "created",
        "status",
        "companyName",
        "companyIds",
        "productDescription",
        "productIds",
        "productNameCompany",
        "pcf",
    ),
    {
        "id": _string(UUID4, "uuid v4"),
        "specVersion": _string(SPEC, "specVersion"),
        "precedingPfIds": _array(_string(UUID4, "uuid v4")),
        "created": STAMP,
        "status": _enum("Active", "Deprecated"),
        "validityPeriodStart": None,
        "validityPeriodEnd": None,
        "companyName": NON_EMPTY,
        "companyIds": _array(URN_RULE),
        "productDescription": TEXT,
        "productIds": _array(URN_RULE),
        "productClassifications": None,
        "productNameCompany": NON_EMPTY,
        "comment": TEXT,
        "pcf": CARBON_FOOTPRINT,
        "extensions": None,
    },
)
SCHEMA: Final = _object(("data",), {"data": _array(PRODUCT_FOOTPRINT, minimum=0, unique=False)})


def _extra_rules(pf: Mapping[str, Any], path: str, errors: list[str]) -> None:
    """05 13.5: the rules the schema cannot express."""
    carbon = pf.get("pcf")
    if not isinstance(carbon, dict):
        return
    places = ("geographyRegionOrSubregion", "geographyCountry", "geographyCountrySubdivision")
    if sum(1 for name in places if name in carbon) > 1:
        errors.append(f"{path}.pcf: at most one geography")
    if carbon.get("packagingEmissionsIncluded") is not True and "packagingGhgEmissions" in carbon:
        errors.append(f"{path}.pcf.packagingGhgEmissions: packaging rule")
    if carbon.get("ccsTechnologicalCO2CaptureIncluded") is False and any(
        name in carbon for name in ("ccsTechnologicalCO2Capture", "technologicalCO2Removals")
    ):
        errors.append(f"{path}.pcf: ccs rule")
    for name, value in (carbon.get("dqi") or {}).items():
        if isinstance(value, str) and DECIMAL.match(value) and not 1 <= Decimal(value) <= 5:
            errors.append(f"{path}.pcf.dqi.{name}: range 1 to 5")
    share = carbon.get("primaryDataShare")
    if isinstance(share, str) and DECIMAL.match(share) and not 0 <= Decimal(share) <= 100:
        errors.append(f"{path}.pcf.primaryDataShare: range 0 to 100")
    excluding = carbon.get("pcfExcludingBiogenicUptake")
    if carbon.get("pcfIncludingBiogenicUptake") != excluding or (
        carbon.get("fossilGhgEmissions") != excluding
    ):
        errors.append(f"{path}.pcf: biogenic rule")
    if "productOrSectorSpecificRules" in carbon:
        errors.append(f"{path}.pcf.productOrSectorSpecificRules: not used")


def schema_errors(document: Mapping[str, Any]) -> list[str]:
    """Every violation of SCHEMA and of 05 13.5 as 'path: rule'; empty for a valid file."""
    errors: list[str] = []
    SCHEMA(document, "$", errors)
    data = document.get("data")
    if isinstance(data, list):
        for index, pf in enumerate(data):
            if isinstance(pf, dict):
                _extra_rules(pf, f"$.data[{index}]", errors)
    return errors
