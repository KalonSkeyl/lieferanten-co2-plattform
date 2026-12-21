"""Sammeleinladung of 03 D.7 (AK-117, AK-118, AK-560 to AK-563, AK-565, AK-566, AK-119, AK-613
for CT-D7) as a two-stage import with the audit of 02 AU-08 and AU-09."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.core import mail
from django.db.models.functions import Now

from co2platform.accounts import services as accounts_services
from co2platform.accounts.models import Invitation, Organization, User
from co2platform.audit.models import AuditEvent
from co2platform.erp.invitations import (
    apply_invitation_import,
    check_invitation_import,
    discard_invitation_import,
)
from co2platform.erp.models import ImportLog, SupplierNumber
from co2platform.erp.suppliers import assign_supplier_number
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import Conflict, Forbidden
from tests.builders import active_user, csv_file, operator_org, supplier_org

pytestmark = pytest.mark.django_db(transaction=True)

HEADER = "ERP-Lieferantennummer;E-Mail-Adresse"


@pytest.fixture
def admin() -> Actor:
    org = operator_org()
    user = active_user(org, role="operator_admin", email="admin@example.test")
    return Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )


@pytest.fixture
def suppliers(admin: Actor) -> dict[str, Organization]:
    """S-STAHL, S-DREH, S-ELEKTRO without users, S-ALT deactivated (03 D.7, CT-D7)."""
    orgs = {
        number: supplier_org(name)
        for number, name in (
            ("S-STAHL", "Stahlguss"),
            ("S-DREH", "Dreherei"),
            ("S-ELEKTRO", "Elektro"),
            ("S-ALT", "Altlieferant"),
        )
    }
    Organization.objects.filter(pk=orgs["S-ALT"].pk).update(
        status="deactivated", deactivated_at=Now(), deactivation_reason="other"
    )
    with acting_as(admin):
        for number, org in orgs.items():
            SupplierNumber.objects.create(supplier_no=number, version=1, supplier_org=org)
    return orgs


def check(actor: Actor, *lines: str) -> uuid.UUID:
    return check_invitation_import(
        actor, file_name="einladungen.csv", content=csv_file(HEADER, *lines)
    )


def log(actor: Actor, import_id: uuid.UUID) -> ImportLog:
    with acting_as(actor):
        return ImportLog.objects.filter(import_id=import_id).latest("version")


def report(actor: Actor, import_id: uuid.UUID) -> list[tuple[int, str, str, str]]:
    return [
        (int(r["line"]), str(r["column"]), str(r["code"]), str(r["text"]))
        for r in log(actor, import_id).report
    ]


def invited(org: Organization) -> list[tuple[str, str]]:
    return list(
        User.objects.filter(org=org, status="invited")
        .order_by("created_at")
        .values_list("email", "role")
    )


def test_ak_117_three_rows_give_three_admin_invitations_with_audit(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    import_id = check(
        admin,
        "S-STAHL;einkauf@stahlguss.example",
        "S-DREH;einkauf@dreherei.example",
        "S-ELEKTRO;einkauf@elektro.example",
    )
    checked = log(admin, import_id)
    assert (checked.state, checked.counts) == ("validated", {"invitations": 3, "suppliers": 2 + 1})
    assert Invitation.objects.count() == 0

    assert apply_invitation_import(admin, import_id).code is None

    assert invited(suppliers["S-STAHL"]) == [("einkauf@stahlguss.example", "supplier_admin")]
    assert Invitation.objects.filter(status="open").count() == 3
    assert sorted(m.to[0] for m in mail.outbox) == [
        "einkauf@dreherei.example",
        "einkauf@elektro.example",
        "einkauf@stahlguss.example",
    ]
    assert log(admin, import_id).state == "applied"
    with acting_as(admin):
        events = AuditEvent.objects.order_by("occurred_at", "id")
        actions = list(events.values_list("action", flat=True))
        bulk = AuditEvent.objects.get(action="invitation.bulk_created")
    assert actions == ["user.invited"] * 3 + ["invitation.bulk_created"]
    assert bulk.object_id == import_id
    assert bulk.new == {"sha256": bytes(checked.sha256).hex(), "rows": 3, "invitations": 3}


def test_ak_565_first_row_of_a_supplier_is_admin_the_next_member(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    import_id = check(admin, "S-DREH;eins@dreherei.example", "S-DREH;zwei@dreherei.example")
    apply_invitation_import(admin, import_id)
    assert invited(suppliers["S-DREH"]) == [
        ("eins@dreherei.example", "supplier_admin"),
        ("zwei@dreherei.example", "supplier_member"),
    ]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "S-XYZ;a@x.example",
            (
                2,
                "ERP-Lieferantennummer",
                "INV_SUPPLIER_UNKNOWN",
                "Lieferantennummer S-XYZ ist unbekannt.",
            ),
        ),
        (
            "S-ALT;a@x.example",
            (
                2,
                "ERP-Lieferantennummer",
                "INV_SUPPLIER_INACTIVE",
                "Lieferant S-ALT ist deaktiviert.",
            ),
        ),
        (
            "S-STAHL;einkauf(at)x.example",
            (2, "E-Mail-Adresse", "INV_EMAIL_INVALID", "Keine gültige E-Mail-Adresse."),
        ),
    ],
)
def test_ak_613_each_row_error_of_ct_d7_alone(
    admin: Actor,
    suppliers: dict[str, Organization],
    line: str,
    expected: tuple[int, str, str, str],
) -> None:
    import_id = check(admin, line)
    assert log(admin, import_id).state == "invalid"
    assert report(admin, import_id) == [expected]
    assert Invitation.objects.count() == 0


def test_ak_118_unknown_number_in_file_line_4_names_only_that_row(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    import_id = check(
        admin, "S-STAHL;a@stahlguss.example", "S-DREH;b@dreherei.example", "S-XYZ;c@x.example"
    )
    assert report(admin, import_id) == [
        (
            4,
            "ERP-Lieferantennummer",
            "INV_SUPPLIER_UNKNOWN",
            "Lieferantennummer S-XYZ ist unbekannt.",
        )
    ]


def test_ak_561_same_address_twice_is_an_error_in_the_later_line(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    import_id = check(admin, "S-STAHL;a@x.example", "S-DREH;A@x.example")
    assert report(admin, import_id) == [
        (3, "E-Mail-Adresse", "INV_EMAIL_DUPLICATE", "Adresse kommt auch in Dateizeile 2 vor.")
    ]


def test_ak_566_and_rv_15_taken_address_and_active_admin_are_row_errors(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    other = supplier_org("D GmbH")
    active_user(other, role="supplier_admin", email="bob@d.example")
    active_user(suppliers["S-STAHL"], role="supplier_admin", email="chef@stahlguss.example")
    import_id = check(admin, "S-DREH;bob@d.example", "S-STAHL;neu@stahlguss.example")
    assert report(admin, import_id) == [
        (2, "E-Mail-Adresse", "INV_EMAIL_TAKEN", "Adresse hat bereits einen Zugang bei D GmbH."),
        (
            3,
            "ERP-Lieferantennummer",
            "INV_SUPPLIER_HAS_ADMIN",
            "Lieferant S-STAHL hat einen aktiven Administrator; weitere Personen lädt dieser ein.",
        ),
    ]
    assert Invitation.objects.count() == 0


def test_ak_563_unknown_column_is_a_hint_only(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    import_id = check_invitation_import(
        admin,
        file_name="einladungen.csv",
        content=csv_file(f"{HEADER};Anrede-Name", "S-STAHL;a@stahlguss.example;Frau A"),
    )
    assert log(admin, import_id).state == "validated"
    assert [code for _line, _col, code, _text in report(admin, import_id)] == [
        "H_CSV_UNKNOWN_COLUMN"
    ]


def test_150_rows_become_150_invitations_in_one_mail_batch(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    """Counterpart of ML-28: a big file goes through in one transaction."""
    lines = [f"S-ELEKTRO;person{n}@elektro.example" for n in range(150)]
    apply_invitation_import(admin, check(admin, *lines))
    roles = [role for _email, role in invited(suppliers["S-ELEKTRO"])]
    assert roles.count("supplier_admin") == 1
    assert len(roles) == 150
    assert len(mail.outbox) == 150


def test_an_admin_invited_after_the_check_makes_the_preview_stale(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    import_id = check(admin, "S-DREH;eins@dreherei.example")
    active_user(suppliers["S-DREH"], role="supplier_admin", email="chef@dreherei.example")
    outcome = apply_invitation_import(admin, import_id)
    assert (outcome.state, outcome.code) == ("validated", "E_INVALID")
    assert [f.code for f in outcome.findings] == ["INV_SUPPLIER_HAS_ADMIN"]
    assert Invitation.objects.count() == 0


def test_a_changed_role_makes_the_preview_stale(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    """RV-04 again at apply: a second file invited the admin first, so row 2 would be member."""
    first = check(admin, "S-DREH;zwei@dreherei.example")
    apply_invitation_import(admin, check(admin, "S-DREH;eins@dreherei.example"))
    outcome = apply_invitation_import(admin, first)
    assert (outcome.state, outcome.code) == ("expired", "IMP_STALE")
    assert log(admin, first).state == "expired"
    assert invited(suppliers["S-DREH"]) == [("eins@dreherei.example", "supplier_admin")]


def test_ak_119_operator_member_is_refused(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    org = Organization.objects.get(pk=admin.org_id)
    user = active_user(org, role="operator_member", email="member@example.test")
    member = Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_MEMBER
    )
    with pytest.raises(Forbidden):
        check(member, "S-STAHL;a@stahlguss.example")


def test_open_setup_refuses_the_whole_file() -> None:
    org = operator_org(set_up=False)
    user = active_user(org, role="operator_admin", email="admin@example.test")
    actor = Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )
    with pytest.raises(Conflict) as refused:
        check(actor, "S-STAHL;a@stahlguss.example")
    assert refused.value.code == "E_SETUP_INCOMPLETE"


def test_discard_leaves_no_invitation(admin: Actor, suppliers: dict[str, Organization]) -> None:
    import_id = check(admin, "S-STAHL;a@stahlguss.example")
    discard_invitation_import(admin, import_id)
    assert log(admin, import_id).state == "discarded"
    assert Invitation.objects.count() == 0


def test_k81_08_the_same_file_after_the_apply_is_refused_with_the_own_number_only(
    admin: Actor, suppliers: dict[str, Organization]
) -> None:
    """D14: the address already has an access at the supplier of the row (NDUP); the text names
    the number of the row and no organization."""
    apply_invitation_import(admin, check(admin, "S-DREH;eins@dreherei.example"))
    again = check(admin, "S-DREH;eins@dreherei.example")
    assert log(admin, again).state == "invalid"
    assert report(admin, again) == [
        (
            2,
            "E-Mail-Adresse",
            "INV_EMAIL_IN_ORG",
            "Adresse hat bereits einen Zugang bei Lieferant S-DREH.",
        )
    ]
    assert "Dreherei" not in report(admin, again)[0][3]
    assert len(mail.outbox) == 1
    assert Invitation.objects.count() == 1


def test_k81_10_an_error_in_the_third_invitation_rolls_back_all_and_sends_no_mail(
    admin: Actor, suppliers: dict[str, Organization], monkeypatch: pytest.MonkeyPatch
) -> None:
    """E3, D15: the mails are queued for the commit, so a rollback leaves none."""
    import_id = check(
        admin,
        "S-STAHL;einkauf@stahlguss.example",
        "S-DREH;einkauf@dreherei.example",
        "S-ELEKTRO;einkauf@elektro.example",
    )
    real = accounts_services._create_invitation
    calls: list[str] = []

    def failing(**kwargs: Any) -> Any:
        calls.append(str(kwargs["email"]))
        if len(calls) == 3:
            raise Conflict("E_TEST", text="third invitation fails")
        return real(**kwargs)

    monkeypatch.setattr(accounts_services, "_create_invitation", failing)
    with pytest.raises(Conflict):
        apply_invitation_import(admin, import_id)
    assert len(calls) == 3
    assert Invitation.objects.count() == 0
    assert User.objects.filter(status="invited").count() == 0
    assert mail.outbox == []
    assert log(admin, import_id).state == "validated"
    with acting_as(admin):
        assert not AuditEvent.objects.filter(action="user.invited").exists()


def test_k81_03_a_number_assigned_by_hand_finds_the_organization(admin: Actor) -> None:
    org = supplier_org("Handgemacht GmbH")
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-HAND", country="DE")
    assert apply_invitation_import(admin, check(admin, "S-HAND;chef@hand.example")).code is None
    assert invited(org) == [("chef@hand.example", "supplier_admin")]
