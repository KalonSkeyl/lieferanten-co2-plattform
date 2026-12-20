"""German labels of account values for pages and texts (03 PR-M, 02 FL-01)."""

from __future__ import annotations

from typing import Final

ROLE_LABELS: Final = {
    "operator_admin": "Administrator",
    "operator_member": "Mitglied",
    "supplier_admin": "Administrator",
    "supplier_member": "Mitglied",
}
USER_STATUS_LABELS: Final = {
    "created": "angelegt",
    "invited": "eingeladen",
    "active": "aktiv",
    "locked": "gesperrt",
    "removed": "entfernt",
}
LOCK_REASON_LABELS: Final = {
    "security_incident": "Sicherheitsvorfall",
    "link_shared": "Link weitergegeben",
    "no_longer_responsible": "nicht mehr zuständig",
    "other": "sonstiger Grund",
}
LOCK_ORIGIN_LABELS: Final = {"operator": "Betreiber", "supplier": "Lieferant"}
ORG_STATUS_LABELS: Final = {"active": "aktiv", "deactivated": "deaktiviert"}
DEACTIVATION_REASON_LABELS: Final = {
    "contract_ended": "Zusammenarbeit beendet",
    "duplicate": "doppelt angelegt",
    "security": "Sicherheitsvorfall",
    "other": "sonstiger Grund",
}
