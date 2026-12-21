"""ERP supplier numbers of organizations that exist already (02 RZ-05, 03 B.3 and C.1, AK-042).

Without this the number of a supplier created by hand (RZ-03) is unknown to the parts import,
which would create a second organization for it. Merging two organizations stays out (02 NX-21).
"""

from __future__ import annotations

import uuid
from typing import Final

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.erp.models import SupplierNumber, SupplierVersion
from co2platform.erp.rows import COUNTRY, NUMBER_PATTERN
from co2platform.erp.rows import TEXTS as ROW_TEXTS
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.platform.locks import LockNamespace, lock_calc_inputs_shared, lock_exclusive

TEXTS: Final = {
    "E_ERP_NUMBER_TAKEN": "Die ERP-Nummer {number} gehört schon zu einem Lieferanten.",
}


def assign_supplier_number(
    actor: Actor, *, org_id: uuid.UUID, supplier_no: str, country: str
) -> str:
    """RZ-05: the ERP number to an existing supplier organization, as version 1 of the number;
    returns the name of the organization for the confirmation.

    An organization without supplier data (created by hand) also gets version 1 of them from its
    name and the country, because the import knows a number only together with its data (B.3).
    Under the ERP import lock, so no import creates the same number meanwhile, and the writer lock
    of the calculation inputs (06 6.5 Regel 3); audit org.updated
    with the number (02 AU-05).
    """
    authorize(actor, "RZ-05")
    number = supplier_no.strip()
    if not NUMBER_PATTERN.fullmatch(number):
        raise ValidationFailed({"supplier_no": ROW_TEXTS["VAL_PATTERN"]})
    with acting_as(actor):
        lock_exclusive(LockNamespace.ERP_IMPORT)
        lock_calc_inputs_shared()
        name = accounts.lock_supplier_org(org_id)
        if SupplierNumber.objects.filter(supplier_no=number).exists():
            text = TEXTS["E_ERP_NUMBER_TAKEN"].format(number=number)
            raise Conflict("E_ERP_NUMBER_TAKEN", text=text)
        if not SupplierVersion.objects.filter(supplier_org_id=org_id).exists():
            if not COUNTRY.fullmatch(country):
                raise ValidationFailed({"country": ROW_TEXTS["VAL_COUNTRY"]})
            SupplierVersion.objects.create(
                supplier_org_id=org_id, version=1, name=name, country=country
            )
        SupplierNumber.objects.create(supplier_no=number, version=1, supplier_org_id=org_id)
        audit.record(
            action="org.updated",
            object_type="organization",
            object_id=org_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            supplier_org_id=org_id,
            new={"erp_supplier_nos": number},
        )
    return name
