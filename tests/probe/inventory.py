"""Probe tables, their rights and column rights for the inventory tests (06 13.6 Nr. 8)."""

from __future__ import annotations

from typing import Final

PROBE_TABLES: Final = frozenset({"probe_parent", "probe_record"})
PROBE_GRANTS: Final[dict[str, frozenset[str]]] = {
    "probe_parent": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "probe_record": frozenset({"SELECT", "INSERT"}),
}
COLUMN_UPDATES: Final[dict[str, tuple[str, ...]]] = {"probe_record": ("lock_anchor",)}
