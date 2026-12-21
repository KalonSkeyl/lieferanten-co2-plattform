"""The material catalog as the supplier entry offers it (03 E.7; NB-25 simple select field).

Callers are inside acting_as. Only active materials without an evidence duty: P07a has no
evidence fields (P07a D6), so a material that needs evidence could never be completed.
"""

from __future__ import annotations

from co2platform.factors.models import MaterialVersion


def material_choices() -> tuple[tuple[str, str], ...]:
    """(material_key, name) of the newest version per material, sorted by name."""
    newest = MaterialVersion.objects.order_by("material_id", "-version").distinct("material_id")
    rows = MaterialVersion.objects.filter(
        pk__in=newest.values("pk"), deleted=False, active=True, requires_evidence=False
    ).select_related("material")
    return tuple(
        sorted(((row.material.material_key, row.name) for row in rows), key=lambda r: r[1])
    )
