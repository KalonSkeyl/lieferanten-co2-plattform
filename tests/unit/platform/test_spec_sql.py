"""Generator of 04 4.7 for the supplier tables (Plan P07a D5): helper macros, helpers that call
helpers, and the CHECK lists of the column groups G-DS, G-LINE and G-SITE (04 3.1)."""

from __future__ import annotations

from co2platform.platform.inventory import SUPPLIER_TABLES
from co2platform.platform.spec import datamodel
from co2platform.platform.spec import sql as spec_sql


def test_cnt_counts_the_children_of_x() -> None:
    assert spec_sql.expand_macros(
        "x.line_count - CNT(suppliers_version_line.dataset_version_id)"
    ) == (
        "x.line_count - (SELECT count(*) FROM public.suppliers_version_line c"
        " WHERE c.dataset_version_id = x.id)"
    )


def test_cnt_with_a_condition_keeps_nested_calls() -> None:
    expanded = spec_sql.expand_macros(
        "CNT(suppliers_dataset_version.data_request_item_id"
        " WHERE public.co2p_ds_effective(c.dataset_id)) > 0"
    )
    assert expanded == (
        "(SELECT count(*) FROM public.suppliers_dataset_version c"
        " WHERE c.data_request_item_id = x.id AND (public.co2p_ds_effective(c.dataset_id))) > 0"
    )


def test_one_and_max_take_the_smallest_and_largest_value() -> None:
    assert spec_sql.expand_macros(
        "ONE(suppliers_dataset_version.dataset_id, reference_period_end) IS NULL"
        " OR MAX(suppliers_dataset_revocation.dataset_id, revoked_at) IS NULL"
    ) == (
        "(SELECT min(c.reference_period_end) FROM public.suppliers_dataset_version c"
        " WHERE c.dataset_id = x.id) IS NULL OR (SELECT max(c.revoked_at)"
        " FROM public.suppliers_dataset_revocation c WHERE c.dataset_id = x.id) IS NULL"
    )


def test_helpers_come_with_the_helpers_they_call_in_spec_order() -> None:
    names = [h.name for h in spec_sql.helper_functions_of(["suppliers_data_request_item"])]
    assert "co2p_ds_effective" in names
    assert names.index("co2p_ds_effective") < names.index("co2p_item_approved")
    assert all(
        "CNT(" not in h.body and "MAX(" not in h.body
        for h in spec_sql.functions_of(SUPPLIER_TABLES)
    )


def test_group_placeholders_become_the_group_checks() -> None:
    checks = [check for _name, check in spec_sql.check_constraints("suppliers_version_line")]
    assert checks == list(datamodel.GLINE_CHECKS)
    version = [check for _name, check in spec_sql.check_constraints("suppliers_dataset_version")]
    assert all(check.startswith("CHECK (") for check in version)
    assert set(datamodel.GDS_CHECKS) <= set(version)
    site = [check for _name, check in spec_sql.check_constraints("suppliers_site_year_version")]
    assert set(datamodel.GSITE_CHECKS) <= set(site)
