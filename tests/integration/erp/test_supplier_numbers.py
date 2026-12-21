"""Assigning an ERP supplier number to an existing supplier organization (02 RZ-05, 03 B.3 and
C.1, AK-042): the import then uses that organization instead of creating a second one (K81-03)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.test import Client

from co2platform.accounts.models import Organization, User
from co2platform.audit.models import AuditEvent
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.erp.models import ImportLog, PartVersion, SupplierNumber, SupplierVersion
from co2platform.erp.suppliers import TEXTS, assign_supplier_number
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import Conflict, Forbidden, NotFound, ValidationFailed
from co2platform.platform.locks import try_lock_calc_run
from tests.builders import (
    ERP_PARTS_HEADER,
    active_user,
    csv_file,
    log_in,
    operator_org,
    supplier_org,
)
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)

# AK-042: two parts of one supplier under two numbers, same name and country.
AK_042 = (
    "T-1;purchased;Teil 1;;H87;1;;S-STAHL;Stahl GmbH;DE;;;;",
    "T-2;purchased;Teil 2;;H87;1;;S-STAHL-2;Stahl GmbH;DE;;;;",
)


@pytest.fixture
def admin() -> Actor:
    org = operator_org()
    user = active_user(org, role="operator_admin", email="admin@example.test")
    return Actor(
        user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )


@pytest.fixture
def member(admin: Actor) -> Actor:
    user = active_user(
        Organization.objects.get(pk=admin.org_id), role="operator_member", email="m@example.test"
    )
    return Actor(
        user_id=user.pk, org_id=admin.org_id, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_MEMBER
    )


def numbers(actor: Actor) -> list[tuple[str, int, uuid.UUID]]:
    with acting_as(actor):
        return sorted(
            SupplierNumber.objects.values_list("supplier_no", "version", "supplier_org_id")
        )


def test_ak_042_two_numbers_of_one_organization_create_no_second_organization(
    admin: Actor,
) -> None:
    org = supplier_org("Stahl GmbH")
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL", country="DE")
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL-2", country="")
    assert numbers(admin) == [("S-STAHL", 1, org.pk), ("S-STAHL-2", 1, org.pk)]
    import_id = check_erp_import(
        admin, parts=Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *AK_042)), bom=None
    )
    outcome = apply_erp_import(admin, import_id)
    assert outcome.code is None
    assert list(Organization.objects.filter(kind="supplier").values_list("pk", flat=True)) == [
        org.pk
    ]
    with acting_as(admin):
        assert {str(v.supplier_no) for v in PartVersion.objects.all()} == {"S-STAHL", "S-STAHL-2"}
        # the supplier data came from the assignment; the file repeats them, so no new version
        assert list(
            SupplierVersion.objects.values_list("supplier_org_id", "version", "name", "country")
        ) == [(org.pk, 1, "Stahl GmbH", "DE")]


def assigned_pair(admin: Actor) -> Organization:
    org = supplier_org("Stahl GmbH")
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL", country="DE")
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL-2", country="")
    return org


def test_r6b_01_two_numbers_with_the_same_new_data_give_one_new_version(admin: Actor) -> None:
    org = assigned_pair(admin)
    renamed = tuple(line.replace("Stahl GmbH", "Stahl Neu GmbH") for line in AK_042)
    import_id = check_erp_import(
        admin, parts=Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *renamed)), bom=None
    )
    outcome = apply_erp_import(admin, import_id)
    assert outcome.code is None
    with acting_as(admin):
        assert sorted(
            SupplierVersion.objects.values_list("supplier_org_id", "version", "name", "country")
        ) == [(org.pk, 1, "Stahl GmbH", "DE"), (org.pk, 2, "Stahl Neu GmbH", "DE")]


def test_r6b_01_two_numbers_with_different_new_data_are_an_error_at_the_check(
    admin: Actor,
) -> None:
    org = assigned_pair(admin)
    differing = (
        AK_042[0].replace("Stahl GmbH", "Stahl Neu GmbH"),
        AK_042[1].replace("Stahl GmbH", "Stahl Alt GmbH"),
    )
    import_id = check_erp_import(
        admin, parts=Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *differing)), bom=None
    )
    with acting_as(admin):
        entry = ImportLog.objects.filter(import_id=import_id).latest("version")
    assert entry.state == "invalid"
    assert [(r["code"], r["line"]) for r in entry.report if r["code"].startswith("ERP_")] == [
        ("ERP_SUPPLIER_INCONSISTENT", 3)
    ]
    with acting_as(admin):
        assert list(SupplierVersion.objects.values_list("supplier_org_id", "version")) == [
            (org.pk, 1)
        ]


def test_r6b_03_the_assignment_waits_for_a_running_calculation(
    admin: Actor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "LOCK_TIMEOUT_CALC_INPUTS", timedelta(milliseconds=200))
    org = supplier_org("Stahl GmbH")
    run = Session()
    try:
        run.begin(admin)
        assert run.run(try_lock_calc_run) is True
        with pytest.raises(Conflict) as caught:
            assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL", country="DE")
        assert caught.value.code == "CALC_RUNNING"
        run.rollback()
    finally:
        run.close()
    assert numbers(admin) == []
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL", country="DE")
    assert numbers(admin) == [("S-STAHL", 1, org.pk)]


def test_the_assignment_is_audited_as_org_updated_without_name_and_country(admin: Actor) -> None:
    org = supplier_org("Stahl GmbH")
    assign_supplier_number(admin, org_id=org.pk, supplier_no="S-STAHL", country="DE")
    with acting_as(admin):
        (event,) = AuditEvent.objects.filter(action="org.updated")
    assert (event.object_type, event.object_id, event.supplier_org_id) == (
        "organization",
        org.pk,
        org.pk,
    )
    assert event.actor_user_id == admin.user_id
    assert event.new == {"erp_supplier_nos": "S-STAHL"}
    assert event.old is None


def test_a_number_that_is_taken_is_refused_and_nothing_changes(admin: Actor) -> None:
    first, second = supplier_org("Erste GmbH"), supplier_org("Zweite GmbH")
    assign_supplier_number(admin, org_id=first.pk, supplier_no="S-1", country="DE")
    with pytest.raises(Conflict) as caught:
        assign_supplier_number(admin, org_id=second.pk, supplier_no="S-1", country="DE")
    assert caught.value.code == "E_ERP_NUMBER_TAKEN"
    assert caught.value.text == TEXTS["E_ERP_NUMBER_TAKEN"].format(number="S-1")
    assert numbers(admin) == [("S-1", 1, first.pk)]
    with acting_as(admin):
        assert list(SupplierVersion.objects.values_list("supplier_org_id", flat=True)) == [first.pk]


@pytest.mark.parametrize("number", ["", "S 1", "#S1", "A" * 41])
def test_a_number_outside_the_pattern_is_refused(admin: Actor, number: str) -> None:
    org = supplier_org()
    with pytest.raises(ValidationFailed) as caught:
        assign_supplier_number(admin, org_id=org.pk, supplier_no=number, country="DE")
    assert list(caught.value.violations) == ["supplier_no"]
    assert numbers(admin) == []


def test_a_new_supplier_without_supplier_data_needs_a_country(admin: Actor) -> None:
    org = supplier_org()
    with pytest.raises(ValidationFailed) as caught:
        assign_supplier_number(admin, org_id=org.pk, supplier_no="S-1", country="de")
    assert list(caught.value.violations) == ["country"]
    assert numbers(admin) == []


def test_an_unknown_organization_and_the_operator_organization_are_not_found(
    admin: Actor,
) -> None:
    for org_id in (uuid.uuid7(), admin.org_id):
        with pytest.raises(NotFound):
            assign_supplier_number(admin, org_id=org_id, supplier_no="S-1", country="DE")


def test_only_the_operator_admin_may_assign(admin: Actor, member: Actor) -> None:
    org = supplier_org()
    supplier_user = active_user(org, role="supplier_admin", email="chef@example.test")
    outsider = Actor(
        user_id=supplier_user.pk, org_id=org.pk, org_kind=OrgKind.SUPPLIER, role=Role.SUPPLIER_ADMIN
    )
    for actor in (member, outsider):
        with pytest.raises(Forbidden):
            assign_supplier_number(actor, org_id=org.pk, supplier_no="S-1", country="DE")
    assert numbers(admin) == []


@pytest.fixture
def admin_client(client: Client) -> Client:
    log_in(client, User.objects.get(email="admin@example.test"))
    return client


def test_the_list_offers_the_field_to_the_admin_and_the_post_assigns(
    admin: Actor, admin_client: Client
) -> None:
    org = supplier_org("Stahl GmbH")
    page = admin_client.get("/operator/organizations/")
    assert f'action="/operator/erp/suppliers/{org.pk}/number/"' in page.text
    done = admin_client.post(
        f"/operator/erp/suppliers/{org.pk}/number/", {"supplier_no": "S-STAHL", "country": "DE"}
    )
    assert (done.status_code, done["Location"]) == (303, "/operator/organizations/")
    assert (
        "Die ERP-Nummer S-STAHL ist Stahl GmbH zugeordnet."
        in admin_client.get(done["Location"]).text
    )
    assert numbers(admin) == [("S-STAHL", 1, org.pk)]


def test_a_refused_value_comes_back_on_the_list_with_422(
    admin: Actor, admin_client: Client
) -> None:
    org = supplier_org("Stahl GmbH")
    refused = admin_client.post(
        f"/operator/erp/suppliers/{org.pk}/number/", {"supplier_no": "S 1", "country": "DE"}
    )
    assert refused.status_code == 422
    assert "Unzulässige Zeichen oder Länge." in refused.text
    assert "Stahl GmbH" in refused.text
    assert numbers(admin) == []


def test_the_member_sees_no_field_and_the_post_is_forbidden(client: Client, member: Actor) -> None:
    org = supplier_org()
    log_in(client, User.objects.get(pk=member.user_id))
    assert "/number/" not in client.get("/operator/organizations/").text
    refused = client.post(
        f"/operator/erp/suppliers/{org.pk}/number/", {"supplier_no": "S-1", "country": "DE"}
    )
    assert refused.status_code == 403
    assert numbers(member) == []
